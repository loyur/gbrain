#!/usr/bin/env python3
"""Build a local synthetic V0 image-text canary for the 31B vision track."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_OUTPUT_NAME = "20260517_31b_vision_canary_v0"


def load_font(size: int) -> ImageFont.ImageFont:
    candidates = (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


FONT = load_font(22)
FONT_SMALL = load_font(17)
FONT_TITLE = load_font(30)


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)
    path.write_text(payload, encoding="utf-8")


def draw_text(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, *, font: ImageFont.ImageFont, fill: str = "#18202a") -> None:
    draw.text(xy, text, font=font, fill=fill)


def draw_table(path: Path, title: str, headers: list[str], rows: list[list[str]]) -> None:
    image = Image.new("RGB", (980, 640), "#f7f8fa")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 980, 84), fill="#243447")
    draw_text(draw, (32, 24), title, font=FONT_TITLE, fill="#ffffff")
    left, top = 48, 130
    col_w = [220, 180, 180, 260]
    row_h = 58
    x = left
    for idx, header in enumerate(headers):
        draw.rectangle((x, top, x + col_w[idx], top + row_h), fill="#dfe7ef", outline="#9fb0c0")
        draw_text(draw, (x + 14, top + 17), header, font=FONT_SMALL)
        x += col_w[idx]
    for r_idx, row in enumerate(rows):
        y = top + row_h * (r_idx + 1)
        x = left
        fill = "#ffffff" if r_idx % 2 == 0 else "#eef3f7"
        for c_idx, cell in enumerate(row):
            draw.rectangle((x, y, x + col_w[c_idx], y + row_h), fill=fill, outline="#b9c6d2")
            draw_text(draw, (x + 14, y + 17), cell, font=FONT_SMALL)
            x += col_w[c_idx]
    image.save(path)


def draw_bar_chart(path: Path, title: str, labels: list[str], values: list[int], unit: str) -> None:
    image = Image.new("RGB", (980, 640), "#ffffff")
    draw = ImageDraw.Draw(image)
    draw_text(draw, (42, 28), title, font=FONT_TITLE)
    chart = (92, 116, 900, 520)
    draw.line((chart[0], chart[3], chart[2], chart[3]), fill="#25313f", width=3)
    draw.line((chart[0], chart[1], chart[0], chart[3]), fill="#25313f", width=3)
    max_value = max(values)
    bar_gap = 28
    bar_w = (chart[2] - chart[0] - bar_gap * (len(values) + 1)) // len(values)
    for idx, (label, value) in enumerate(zip(labels, values, strict=True)):
        x0 = chart[0] + bar_gap + idx * (bar_w + bar_gap)
        h = int((chart[3] - chart[1] - 28) * value / max_value)
        y0 = chart[3] - h
        draw.rectangle((x0, y0, x0 + bar_w, chart[3]), fill="#2f7fbf")
        draw_text(draw, (x0 + 6, y0 - 28), f"{value}{unit}", font=FONT_SMALL)
        draw_text(draw, (x0 + 4, chart[3] + 18), label, font=FONT_SMALL)
    image.save(path)


def draw_line_chart(path: Path, title: str, labels: list[str], values: list[int], unit: str) -> None:
    image = Image.new("RGB", (980, 640), "#ffffff")
    draw = ImageDraw.Draw(image)
    draw_text(draw, (42, 28), title, font=FONT_TITLE)
    chart = (92, 120, 900, 520)
    draw.line((chart[0], chart[3], chart[2], chart[3]), fill="#25313f", width=3)
    draw.line((chart[0], chart[1], chart[0], chart[3]), fill="#25313f", width=3)
    min_value, max_value = min(values), max(values)
    span = max(max_value - min_value, 1)
    points: list[tuple[int, int]] = []
    for idx, value in enumerate(values):
        x = chart[0] + int(idx * (chart[2] - chart[0]) / (len(values) - 1))
        y = chart[3] - int((chart[3] - chart[1] - 32) * (value - min_value) / span) - 14
        points.append((x, y))
    draw.line(points, fill="#b64242", width=4)
    for (x, y), label, value in zip(points, labels, values, strict=True):
        draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill="#b64242")
        draw_text(draw, (x - 30, y - 34), f"{value}{unit}", font=FONT_SMALL)
        draw_text(draw, (x - 26, chart[3] + 18), label, font=FONT_SMALL)
    image.save(path)


def draw_ui(path: Path, title: str, cards: list[tuple[str, str, str]]) -> None:
    image = Image.new("RGB", (980, 640), "#f2f4f7")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 980, 72), fill="#1f2933")
    draw_text(draw, (32, 20), title, font=FONT_TITLE, fill="#ffffff")
    for idx, (name, value, status) in enumerate(cards):
        col = idx % 2
        row = idx // 2
        x = 58 + col * 442
        y = 118 + row * 180
        draw.rectangle((x, y, x + 384, y + 126), fill="#ffffff", outline="#c2ccd6", width=2)
        draw_text(draw, (x + 24, y + 22), name, font=FONT)
        draw_text(draw, (x + 24, y + 62), value, font=FONT_TITLE)
        color = "#1f8a4c" if status == "OK" else "#b7791f" if status == "WARN" else "#b83232"
        draw.rectangle((x + 270, y + 74, x + 344, y + 106), fill=color)
        draw_text(draw, (x + 286, y + 80), status, font=FONT_SMALL, fill="#ffffff")
    image.save(path)


def make_row(spec: dict[str, Any], image_path: Path, output_dir: Path) -> dict[str, Any]:
    relative = image_path.relative_to(output_dir).as_posix()
    instruction = spec["instruction"]
    answer = spec["answer"]
    return {
        "id": spec["id"],
        "target": "31b",
        "task": "vision_canary_v0",
        "split": "canary",
        "source": "local_synthetic",
        "image": relative,
        "instruction": instruction,
        "answer": answer,
        "checks": spec["checks"],
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": relative},
                    {"type": "text", "text": instruction},
                ],
            },
            {"role": "assistant", "content": answer},
        ],
    }


def canary_specs() -> list[dict[str, Any]]:
    return [
        {
            "id": "31b_vision_v0_table_quarter_revenue",
            "kind": "table",
            "title": "Quarter Revenue Review",
            "headers": ["Quarter", "Revenue", "Gross Margin", "Note"],
            "rows": [["Q1", "128", "31%", "baseline"], ["Q2", "142", "33%", "demand up"], ["Q3", "139", "30%", "cost pressure"], ["Q4", "156", "35%", "best"]],
            "instruction": "Read the table. Which quarter has the highest revenue and what is its gross margin?",
            "answer": "Q4 has the highest revenue at 156, and its gross margin is 35%.",
            "checks": {"must_include": ["Q4", "156", "35%"]},
        },
        {
            "id": "31b_vision_v0_bar_monthly_orders",
            "kind": "bar",
            "title": "Monthly Orders",
            "labels": ["Jan", "Feb", "Mar", "Apr", "May"],
            "values": [42, 58, 51, 76, 69],
            "unit": "k",
            "instruction": "Identify the month with the most orders and compare it with January.",
            "answer": "April has the most orders at 76k, which is 34k higher than January's 42k.",
            "checks": {"must_include": ["April", "76k", "34k"]},
        },
        {
            "id": "31b_vision_v0_line_latency",
            "kind": "line",
            "title": "Inference Latency",
            "labels": ["Mon", "Tue", "Wed", "Thu", "Fri"],
            "values": [820, 790, 860, 910, 875],
            "unit": "ms",
            "instruction": "What is the highest latency shown, and on which day does it occur?",
            "answer": "The highest latency is 910ms on Thursday.",
            "checks": {"must_include": ["910ms", "Thursday"]},
        },
        {
            "id": "31b_vision_v0_ui_status",
            "kind": "ui",
            "title": "Runtime Monitor",
            "cards": [("omlx service", "8001", "OK"), ("queue depth", "12", "WARN"), ("adapter cache", "31B", "OK"), ("disk free", "692GiB", "OK")],
            "instruction": "Summarize the warning in this dashboard.",
            "answer": "The dashboard warning is queue depth: it shows 12 and is marked WARN. The other cards are OK.",
            "checks": {"must_include": ["queue depth", "12", "WARN"]},
        },
        {
            "id": "31b_vision_v0_table_error_budget",
            "kind": "table",
            "title": "Error Budget",
            "headers": ["Service", "Budget", "Used", "Status"],
            "rows": [["crawler", "100", "18", "OK"], ["wiki", "100", "67", "WATCH"], ["omlx", "100", "24", "OK"], ["cron", "100", "81", "ALERT"]],
            "instruction": "Which service is in ALERT status and how much budget has it used?",
            "answer": "The cron service is in ALERT status and has used 81 of the error budget.",
            "checks": {"must_include": ["cron", "ALERT", "81"]},
        },
        {
            "id": "31b_vision_v0_bar_eval_scores",
            "kind": "bar",
            "title": "Gate Scores",
            "labels": ["body", "cite", "format", "factual"],
            "values": [92, 88, 96, 84],
            "unit": "%",
            "instruction": "Which gate score is lowest?",
            "answer": "The factual gate is lowest at 84%.",
            "checks": {"must_include": ["factual", "84%"]},
        },
        {
            "id": "31b_vision_v0_line_memory",
            "kind": "line",
            "title": "Peak Memory",
            "labels": ["5", "10", "15", "20", "25"],
            "values": [108, 109, 109, 112, 111],
            "unit": "00MB",
            "instruction": "At which step is peak memory highest?",
            "answer": "Peak memory is highest at step 20, where the chart shows 11200MB.",
            "checks": {"must_include": ["step 20", "11200MB"]},
        },
        {
            "id": "31b_vision_v0_ui_training",
            "kind": "ui",
            "title": "Training Window",
            "cards": [("model", "14B", "OK"), ("iters", "60", "OK"), ("truncation", "0", "OK"), ("loss trend", "flat", "WARN")],
            "instruction": "What should be watched before promotion?",
            "answer": "The loss trend should be watched before promotion because it is marked WARN.",
            "checks": {"must_include": ["loss trend", "WARN"]},
        },
    ]


def expand_specs(base_specs: list[dict[str, Any]], target_count: int) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    idx = 0
    while len(specs) < target_count:
        source = dict(base_specs[idx % len(base_specs)])
        round_no = idx // len(base_specs)
        if round_no:
            source["id"] = f"{source['id']}_r{round_no + 1}"
            source["title"] = f"{source['title']} R{round_no + 1}"
        specs.append(source)
        idx += 1
    return specs


def render_spec(spec: dict[str, Any], image_path: Path) -> None:
    image_path.parent.mkdir(parents=True, exist_ok=True)
    kind = spec["kind"]
    if kind == "table":
        draw_table(image_path, spec["title"], spec["headers"], spec["rows"])
    elif kind == "bar":
        draw_bar_chart(image_path, spec["title"], spec["labels"], spec["values"], spec["unit"])
    elif kind == "line":
        draw_line_chart(image_path, spec["title"], spec["labels"], spec["values"], spec["unit"])
    elif kind == "ui":
        draw_ui(image_path, spec["title"], spec["cards"])
    else:
        raise ValueError(f"unsupported canary kind: {kind}")


def build_dataset(workdir: Path, output_name: str, target_count: int) -> dict[str, Any]:
    output_dir = workdir / "datasets" / "sft" / output_name
    image_dir = output_dir / "images"
    specs = expand_specs(canary_specs(), target_count)
    rows: list[dict[str, Any]] = []
    for spec in specs:
        image_path = image_dir / f"{spec['id']}.png"
        render_spec(spec, image_path)
        rows.append(make_row(spec, image_path, output_dir))
    write_jsonl(output_dir / "canary.jsonl", rows)
    summary = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_name": output_name,
        "target": "31b",
        "track": "vision_canary_v0",
        "row_count": len(rows),
        "image_count": len(rows),
        "format": "image-text canary manifest, not text-only mlx_lm.lora input",
        "contracts": [
            "local synthetic non-sensitive images",
            "image path plus instruction and expected answer",
            "for VLM smoke/eval toolchain verification before any 31B vision LoRA",
        ],
        "blocked_training_stack": [
            "do not feed these rows to text-only mlx_lm.lora",
            "verify Gemma4Processor/image loading in a VLM-capable stack first",
        ],
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 31B vision V0 image-text canary data")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORKDIR)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    parser.add_argument("--target-count", type=int, default=24)
    args = parser.parse_args()
    if args.target_count < 8:
        raise SystemExit("--target-count must be at least 8")
    summary = build_dataset(args.workdir.expanduser(), args.output_name, args.target_count)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
