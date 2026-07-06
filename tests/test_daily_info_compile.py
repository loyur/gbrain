import json
import sys

from skills.rainevo.scripts import daily_info_compile as compile_mod


def test_default_compile_loads_items_for_tags(tmp_path, monkeypatch):
    target_date = "2026-06-04"
    page_root = tmp_path / "pages"
    state_root = tmp_path / "state"
    day_dir = state_root / target_date
    page_root.mkdir()
    day_dir.mkdir(parents=True)

    raw_page = day_dir / "raw_page" / "daily_raw.md"
    raw_page.parent.mkdir(parents=True)
    raw_page.write_text("# raw\n\n原始内容\n", encoding="utf-8")
    (day_dir / "midday.summary.json").write_text(
        json.dumps({"source_counts": {"知识星球": 1}}, ensure_ascii=False),
        encoding="utf-8",
    )
    item = {
        "id": "item-1",
        "source": "知识星球",
        "title": "算力链更新",
        "content": "算力链消息活跃。",
        "category": "AI算力",
        "stock_codes": ["300001.SZ"],
        "stock_names": ["测试股份"],
    }
    (day_dir / "midday.jsonl").write_text(json.dumps(item, ensure_ascii=False) + "\n", encoding="utf-8")

    monkeypatch.setattr(
        compile_mod,
        "compile_with_llm",
        lambda raw_content, target_date, sources_line: (
            "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
            "# 每日信息汇总 2026-06-04\n\n"
            "## 行业概念标签汇总\n\n"
            "- 算力基础设施：测试股份\n"
            "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
        ),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "daily_info_compile.py",
            "--date",
            target_date,
            "--page-root",
            str(page_root),
            "--state-root",
            str(state_root),
            "--dry-run",
        ],
    )

    assert compile_mod.main() == 0

    compiled = (day_dir / "dry_run" / f"{target_date}.compiled.md").read_text(encoding="utf-8")
    assert "算力基础设施" in compiled
    assert "AI算力" in compiled
    assert "测试股份(300001.SZ)" in compiled
    assert "final_compile: llm" in compiled
    assert "final_compiler_role: xuanwu" in compiled


def test_default_compile_failure_does_not_overwrite_compiled(tmp_path, monkeypatch):
    target_date = "2026-06-04"
    page_root = tmp_path / "pages"
    state_root = tmp_path / "state"
    day_dir = state_root / target_date
    page_root.mkdir()
    (day_dir / "raw_page").mkdir(parents=True)
    raw_page = day_dir / "raw_page" / "daily_raw.md"
    raw_page.write_text("# raw\n\n原始内容\n", encoding="utf-8")
    compiled_page = page_root / f"{target_date}.md"
    compiled_page.write_text("existing compiled\n", encoding="utf-8")

    monkeypatch.setattr(
        compile_mod,
        "compile_with_llm",
        lambda raw_content, target_date, sources_line: (_ for _ in ()).throw(RuntimeError("empty")),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "daily_info_compile.py",
            "--date",
            target_date,
            "--page-root",
            str(page_root),
            "--state-root",
            str(state_root),
        ],
    )

    assert compile_mod.main() == 1
    assert compiled_page.read_text(encoding="utf-8") == "existing compiled\n"


def test_default_compile_success_atomically_writes_compiled_with_provenance(tmp_path, monkeypatch):
    target_date = "2026-06-04"
    page_root = tmp_path / "pages"
    state_root = tmp_path / "state"
    day_dir = state_root / target_date
    page_root.mkdir()
    (day_dir / "raw_page").mkdir(parents=True)
    (day_dir / "raw_page" / "daily_raw.md").write_text("# raw\n\n原始内容\n", encoding="utf-8")

    monkeypatch.setattr(
        compile_mod,
        "compile_with_llm",
        lambda raw_content, target_date, sources_line: (
            "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
            "# 每日信息汇总 2026-06-04\n\n"
            "## 行业概念标签汇总\n\n"
            "- 算力基础设施：测试股份\n"
            "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
        ),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "daily_info_compile.py",
            "--date",
            target_date,
            "--page-root",
            str(page_root),
            "--state-root",
            str(state_root),
        ],
    )

    assert compile_mod.main() == 0
    compiled = (page_root / f"{target_date}.md").read_text(encoding="utf-8")
    assert "final_compile: llm" in compiled
    assert "final_compiler_role: xuanwu" in compiled
    assert "llm_provider: wiki_manager_llm" in compiled
    assert "compiled_at:" in compiled
