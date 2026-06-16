#!/usr/bin/env python3
"""
Convert NewsEvent records from pending_fusion_write.jsonl to fusion_write compatible format.

The NewsEvent records have fields like: id, type, date, news_id, ts_code, name, title, event, theme, risk, stocks, etc.
The fusion_write system expects: text, source_memory_id, source_file, source_type, user_id, created_at, routing_tags

This script converts NewsEvent records to the expected format and writes them to a temp file for batch processing.
"""

import json
import sys
from pathlib import Path
from datetime import datetime, timezone

WORKSPACE_ROOT = Path("/Users/loyuruan/.hermes/workspace")
INPUT_FILE = WORKSPACE_ROOT / "state" / "rainevo" / "pending_fusion_write.jsonl"
OUTPUT_FILE = WORKSPACE_ROOT / "state" / "rainevo" / "pending_fusion_write_converted.jsonl"

def convert_newsevent_to_fusion_format(record: dict) -> dict:
    """Convert a NewsEvent record to fusion_write compatible format."""
    
    # Build a rich text representation of the news event
    lines = []
    
    # Title and basic info
    title = record.get("title", "")
    event_type = record.get("event_type", "")
    date = record.get("date", "")
    
    if title:
        lines.append(f"# {title}")
    
    # Event description
    event = record.get("event", "")
    if event:
        lines.append(f"\n## 事件")
        lines.append(event)
    
    # Theme
    theme = record.get("theme", "")
    if theme:
        lines.append(f"\n## 主题")
        lines.append(theme)
    
    # Stocks involved
    stocks = record.get("stocks", [])
    stock_codes = record.get("stock_codes", [])
    stock_names = record.get("stock_names", [])
    
    if stocks or stock_codes:
        lines.append(f"\n## 相关股票")
        if stock_codes and stock_names:
            stock_strs = []
            for code, name in zip(stock_codes, stock_names):
                stock_strs.append(f"- {name} ({code})")
            lines.extend(stock_strs)
        elif stocks:
            for stock in stocks:
                lines.append(f"- {stock}")
    
    # Sectors
    sectors = record.get("sectors", [])
    if sectors:
        lines.append(f"\n## 板块")
        lines.append(", ".join(sectors))
    
    # Events/tags
    events = record.get("events", [])
    if events:
        lines.append(f"\n## 事件标签")
        lines.append(", ".join(events))
    
    # Reason/analysis
    reason = record.get("reason", "")
    if reason:
        lines.append(f"\n## 分析")
        lines.append(reason)
    
    # Sentiment
    sentiment = record.get("sentiment", "")
    if sentiment:
        lines.append(f"\n## 情绪")
        lines.append(sentiment)
    
    # Risk flag
    risk = record.get("risk", False)
    if risk:
        lines.append(f"\n## 风险提示")
        lines.append("该事件包含风险因素，需谨慎关注。")
    
    # Source
    source = record.get("source", "")
    if source:
        lines.append(f"\n## 数据来源")
        lines.append(source)
    
    # Build the text
    text = "\n".join(lines)
    
    # Build routing tags
    routing_tags = {
        "domain": "finance",
        "topic": ["news", "a-share", "stock-market"],
        "type": "event",
        "is_core": risk,  # Risk events are marked as core
    }
    
    # Add sector-specific topics
    if sectors:
        sector_topics = []
        for sector in sectors:
            sector_lower = sector.lower()
            if any(k in sector_lower for k in ["半导体", "芯片", "cpu", "gpu", "ai", "算力"]):
                sector_topics.append("semiconductor")
            if any(k in sector_lower for k in ["电力", "能源", "碳", "新能源"]):
                sector_topics.append("energy")
            if any(k in sector_lower for k in ["医药", "医疗", "生物", "cxo"]):
                sector_topics.append("healthcare")
            if any(k in sector_lower for k in ["银行", "金融", "保险", "证券"]):
                sector_topics.append("finance")
            if any(k in sector_lower for k in ["汽车", "电动车", "新能源車"]):
                sector_topics.append("automotive")
            if any(k in sector_lower for k in ["白酒", "食品", "饮料", "消费"]):
                sector_topics.append("consumer")
        if sector_topics:
            routing_tags["topic"].extend(sector_topics)
            routing_tags["topic"] = list(set(routing_tags["topic"]))
    
    # Determine source_type based on event_type
    event_type_map = {
        "行业": "industry_news",
        "宏观": "macro_news",
        "政策": "policy_news",
        "业绩": "earnings_news",
        "交易异动": "market_anomaly",
        "产品": "product_news",
    }
    source_type = event_type_map.get(event_type, "news_event")
    
    # Build the fusion_write compatible record
    fusion_record = {
        "text": text,
        "source_memory_id": record.get("id", f"news:{record.get('news_id', 'unknown')}"),
        "source_file": "pending_fusion_write.jsonl",
        "source_type": source_type,
        "user_id": "shared",
        "created_at": record.get("created_at", datetime.now(timezone.utc).isoformat()),
        "routing_tags": routing_tags,
        "agent_id": "dxwx",
    }
    
    return fusion_record

def main():
    if not INPUT_FILE.exists():
        print(f"Input file not found: {INPUT_FILE}")
        sys.exit(1)
    
    # Read all records
    records = []
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
                records.append(record)
            except json.JSONDecodeError:
                print(f"Warning: Skipping invalid JSON line")
                continue
    
    print(f"Read {len(records)} records from {INPUT_FILE}")
    
    # Convert all records
    converted_records = []
    for record in records:
        if record.get("type") == "NewsEvent":
            converted = convert_newsevent_to_fusion_format(record)
            converted_records.append(converted)
        else:
            print(f"Warning: Unknown record type '{record.get('type')}', skipping")
    
    print(f"Converted {len(converted_records)} NewsEvent records")
    
    # Write converted records to output file
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        for record in converted_records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    
    print(f"Written converted records to {OUTPUT_FILE}")
    
    # Show sample
    if converted_records:
        sample = converted_records[0]
        print(f"\nSample converted record:")
        print(f"  source_memory_id: {sample['source_memory_id']}")
        print(f"  source_type: {sample['source_type']}")
        print(f"  text preview: {sample['text'][:100]}...")

if __name__ == "__main__":
    main()
