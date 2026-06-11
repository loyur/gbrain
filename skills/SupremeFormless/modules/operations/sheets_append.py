"""Append trade records to Google Sheets 操作历史."""
import json, os, subprocess, sys
from datetime import datetime
from pathlib import Path

GWS = "/opt/homebrew/bin/gws"
SPREADSHEET_ID = "1tXFijiqt4HGCY2RojfilA1skY_BfmBn9TKu3ZlH3F_A"
SHEET = "操作历史"


def _strip_suffix(code: str) -> str:
    return code.rsplit(".", 1)[0]


def append_trade(ts_code: str, name: str, action: str, shares: int,
                 price: float, realized_pnl: float | None,
                 trade_time: datetime, notes: str = "") -> bool:
    direction = "买" if action == "buy" else "卖"
    date_str = trade_time.strftime("%Y-%m-%d")
    time_str = trade_time.strftime("%H:%M:%S")
    if action == "buy":
        exec_result = -(shares * float(price))
    else:
        exec_result = realized_pnl if realized_pnl is not None else 0.0

    row = [
        date_str, time_str,
        _strip_suffix(ts_code), name, direction,
        str(shares), f"{float(price):.4f}",
        notes, f"{exec_result:.2f}",
    ]

    payload = json.dumps({"values": [row]}, ensure_ascii=False)
    params = json.dumps({
        "spreadsheetId": SPREADSHEET_ID,
        "range": f"{SHEET}!A:I",
        "valueInputOption": "USER_ENTERED",
    })

    cmd = [
        GWS, "sheets", "spreadsheets", "values", "append",
        "--params", params,
        "--json", payload,
    ]

    env = os.environ.copy()
    result = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if result.returncode != 0:
        print(f"⚠️  Sheets 写入失败: {result.stderr.strip()}", file=sys.stderr)
        return False
    print(f"  ↳ Sheets 操作历史已追加")
    return True
