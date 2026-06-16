#!/usr/bin/env python3
"""
Agent-Reach Web Search 模块
调用 xreach 和 mcporter 进行全网搜索和Twitter搜索
"""
import json
import os
import subprocess
import sys

VENV_BIN = os.path.expanduser("~/.agent-reach-venv/bin")


def run_cmd(args: list[str], timeout: int = 30) -> str:
    """执行命令，使用 list 参数避免 shell 注入。"""
    result = subprocess.run(
        args, capture_output=True, text=True, timeout=timeout
    )
    return result.stdout + result.stderr


def web_search(query: str, limit: int = 5):
    """全网搜索 - 使用Exa."""
    payload = json.dumps({"query": query, "limit": limit})
    output = run_cmd([
        os.path.join(VENV_BIN, "mcporter"), "run", "exa", payload
    ])
    try:
        return json.loads(output)
    except json.JSONDecodeError:
        return [{"error": output}]


def twitter_search(query: str, limit: int = 5):
    """Twitter搜索 - 使用xreach."""
    output = run_cmd([
        os.path.join(VENV_BIN, "xreach"), "search", query, "--limit", str(limit)
    ])
    return {"raw": output}


def main():
    if len(sys.argv) < 3:
        print("Usage: web_search.py <search|twitter> <query>")
        sys.exit(1)

    mode = sys.argv[1]
    query = sys.argv[2]

    if mode == "search":
        results = web_search(query)
    elif mode == "twitter":
        results = twitter_search(query)
    else:
        print(f"Unknown mode: {mode}")
        sys.exit(1)

    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
