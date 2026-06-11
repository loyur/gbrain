from datetime import date, datetime
import json
import subprocess

from scripts import daily_info_preprocess as preprocess


# --- Existing tests (preserved) ---

def test_normalize_list_handles_pg_array_text():
    assert preprocess.normalize_list("{000001.SZ, 000002.SZ}") == ["000001.SZ", "000002.SZ"]


def test_select_rows_prefers_stock_tagged_items():
    row = {
        "id": 1,
        "source": "知识星球",
        "title": "产业链重点",
        "content": "完整内容",
        "stock_codes": "{300001.SZ}",
        "stock_names": "{测试股份}",
        "category": "AI算力",
        "pub_date": datetime(2026, 5, 29, 12, 0),
    }

    normalized = preprocess.normalize_row(row)

    assert normalized["stock_codes"] == ["300001.SZ"]
    assert normalized["content"] == "完整内容"


def test_build_pack_keeps_full_items_without_truncation():
    rows = [
        {
            "id": idx,
            "source": "知识星球",
            "title": f"标题{idx}",
            "content": "核心内容" * 50,
            "stock_codes": "{300001.SZ}" if idx == 2 else "",
            "stock_names": "{测试股份}" if idx == 2 else "",
            "category": "AI算力",
            "pub_date": datetime(2026, 5, 29, 18, idx),
        }
        for idx in range(3)
    ]

    start, end = preprocess.resolve_window(date(2026, 5, 29), "midday", None, None)
    pack = preprocess.build_pack(rows, date(2026, 5, 29), "midday", start, end)

    assert pack["row_count"] == 3
    assert pack["source_counts"] == {"知识星球": 3}
    assert len(pack["items"]) == 3
    assert pack["items"][0]["content"] == "核心内容" * 50


def test_window_boundaries_are_adjacent_and_evening_covers_day_end():
    target = date(2026, 5, 29)
    midday_start, midday_end = preprocess.resolve_window(target, "midday", None, None)
    afternoon_start, afternoon_end = preprocess.resolve_window(target, "afternoon", None, None)
    evening_start, evening_end = preprocess.resolve_window(target, "evening", None, None)

    assert midday_end == afternoon_start
    assert afternoon_end == evening_start
    assert evening_end == datetime(2026, 5, 30, 0, 0)


def _valid_triage_payload():
    return {
        "symbols": ["300001.SZ"],
        "industries": ["AI算力"],
        "themes": ["算力建设"],
        "summary": "算力链消息活跃。",
        "evidence": ["S1"],
        "routing_notes": ["写入每日信息汇总候选。"],
        "risks": ["仅作候选。"],
        "confidence": 0.8,
    }


def test_check_triage_output_validates_cli_parsed_payload(tmp_path):
    output = tmp_path / "triage.json"
    output.write_text(
        json.dumps(
            {
                "ok": True,
                "model": "hermes-smallcode-qwen36-27b-mtp",
                "runtime": "llama.cpp",
                "mode": "wiki-news",
                "parsed": _valid_triage_payload(),
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = preprocess._check_triage_output(output, True)

    assert result["ok"] is True
    assert result["valid"] is True
    assert result["missing_keys"] == []


def test_check_triage_output_rejects_cli_raw_payload(tmp_path):
    """Raw 截断字符串不可恢复时仍应失败。"""
    output = tmp_path / "triage.json"
    output.write_text(
        json.dumps(
            {
                "ok": True,
                "model": "hermes-smallcode-qwen36-27b-mtp",
                "runtime": "llama.cpp",
                "mode": "wiki-news",
                "parsed": {"raw": '{"symbols": ["300001.SZ"]'},  # 截断
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = preprocess._check_triage_output(output, True)

    assert result["ok"] is False
    assert result["valid"] is False
    assert result["recovered_from_raw"] is False
    assert "truncated" in result["parse_error"]


def test_check_triage_output_keeps_direct_schema_compatibility(tmp_path):
    output = tmp_path / "triage.json"
    output.write_text(json.dumps(_valid_triage_payload(), ensure_ascii=False), encoding="utf-8")

    result = preprocess._check_triage_output(output, True)

    assert result["ok"] is True
    assert result["valid"] is True


def test_run_localmodel_triage_timeout_returns_degraded_result(tmp_path, monkeypatch):
    def fake_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(
            cmd=args[0],
            timeout=kwargs["timeout"],
            stderr="localmodel still running",
        )

    monkeypatch.setattr(preprocess.subprocess, "run", fake_run)
    pack = {
        "date": "2026-06-04",
        "window": "evening",
        "start": "2026-06-04T16:30:00",
        "end": "2026-06-05T00:00:00",
        "row_count": 1,
        "sources": ["知识星球"],
        "source_counts": {"知识星球": 1},
        "category_counts": {"AI算力": 1},
        "top_stocks": [],
        "items": [
            {
                "id": 1,
                "title": "算力链更新",
                "time": "2026-06-04T18:00:00",
                "source": "知识星球",
                "category": "AI算力",
                "stock_codes": ["300001.SZ"],
                "stock_names": ["测试股份"],
                "content": "算力链消息活跃。",
            }
        ],
    }

    result = preprocess.run_localmodel_triage(
        pack,
        tmp_path,
        max_items=1,
        max_tokens=128,
        timeout_seconds=1,
    )

    assert result["ok"] is False
    assert result["valid"] is False
    assert result["timed_out"] is True
    assert result["timeout_seconds"] == 1
    assert result["parse_error"] == "localmodel triage timed out"
    assert result["missing_keys"] == sorted(preprocess.EXPECTED_TRIAGE_KEYS)


# --- v2 quality enhancement tests ---

def test_clean_rich_text_decodes_percent_encoded_chinese():
    """Percent-encoded Chinese characters should be decoded."""
    raw = "%E4%BA%A7%E4%B8%9A%E9%93%BE%E9%87%8D%E7%82%B9"  # 产业链重点
    result = preprocess.clean_rich_text(raw)
    assert "产业链重点" in result
    assert "%" not in result


def test_clean_rich_text_decodes_percent_encoded_mixed():
    """Mixed percent-encoded and plain text should be decoded."""
    raw = "《%E5%BC%82%E7%8E%AF》最新进展"  # 《异环》最新进展
    result = preprocess.clean_rich_text(raw)
    assert "《异环》" in result
    assert "%" not in result


def test_clean_rich_text_applies_nfkc():
    """NFKC normalization should convert fullwidth digits to ASCII."""
    raw = "全角数字１２３测试"  # Fullwidth 123
    result = preprocess.clean_rich_text(raw)
    assert "123" in result
    assert "１２３" not in result


def test_clean_rich_text_removes_control_chars():
    """Control characters should be stripped."""
    raw = "正常文本\x01\x02\x03含控制字符\x7f结束"
    result = preprocess.clean_rich_text(raw)
    assert "\x01" not in result
    assert "\x02" not in result
    assert "\x03" not in result
    assert "\x7f" not in result
    assert "正常文本" in result
    assert "含控制字符" in result
    assert "结束" in result


def test_clean_rich_text_normalizes_number_question_placeholders():
    """'1??' / '2??' placeholders should become '1.' / '2.'."""
    raw = "1??高端PCB 2??消费电子 3??半导体"
    result = preprocess.clean_rich_text(raw)
    assert "1. " in result
    assert "2. " in result
    assert "3. " in result
    assert "??" not in result


def test_clean_rich_text_preserves_bracket_markers():
    """Bracket markers like [红包] and [玫瑰] should be preserved."""
    raw = "[红包] 利好消息 [玫瑰]"
    result = preprocess.clean_rich_text(raw)
    assert "[红包]" in result
    assert "[玫瑰]" in result


def test_normalize_row_does_not_decode_non_whitelisted_fields():
    """URL-like fields should NOT be percent-decoded."""
    row = {
        "id": 1,
        "source": "知识星球",
        "title": "正常标题",
        "content": "正常内容",
        "stock_codes": "",
        "stock_names": "",
        "category": "测试",
        "pub_date": datetime(2026, 5, 29, 12, 0),
    }
    normalized = preprocess.normalize_row(row)
    # source and category use clean_inline, not clean_rich_text
    assert normalized["source"] == "知识星球"
    assert normalized["category"] == "测试"


def test_normalize_row_applies_cleaning_to_title_and_content():
    """title and content should go through clean_rich_text pipeline."""
    row = {
        "id": 1,
        "source": "知识星球",
        "title": "%E6%B5%8B%E8%AF%95%E6%A0%87%E9%A2%98",  # 测试标题
        "content": "1??占位内容",
        "stock_codes": "",
        "stock_names": "",
        "category": "测试",
        "pub_date": datetime(2026, 5, 29, 12, 0),
    }
    normalized = preprocess.normalize_row(row)
    assert "测试标题" in normalized["title"]
    assert "%" not in normalized["title"]
    assert "1. " in normalized["content"]
    assert "??" not in normalized["content"]


def test_build_pack_keeps_item_count_after_cleaning():
    """Building a pack with garbled input should not lose items."""
    rows = [
        {
            "id": idx,
            "source": "知识星球",
            "title": f"%E6%B5%8B%E8%AF%95{idx}",
            "content": f"1??内容{idx}",
            "stock_codes": "{300001.SZ}" if idx == 1 else "",
            "stock_names": "{测试股份}" if idx == 1 else "",
            "category": "AI算力",
            "pub_date": datetime(2026, 5, 29, 18, idx),
        }
        for idx in range(5)
    ]

    start, end = preprocess.resolve_window(date(2026, 5, 29), "midday", None, None)
    pack = preprocess.build_pack(rows, date(2026, 5, 29), "midday", start, end)

    assert pack["row_count"] == 5
    assert len(pack["items"]) == 5
    ids = {item["id"] for item in pack["items"]}
    assert ids == {0, 1, 2, 3, 4}
    assert pack["source_counts"] == {"知识星球": 5}


def test_build_pack_source_counts_and_top_stocks_stable():
    """source_counts and top_stocks should remain semantically stable after cleaning."""
    rows = [
        {
            "id": 1,
            "source": "知识星球",
            "title": "%E6%B5%8B%E8%AF%95",
            "content": "内容1",
            "stock_codes": "{000001.SZ}",
            "stock_names": "{平安银行}",
            "category": "银行",
            "pub_date": datetime(2026, 5, 29, 10, 0),
        },
        {
            "id": 2,
            "source": "韭研公社",
            "title": "另一条",
            "content": "内容2",
            "stock_codes": "{000001.SZ}",
            "stock_names": "{平安银行}",
            "category": "银行",
            "pub_date": datetime(2026, 5, 29, 11, 0),
        },
    ]

    start, end = preprocess.resolve_window(date(2026, 5, 29), "midday", None, None)
    pack = preprocess.build_pack(rows, date(2026, 5, 29), "midday", start, end)

    assert pack["source_counts"] == {"知识星球": 1, "韭研公社": 1}
    top = pack["top_stocks"]
    assert len(top) >= 1
    assert top[0]["stock"] == "000001.SZ-平安银行"
    assert top[0]["count"] == 2


def test_decode_percent_text_handles_errors_gracefully():
    """Invalid percent sequences should not crash."""
    result = preprocess.decode_percent_text("hello %ZZ world")
    assert "hello" in result
    assert "world" in result


def test_clean_rich_text_handles_none_and_empty():
    """None and empty inputs should not crash."""
    assert preprocess.clean_rich_text(None) == ""
    assert preprocess.clean_rich_text("") == ""
    assert preprocess.clean_rich_text(0) == ""


# --- raw recovery tests ---


def _valid_triage_json_str() -> str:
    """Return a valid JSON string with all 8 keys (as a raw string, not parsed)."""
    return json.dumps(_valid_triage_payload(), ensure_ascii=False)


def test_check_triage_output_recovers_from_raw_complete(tmp_path):
    """parsed.raw 包含完整 JSON 且 8 键齐全时应可恢复为 valid=true。"""
    output = tmp_path / "triage.json"
    raw_json = _valid_triage_json_str()
    output.write_text(
        json.dumps(
            {
                "ok": True,
                "model": "hermes-smallcode-qwen36-27b-mtp",
                "runtime": "llama.cpp",
                "mode": "wiki-news",
                "parsed": {"raw": raw_json},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = preprocess._check_triage_output(output, True)

    assert result["ok"] is True
    assert result["valid"] is True
    assert result.get("recovered_from_raw") is True
    assert result["missing_keys"] == []


def test_check_triage_output_recovers_from_raw_with_surrounding_noise(tmp_path):
    """parsed.raw 前后有噪声文本但仍含完整 JSON 时应可恢复。"""
    output = tmp_path / "triage.json"
    raw_json = _valid_triage_json_str()
    noisy = f"Here is the result:\n{raw_json}\nDone."
    output.write_text(
        json.dumps({"ok": True, "parsed": {"raw": noisy}}, ensure_ascii=False),
        encoding="utf-8",
    )

    result = preprocess._check_triage_output(output, True)

    assert result["valid"] is True
    assert result.get("recovered_from_raw") is True


def test_check_triage_output_raw_truncated_industries(tmp_path):
    """模拟真实场景：raw 在 industries 数组中间截断。"""
    output = tmp_path / "triage.json"
    # 构造真实场景——industries 截断
    truncated = (
        '{"themes":["AI"],"summary":"test","evidence":["E1"],'
        '"routing_notes":"note","risks":["R1"],"confidence":0.8,'
        '"symbols":["300001.SZ"],'
        '"industries":["光学光电子","机器人","电子元件",'
    )
    output.write_text(
        json.dumps({"ok": True, "parsed": {"raw": truncated}}, ensure_ascii=False),
        encoding="utf-8",
    )

    result = preprocess._check_triage_output(output, True)

    assert result["ok"] is False
    assert result["valid"] is False
    assert result.get("recovered_from_raw") is False
    assert "truncated" in result["parse_error"]


def test_check_triage_output_raw_complete_but_missing_keys(tmp_path):
    """raw 中提取到完整 JSON 但缺键时应失败。"""
    output = tmp_path / "triage.json"
    incomplete = json.dumps(
        {"symbols": ["300001.SZ"], "industries": ["AI"], "themes": ["t"]},
        ensure_ascii=False,
    )
    output.write_text(
        json.dumps({"ok": True, "parsed": {"raw": incomplete}}, ensure_ascii=False),
        encoding="utf-8",
    )

    result = preprocess._check_triage_output(output, True)

    assert result["ok"] is False
    assert result["valid"] is False
    assert result.get("recovered_from_raw") is False
    assert "missing keys" in result["parse_error"]


def test_extract_first_json_object_simple():
    """基本提取测试。"""
    assert preprocess._extract_first_json_object('{"a": 1}') == '{"a": 1}'
    assert preprocess._extract_first_json_object('noise {"a": 1} tail') == '{"a": 1}'


def test_extract_first_json_object_nested():
    """嵌套对象提取。"""
    text = '{"outer": {"inner": [1, 2]}}'
    assert preprocess._extract_first_json_object(text) == text


def test_extract_first_json_object_truncated():
    """截断时返回 None。"""
    assert preprocess._extract_first_json_object('{"a": [1, 2') is None
    assert preprocess._extract_first_json_object('') is None
    assert preprocess._extract_first_json_object('no braces') is None


def test_extract_first_json_object_braces_in_strings():
    """字符串内的花括号不应影响深度计数。"""
    text = '{"key": "val}ue"}'
    assert preprocess._extract_first_json_object(text) == text


def test_triage_max_tokens_default_is_2048():
    """确认 --triage-max-tokens 默认值为 2048。"""
    import sys
    original_argv = sys.argv
    try:
        sys.argv = ["daily_info_preprocess.py", "--help"]
        try:
            preprocess.parse_args()
        except SystemExit:
            pass
    finally:
        sys.argv = original_argv

    # 直接检查 parser 定义
    parser = preprocess.argparse.ArgumentParser()
    # 重新利用 parse_args 的互交式检查不可行，直接检查源码值
    import inspect
    source = inspect.getsource(preprocess.parse_args)
    assert "default=2048" in source
