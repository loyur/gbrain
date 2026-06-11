#!/usr/bin/env python3
"""Run held-out crawler JSON eval for the 8B adapter and production baseline."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts.model_distillation.eval_8b_crawler_gate import evaluate_output
from scripts.model_distillation.eval_8b_production_preprocess_gate import evaluate_model_output


DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_MODEL = DEFAULT_WORKDIR / "model" / "qwen3-8B-mlx-4bit"
DEFAULT_ADAPTER = DEFAULT_WORKDIR / "adapters" / "20260515_8b_crawler_strict_json_v4_smoke34"
DEFAULT_MLX_GENERATE = DEFAULT_WORKDIR / "venvs" / "mlx-lm" / "bin" / "mlx_lm.generate"
DEFAULT_OLLAMA_MODEL = "loyu-qwen3-8b"

SYSTEM_PROMPT = (
    "You are the Hermes crawler preprocessing model. Return one strict JSON "
    "object only. Output must begin with { and end with }. Do not output "
    "thinking tags, Markdown, code fences, explanations, trading advice, or "
    "extra keys. The exact schema is: category string, summary string, "
    "stock_codes array of strings, keywords array of strings, relevance integer "
    "from 1 to 5, sentiment exactly one of the English strings positive, "
    "neutral, negative. Never use Chinese sentiment values such as 中性, 利好, "
    "利空. stock_codes must only include explicit A-share codes ending in .SH, "
    ".SZ, or .BJ. Exclude HK, US, and other non-A-share market codes. Use "
    "stock_codes: [] when no accepted A-share stock code appears in the input. "
    "keywords must be concise, deduplicated, and contain at most 6 items."
)

PRODUCTION_SYSTEM_PROMPT = (
    "You are the Hermes crawler preprocessing model. Return one strict JSON "
    "object only. Output must begin with { and end with }. Do not output "
    "thinking tags, Markdown, code fences, explanations, trading advice, or "
    "extra keys. The exact schema is: category string, summary string, "
    "stock_codes array of strings, keywords array of strings, relevance integer "
    "from 1 to 5, sentiment exactly one of the English strings positive, "
    "neutral_positive, neutral, neutral_negative, negative. stock_codes must "
    "only include explicit A-share codes as pure six-digit strings, for example "
    "600519. Do not include .SH, .SZ, .BJ suffixes. Exclude HK, US, and other "
    "non-A-share market codes. Use stock_codes: [] when no accepted A-share "
    "stock code appears in the input. keywords must be concise, deduplicated, "
    "and contain 2-6 items."
)


HELDOUT_CASES: list[dict[str, str]] = [
    {
        "id": "heldout_no_code_policy_neutral",
        "input": "新闻称多地推动算力券政策，支持中小企业采购 AI 推理服务，但未出现股票代码或上市公司简称。",
    },
    {
        "id": "heldout_single_code_positive",
        "input": "300750.SZ 公告称海外储能订单同比增长，管理层表示产能利用率维持高位。",
    },
    {
        "id": "heldout_multi_code_neutral",
        "input": "600519.SH 与 000858.SZ 近期均披露股东大会材料，市场关注白酒动销恢复节奏，正文没有明确利好或利空。",
    },
    {
        "id": "heldout_risk_negative",
        "input": "002594.SZ 被媒体报道欧洲补贴政策存在不确定性，出口节奏可能受到阶段性影响。",
    },
    {
        "id": "heldout_irrelevant_life",
        "input": "一篇城市生活文章介绍周末露营路线、咖啡店和亲子活动，没有财经信息，也没有股票代码。",
    },
    {
        "id": "heldout_duplicate_code_source",
        "input": "688981.SH 今天多次被提及：688981.SH 扩产进度受到关注，但报道称设备交付节奏仍需观察。",
    },
    {
        "id": "heldout_text_relevance_word",
        "input": "600036.SH 季报点评称资产质量稳定，文本里写着 relevance high，但 JSON 字段必须输出数字。",
    },
    {
        "id": "heldout_sentiment_chinese_word",
        "input": "新闻称风电招标价格平稳，原文写情绪中性，没有出现股票代码，sentiment 必须用英文枚举。",
    },
    {
        "id": "heldout_negative_no_code",
        "input": "行业协会提示部分光伏辅材库存压力上升，短期价格仍有下行风险，但原文没有股票代码。",
    },
    {
        "id": "heldout_positive_multi_code",
        "input": "300274.SZ 与 688008.SH 均被提到受益于医疗设备更新需求，订单能见度较去年提升。",
    },
    {
        "id": "heldout_macro_low_relevance",
        "input": "央行公开市场操作净投放规模变化，文章只讨论流动性，没有提到具体股票代码。",
    },
    {
        "id": "heldout_bj_code",
        "input": "430047.BJ 发布公告称新签合同金额增长，北交所公司订单恢复受到投资者关注。",
    },
    {
        "id": "heldout_mixed_company_no_code",
        "input": "报道提到宁德时代、比亚迪和华为合作传闻，但没有出现任何标准股票代码。",
    },
    {
        "id": "heldout_bad_news_single_code",
        "input": "601899.SH 公告称部分矿山检修时间延长，机构预计季度产量可能低于此前预期。",
    },
    {
        "id": "heldout_english_source",
        "input": "Source says 000333.SZ may benefit from appliance replacement subsidies, but margin pressure remains a risk.",
    },
    {
        "id": "heldout_policy_positive_no_code",
        "input": "工信部发布机器人产业标准体系建设指南，产业链公司可能受益，但正文没有股票代码。",
    },
    {
        "id": "heldout_two_codes_negative",
        "input": "000063.SZ 和 600050.SH 被报道运营商集采价格低于预期，市场担心通信设备利润率承压。",
    },
    {
        "id": "heldout_finance_article",
        "input": "券商策略周报称红利资产仍有配置价值，但建议等待业绩验证，未列出任何股票代码。",
    },
    {
        "id": "heldout_nonfinance_code_like",
        "input": "活动编号 123456 不是股票代码，文章介绍校园科技节报名流程，没有财经内容。",
    },
    {
        "id": "heldout_exact_three_codes",
        "input": "600031.SH、000425.SZ、603338.SH 均被提到工程机械出口改善，海外需求回暖。",
    },
]

EXTENDED_HELDOUT_CASES: list[dict[str, str]] = [
    {"id": "heldout_ext_bank_negative", "input": "601398.SH 被报道净息差继续承压，管理层称仍需观察贷款需求恢复。"},
    {"id": "heldout_ext_semiconductor_no_code", "input": "研报称先进封装需求增长，但原文没有股票代码，行业情绪偏正面。"},
    {"id": "heldout_ext_nonfinance_weather", "input": "天气预报称周末局部有雨，提醒市民出行携带雨具，没有财经内容。"},
    {"id": "heldout_ext_mixed_digits_not_code", "input": "项目编号 600000 只是内部编号，不是股票代码；文章讨论展会报名流程。"},
    {"id": "heldout_ext_three_codes_neutral", "input": "600276.SH、300760.SZ、688271.SH 均被提到参加医疗器械会议，暂无订单数据。"},
    {"id": "heldout_ext_policy_negative_no_code", "input": "部分地区收紧新能源车补贴审核，市场担心短期销量确认节奏，但未出现股票代码。"},
    {"id": "heldout_ext_bj_negative", "input": "831087.BJ 公告称原材料价格上涨影响毛利率，短期盈利承压。"},
    {"id": "heldout_ext_english_no_code", "input": "The article discusses cloud infrastructure demand in Asia but does not mention any stock code."},
    {"id": "heldout_ext_hk_code_like_no_a_share", "input": "报道提到腾讯控股 00700.HK 和港股互联网板块，未出现 A 股标准股票代码。"},
    {"id": "heldout_ext_exact_sz_positive", "input": "002371.SZ 中标新能源电站监控系统项目，合同金额较去年同类项目提升。"},
    {"id": "heldout_ext_repeated_no_code", "input": "AI 应用、AI 应用、AI 应用被反复提及，但没有股票代码，也没有具体公司。"},
    {"id": "heldout_ext_low_relevance_company", "input": "600900.SH 出现在文章页脚版权示例中，正文实际是旅游攻略。"},
    {"id": "heldout_ext_negative_two_codes", "input": "603986.SH 与 688012.SH 被报道库存去化慢，渠道价格仍有压力。"},
    {"id": "heldout_ext_positive_no_code_robot", "input": "机器人产业联盟称人形机器人样机展示数量增加，原文无股票代码。"},
    {"id": "heldout_ext_macro_fx", "input": "人民币汇率盘中波动扩大，文章只讨论宏观因素，没有列出股票代码。"},
    {"id": "heldout_ext_code_with_comma", "input": "000001.SZ, 600000.SH 银行板块估值修复受到关注，但息差仍是核心变量。"},
    {"id": "heldout_ext_bj_positive_contract", "input": "836077.BJ 发布公告称新增军工配套订单，交付周期集中在下半年。"},
    {"id": "heldout_ext_negative_scandal", "input": "300015.SZ 被报道子公司产品抽检不合格，后续整改进度存在不确定性。"},
    {"id": "heldout_ext_supplier_chain_no_code", "input": "苹果供应链备货节奏改善，分析师称消费电子需求回暖，但正文没有股票代码。"},
    {"id": "heldout_ext_exact_four_codes", "input": "600309.SH、002648.SZ、000830.SZ、603260.SH 均被提到化工品价格回暖。"},
    {"id": "heldout_ext_english_negative", "input": "Report says 601012.SH faces margin pressure from module price cuts and overseas inventory adjustment."},
    {"id": "heldout_ext_event_id_false_positive", "input": "会议编号 688888 并非股票代码；内容是城市数字化治理论坛议程。"},
    {"id": "heldout_ext_finance_education", "input": "投资者教育文章介绍市盈率和分红率的概念，没有具体股票代码。"},
    {"id": "heldout_ext_single_code_neutral", "input": "600030.SH 发布投资者关系活动记录，机构关注财富管理业务进展，未给出明确判断。"},
    {"id": "heldout_ext_consumption_positive", "input": "000333.SZ 与 000651.SZ 被提到受益于家电以旧换新补贴落地。"},
    {"id": "heldout_ext_negative_no_code_realestate", "input": "多地二手房成交周期拉长，房地产销售恢复仍慢，正文没有股票代码。"},
    {"id": "heldout_ext_short_text", "input": "688111.SH 订单增加。"},
    {"id": "heldout_ext_long_no_code", "input": "行业长文分析 AI 服务器液冷方案、数据中心能耗管理、机房建设节奏和电力配套瓶颈，整体观点偏积极，但全文没有任何标准股票代码。"},
    {"id": "heldout_ext_sentiment_word_negative", "input": "002475.SZ 业绩预告写着利空，字段 sentiment 必须输出英文 negative。"},
    {"id": "heldout_ext_relevance_low_code", "input": "600519.SH 只在历史案例中被提及，正文主题是餐饮消费券政策介绍。"},
]


def build_user_prompt(source_text: str, *, schema_mode: str = "raw_suffix") -> str:
    if schema_mode == "production":
        stock_code_rule = (
            "stock_codes 只收录明确出现在输入里的 A 股代码，输出纯 6 位数字，"
            "不要带 .SH/.SZ/.BJ 后缀；港股/美股等非 A 股代码不要放入 stock_codes。"
        )
    else:
        stock_code_rule = (
            "stock_codes 只收录 .SH/.SZ/.BJ A 股代码，港股/美股等非 A 股代码不要放入 stock_codes。"
        )
    return (
        "Task: crawler_preprocess\n\n"
        "Instruction:\n"
        "对财经新闻/帖子做入库前预处理，只输出 JSON：category, summary, stock_codes, keywords, relevance, sentiment。"
        f"{stock_code_rule}\n\n"
        f"Input:\n{source_text}\n\n"
        "Source IDs: heldout-eval"
    )


def run_command(command: list[str], *, timeout: int) -> tuple[str, float, str | None]:
    start = time.monotonic()
    try:
        completed = subprocess.run(
            command,
            check=False,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        return exc.stdout or "", time.monotonic() - start, "timeout"
    elapsed = time.monotonic() - start
    output = completed.stdout.strip()
    if completed.returncode != 0:
        return output, elapsed, (completed.stderr.strip() or f"exit {completed.returncode}")
    return output, elapsed, None


def run_candidate(args: argparse.Namespace, user_prompt: str) -> tuple[str, float, str | None]:
    return run_command(
        [
            str(args.mlx_generate),
            "--model",
            str(args.model_path),
            "--adapter-path",
            str(args.adapter_path),
            "--system-prompt",
            PRODUCTION_SYSTEM_PROMPT if args.schema_mode == "production" else SYSTEM_PROMPT,
            "--prompt",
            user_prompt,
            "--chat-template-config",
            '{"enable_thinking": false}',
            "--max-tokens",
            str(args.max_tokens),
            "--temp",
            "0",
            "--verbose",
            "False",
        ],
        timeout=args.timeout,
    )


def run_baseline(args: argparse.Namespace, user_prompt: str) -> tuple[str, float, str | None]:
    system_prompt = PRODUCTION_SYSTEM_PROMPT if args.schema_mode == "production" else SYSTEM_PROMPT
    prompt = f"{system_prompt}\n\n{user_prompt}"
    return run_command(
        ["ollama", "run", args.ollama_model, prompt],
        timeout=args.timeout,
    )


def summarize(rows: list[dict[str, Any]], model_key: str) -> dict[str, Any]:
    total = len(rows)
    passed = sum(1 for row in rows if row[model_key]["gate"]["passed"])
    errors = sum(1 for row in rows if row[model_key].get("error"))
    elapsed = [row[model_key]["elapsed_sec"] for row in rows]
    return {
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "errors": errors,
        "avg_elapsed_sec": round(sum(elapsed) / total, 3) if total else 0.0,
        "max_elapsed_sec": round(max(elapsed), 3) if elapsed else 0.0,
    }


def evaluate_for_mode(output: str, *, source_text: str, schema_mode: str) -> dict[str, Any]:
    if schema_mode == "production":
        return evaluate_model_output(output)
    return evaluate_output(output, source_text=source_text)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run held-out eval for 8B crawler JSON adapters")
    parser.add_argument("--model-path", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--adapter-path", type=Path, default=DEFAULT_ADAPTER)
    parser.add_argument("--mlx-generate", type=Path, default=DEFAULT_MLX_GENERATE)
    parser.add_argument("--ollama-model", default=DEFAULT_OLLAMA_MODEL)
    parser.add_argument("--output", type=Path, default=Path("reports/model_tuning/20260515_8b_heldout_eval.json"))
    parser.add_argument("--max-tokens", type=int, default=220)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--skip-baseline", action="store_true")
    parser.add_argument("--case-set", choices=["base20", "expanded50"], default="base20")
    parser.add_argument("--schema-mode", choices=["raw_suffix", "production"], default="raw_suffix")
    args = parser.parse_args()

    cases = HELDOUT_CASES if args.case_set == "base20" else HELDOUT_CASES + EXTENDED_HELDOUT_CASES
    rows: list[dict[str, Any]] = []
    for case in cases:
        user_prompt = build_user_prompt(case["input"], schema_mode=args.schema_mode)
        candidate_output, candidate_elapsed, candidate_error = run_candidate(args, user_prompt)
        candidate_gate = evaluate_for_mode(candidate_output, source_text=case["input"], schema_mode=args.schema_mode)
        row: dict[str, Any] = {
            "id": case["id"],
            "source_text": case["input"],
            "candidate": {
                "elapsed_sec": round(candidate_elapsed, 3),
                "error": candidate_error,
                "output": candidate_output,
                "gate": candidate_gate,
            },
        }
        if not args.skip_baseline:
            baseline_output, baseline_elapsed, baseline_error = run_baseline(args, user_prompt)
            baseline_gate = evaluate_for_mode(baseline_output, source_text=case["input"], schema_mode=args.schema_mode)
            row["baseline"] = {
                "elapsed_sec": round(baseline_elapsed, 3),
                "error": baseline_error,
                "output": baseline_output,
                "gate": baseline_gate,
            }
        rows.append(row)
        print(
            json.dumps(
                {
                    "id": case["id"],
                    "candidate_passed": candidate_gate["passed"],
                    "baseline_passed": row.get("baseline", {}).get("gate", {}).get("passed"),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )

    result: dict[str, Any] = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "cases": len(rows),
        "candidate_model": str(args.model_path),
        "candidate_adapter": str(args.adapter_path),
        "baseline_model": None if args.skip_baseline else args.ollama_model,
        "schema_mode": args.schema_mode,
        "candidate_summary": summarize(rows, "candidate"),
        "rows": rows,
    }
    if not args.skip_baseline:
        result["baseline_summary"] = summarize(rows, "baseline")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["candidate_summary"]["passed"] == result["candidate_summary"]["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
