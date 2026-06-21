#!/usr/bin/env python3
"""hermes_dispatch.py — base64 + env var + spawn hermes 的可复用 dispatcher。

为什么不用 bash inline `python3 -c "import base64; print(base64.b64decode(...))"`：
- bash 双引号 + Python b64decode + 嵌套 `b"..."` + `.decode()` 多层 quoting 极易炸
  （`$()` 反引号 / `!` history expansion / 中文标点 / 嵌套 JSON 大括号）
- dispatcher 把所有 quoting 责任交给 Python，bash 只传 env var
- env var 可含 `+/=` 等 base64 字符无副作用

用法：
  1. 写 brief 到 /tmp（write_file 工具，chmod 600）：
       /tmp/brief_<profile>_<task>.md
  2. base64 编码：
       BRIEF_B64=$(base64 -i /tmp/brief.md | tr -d '\n')
  3. 启动 hermes（后台 + notify_on_complete）：
       terminal(
           command="cd /Users/loyuruan && HERMES_PROFILE=<p> HERMES_BRIEF_B64=\"$BRIEF_B64\" python3 /tmp/hermes_dispatch.py 2>&1",
           background=true, notify_on_complete=true, timeout=<payload_timeout>
       )

环境变量：
  HERMES_PROFILE      - 必填，hermes --profile 取值（如 qinglong/baihu/zhuque/xuanwu）
  HERMES_BRIEF_B64    - 与 HERMES_BRIEF_FILE 二选一，base64 编码的 brief
  HERMES_BRIEF_FILE   - 与 HERMES_BRIEF_B64 二选一，brief 文本文件路径
  HERMES_TAIL_LINES   - 可选，截取输出尾部 N 行（默认 200）

退出码：
  0  - hermes 正常退出（无论内部执行成功/失败，看 stdout 中的 exit code 报告）
  2  - 缺少 HERMES_PROFILE 或 brief 源
  其他 - 透传 hermes 退出码

2026-06-14 实战：qinglong→baihu GLM-5.1 key 轮换换派、zhuque worker model 研究、xuanwu AI Wiki 重编译 — 三个任务都通过此 dispatcher 启动，无 shell 转义错误。
"""
from __future__ import annotations

import base64
import os
import subprocess
import sys


def decode_brief() -> str:
    """按优先级从 env 读 brief：HERMES_BRIEF_FILE > HERMES_BRIEF_B64。"""
    path = os.environ.get("HERMES_BRIEF_FILE", "").strip()
    if path:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    b64 = os.environ.get("HERMES_BRIEF_B64", "").strip()
    if b64:
        return base64.b64decode(b64).decode("utf-8")
    sys.stderr.write("ERROR: HERMES_BRIEF_FILE or HERMES_BRIEF_B64 must be set\n")
    sys.exit(2)


def main() -> int:
    profile = os.environ.get("HERMES_PROFILE", "").strip()
    if not profile:
        sys.stderr.write("ERROR: HERMES_PROFILE must be set\n")
        sys.exit(2)

    try:
        brief = decode_brief()
    except FileNotFoundError as exc:
        sys.stderr.write(f"ERROR: brief file not found: {exc}\n")
        return 2

    cmd = [
        "hermes",
        "--profile", profile,
        "--cli",
        "--yolo",
        "-z", brief,
    ]

    # 捕获 stdout 截尾，避免大输出撑爆大象上下文
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    out = proc.stdout or ""
    tail_lines = int(os.environ.get("HERMES_TAIL_LINES", "200"))
    tail = "\n".join(out.splitlines()[-tail_lines:])
    if tail:
        sys.stdout.write(tail + "\n")
    sys.stdout.write(f"\n--- hermes --profile {profile} exit code: {proc.returncode} ---\n")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
