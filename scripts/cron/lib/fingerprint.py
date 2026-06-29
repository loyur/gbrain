#!/usr/bin/env python3
"""
fingerprint.py — Cron job 指纹检查与更新（方案 B 核心实现）

供 cron_guard.sh 中的 fingerprint_check / fingerprint_update 函数调用。
Python 脚本处理 JSON，bash wrapper 负责流程控制。

使用方式（在 bash wrapper 中）：
    # 检查是否应跳过
    if python3 scripts/cron/lib/fingerprint.py check \\
        --job-id "$JOB_ID" --script "${BASH_SOURCE[0]}"; then
        echo "指纹匹配，跳过执行" >> "$run_log"
        exit 0
    fi

    # 执行成功后更新指纹
    python3 scripts/cron/lib/fingerprint.py update \\
        --job-id "$JOB_ID" --script "${BASH_SOURCE[0]}" --rc 0
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path


def _get_fp_path() -> Path:
    """指纹存储路径：~/.hermes/cron/fingerprints.json"""
    hermes_home = Path(os.environ.get("HERMES_HOME", "~/.hermes")).expanduser()
    return hermes_home / "cron" / "fingerprints.json"


def _script_sha256(script_path: str) -> str:
    """计算脚本文件的 sha256"""
    p = Path(script_path).expanduser()
    if not p.exists():
        return ""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _resolve_job_id(script_path: str, explicit_job_id: str | None) -> str:
    """从显式 job_id 或脚本文件名中推导 job_id"""
    if explicit_job_id:
        return explicit_job_id
    # fallback: 用脚本文件名（去掉 .sh）作为 job_id
    return Path(script_path).stem


def cmd_check(args: argparse.Namespace) -> int:
    """指纹检查：返回 0（匹配→跳过）或 1（不匹配→执行）"""
    fp_path = _get_fp_path()
    if not fp_path.exists():
        # 首次运行，创建空指纹文件
        fp_path.parent.mkdir(parents=True, exist_ok=True)
        fp_path.write_text(json.dumps({"version": 1, "fingerprints": {}}, indent=2))
        return 1  # 不跳过

    try:
        data = json.loads(fp_path.read_text())
    except (json.JSONDecodeError, OSError):
        return 1  # 文件损坏，不跳过

    new_hash = _script_sha256(args.script)
    if not new_hash:
        return 1  # 脚本文件不存在？不跳过，让业务逻辑报错

    job_id = _resolve_job_id(args.script, args.job_id)
    job_fp = data.get("fingerprints", {}).get(job_id)
    if job_fp is None:
        return 1  # 无历史指纹，不跳过

    if job_fp.get("file_sha256") == new_hash:
        # 匹配 → 跳过，更新 skip_count
        now = datetime.now(timezone.utc).astimezone().isoformat()
        job_fp["skip_count"] = job_fp.get("skip_count", 0) + 1
        job_fp["last_skipped"] = now
        fp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        return 0  # 跳过

    return 1  # 不匹配，不跳过


def cmd_update(args: argparse.Namespace) -> int:
    """执行成功后更新指纹"""
    if args.rc != 0:
        return 0  # 执行失败，不更新指纹（下次会重试）

    fp_path = _get_fp_path()
    fp_path.parent.mkdir(parents=True, exist_ok=True)
    if fp_path.exists():
        try:
            data = json.loads(fp_path.read_text())
        except (json.JSONDecodeError, OSError):
            data = {"version": 1, "fingerprints": {}}
    else:
        data = {"version": 1, "fingerprints": {}}

    new_hash = _script_sha256(args.script)
    now = datetime.now(timezone.utc).astimezone().isoformat()

    job_id = _resolve_job_id(args.script, args.job_id)

    old_fp = data.setdefault("fingerprints", {}).get(job_id, {})
    data["fingerprints"][job_id] = {
        "file_sha256": new_hash,
        "last_executed": now,
        "skip_count": old_fp.get("skip_count", 0),
        "last_skipped": old_fp.get("last_skipped"),
    }

    fp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """查看所有 job 的指纹状态"""
    fp_path = _get_fp_path()
    if not fp_path.exists():
        print("指纹文件不存在。尚无 cron 指纹记录。")
        return 0

    data = json.loads(fp_path.read_text())
    fps = data.get("fingerprints", {})
    if not fps:
        print("指纹文件为空。")
        return 0

    print(f"{'Job ID':<45} {'Skip Count':<12} {'Last Executed':<30} {'Last Skipped':<30}")
    print("-" * 120)
    for jid, fp in sorted(fps.items()):
        skip = fp.get("skip_count", 0)
        last_exec = fp.get("last_executed", "-")
        last_skip = fp.get("last_skipped", "-")
        print(f"{jid:<45} {skip:<12} {str(last_exec or '-'):<30} {str(last_skip or '-'):<30}")
    return 0


def cmd_clear(args: argparse.Namespace) -> int:
    """清除指定 job 的指纹，使其下次不会被跳过"""
    fp_path = _get_fp_path()
    if not fp_path.exists():
        print("指纹文件不存在。")
        return 0

    data = json.loads(fp_path.read_text())
    # 如果提供了 --script，尝试用文件名推导 job_id
    target = args.job_id
    if target == "all":
        data["fingerprints"] = {}
        print("已清除所有 job 的指纹。")
    elif target in data.get("fingerprints", {}):
        del data["fingerprints"][target]
        print(f"已清除 job [{target}] 的指纹。")
    else:
        print(f"job [{target}] 无指纹记录。")
        return 0

    fp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Cron job 指纹跳过工具")
    sub = parser.add_subparsers(dest="command", required=True)

    # check: 检查是否应跳过
    p_check = sub.add_parser("check", help="检查指纹：返回 0=跳过，1=执行")
    p_check.add_argument("--job-id", help="job id（可选，默认从脚本文件名推导）")
    p_check.add_argument("--script", required=True, help="脚本文件路径")
    p_check.set_defaults(func=cmd_check)

    # update: 执行后更新指纹
    p_update = sub.add_parser("update", help="成功后更新指纹")
    p_update.add_argument("--job-id", help="job id（可选，默认从脚本文件名推导）")
    p_update.add_argument("--script", required=True, help="脚本文件路径")
    p_update.add_argument("--rc", type=int, required=True)
    p_update.set_defaults(func=cmd_update)

    # status: 查看指纹状态
    p_status = sub.add_parser("status", help="查看所有 job 的指纹状态")
    p_status.set_defaults(func=cmd_status)

    # clear: 清除指纹
    p_clear = sub.add_parser("clear", help="清除指纹（强制下次执行）")
    p_clear.add_argument("job_id", help="job id 或 'all'")
    p_clear.set_defaults(func=cmd_clear)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
