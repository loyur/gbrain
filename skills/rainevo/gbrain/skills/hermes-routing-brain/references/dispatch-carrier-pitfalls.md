# Hermes 派工载体陷阱汇总（实战沉淀）

> 大象用 `hermes --profile <p> --cli --yolo -z "<brief>"` + dispatcher 派工时反复踩过的坑。
> 每次派工前过一遍此清单。

## 1. `hermes -q` 不存在，正确是 `-z`

**症状**：派工进程 exit 0/2，stdout 含 `invalid choice: '<brief内容>'` 或 `agent failed: 'final_response'`

**根因**：hermes CLI **没有 `-q` flag**。`-q` 在 hermes 子命令（如 `hermes chat -q`）里有，但**直接对 `hermes --profile ...`** 用 `-q` 会失败。

**正解**：
```bash
hermes --profile <p> --cli --yolo -z "<brief>"
# 不用 -q，不用 -Q
```

**验证连通性**：
```bash
hermes --profile <p> --cli --yolo -z "Reply with exactly: OK" | tail -3
# 期望返回 OK
```

## 2. env var 跨 background terminal 不传

**症状**：foreground 终端设的 `HERMES_BRIEF_B64=...`，background terminal 里 `os.environ.get("HERMES_BRIEF_B64")` 是空 → dispatcher 报 "HERMES_BRIEF_B64 or HERMES_BRIEF_FILE must be set" → exit 2。

**根因**：每个 `terminal()` 调用是独立 shell 进程，foreground 设的 local 变量不会自动 export 到 background。

**正解**：
- 把 brief 直接**写到文件** `/tmp/brief_<profile>_<task>.md`（chmod 600）
- dispatcher 读 `HERMES_BRIEF_FILE=/path/to/brief.md`（**不**用 env var 传 base64）
- dispatcher 模板见 `/tmp/hermes_dispatch.py`（已验证可用）

**重试 = 换载体**：按 routing brain 主公规则 "重派 = 换载体"，不要重发同一条 env var 命令。

## 3. brief 含 `$(...)` 反引号 → 禁用 `$(cat ...)` 传参

**症状**：`hermes ... -z "$(cat /tmp/brief.md)"` 报 `syntax error near unexpected token` 或命令内容被 bash 截断/展开。

**根因**：
- bash 在双引号 `"$(...)"` 里**会执行命令替换**，brief 里的 `$(command)` 字面量被错误展开
- brief 里的反引号 `` `cmd` `` 在双引号里也会被 bash 执行

**正解**：
- 写 dispatcher Python 脚本读 brief 文件后 spawn hermes（**不**走 bash 字符串拼接）
- 或 base64 编码 brief 后通过 `python3 -c "import base64; print(base64.b64decode('...').decode())"` 解码传给 hermes

**检测命令**：
```bash
grep -cE '\$\(|\$\{|\\\$\{|`[^`]+`' /tmp/brief.md
# 命中 > 0 → 必须走 dispatcher
```

## 4. dispatch wrapper 标准模式

**已验证可用**：`/tmp/hermes_dispatch.py`（brief size up to 8KB / b64 12KB 都能稳定传）

```python
#!/usr/bin/env python3
from __future__ import annotations
import base64, os, subprocess, sys

def decode_brief() -> str:
    if path := os.environ.get("HERMES_BRIEF_FILE"):
        return open(path, "r", encoding="utf-8").read()
    b64 = os.environ.get("HERMES_BRIEF_B64", "")
    if not b64:
        sys.stderr.write("HERMES_BRIEF_B64 or HERMES_BRIEF_FILE must be set\n")
        sys.exit(2)
    return base64.b64decode(b64).decode("utf-8")

def main() -> int:
    profile = os.environ.get("HERMES_PROFILE", "default")
    brief = decode_brief()
    cmd = ["hermes", "--profile", profile, "--cli", "--yolo", "-z", brief]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = proc.stdout or ""
    sys.stdout.write("\n".join(out.splitlines()[-200:]) + "\n")
    sys.stdout.write(f"\n--- hermes exit code: {proc.returncode} ---\n")
    return proc.returncode

if __name__ == "__main__":
    raise SystemExit(main())
```

**启动命令**：
```bash
chmod 700 /tmp/hermes_dispatch.py
HERMES_PROFILE=<p> HERMES_BRIEF_FILE=/tmp/brief_<p>_<task>.md python3 /tmp/hermes_dispatch.py
```

## 5. provider quota 耗尽 → 换 OAuth profile

**场景**：原派 profile 用 Gemini 配额耗尽（HTTP 429 "quota exhausted"），任务挂掉。

**处置（实测 2026-06-14）**：
- 换 **白虎 (baihu)** 走 openai-codex OAuth，**不**依赖 Gemini
- 或换 **青龙 (qinglong)**（但青龙默认也走 Gemini，需先切 model/provider）
- 验证 OAuth profile 通：`hermes --profile baihu -z "OK"` 期望返回 `OK`

**重派 = 换载体 = 换 profile**。

## 6. brief 文件权限

- `chmod 600 /tmp/brief_*.md` —— brief 含敏感边界/凭证风险段，0600 必备
- `chmod 700 /tmp/hermes_dispatch.py` —— dispatcher 自身可执行

## 7. File-mutation verifier 误报

**症状**：hermes --profile 派工末尾输出 `⚠️ File-mutation verifier: 1 file(s) were NOT modified this turn`，看起来失败，但实际 mtime + size 已变。

**根因**：cross-profile write 软 guard 触发 verifier 告警（即使实际写入成功）。

**正解**：
- 用 `ls -la <file>` + `stat <file>` 验证实际 mtime + size
- 改派 default profile（m3）跨 profile 写（朱雀已裁决 ii 路径）

## 8. gitignore review/commit 跳过

**主公 2026-06-14 明确**：所有 `.gitignore` 目录（profiles/、MacClaw 等）**不需要 review**，跳过即可。

**白虎/青龙 review brief 标准段**：
- `.hermes/` 仓库 = 主仓库，可 review + commit
- `hermes-agent/` 只审查不 commit
- `MacClaw / profiles/` 不在 git 范围
