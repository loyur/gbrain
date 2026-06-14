---
name: unified-upgrader
description: "每周六 07:00 统一检测并按组件策略更新日常使用的 skill/plugin/app/tooling。32 组件覆盖：Hermes/bundled/npm/git/llama.cpp/GGUF/Python venv/MCP/vendored browser。"
version: 2
---

# unified-upgrader

> 每周六 07:00 Asia/Shanghai 统一检测并按组件策略更新日常使用 skill/plugin/app/tooling。

## 身份

统一升级器。覆盖 32 个日常组件：Hermes 自身 / bundled / npm / git-based / llama.cpp / GGUF / Python venv / MCP/凭证 / vendored browser 等。

## 文件结构

```
skills/unified-upgrader/
  SKILL.md              ← 本文件
  cli.py                ← 唯一升级入口 CLI
  registry.yaml         ← 32 组件注册表 (type/source/version_cmd/update_cmd/rollback_cmd/smoke_cmd/auto_update)
  high-risk-policy.yaml ← 高风险组件更新策略 (approve_required/manual_only/checksum)

scripts/cron/
  unified-upgrader-weekly.sh  ← no-agent cron 包装脚本

reports/unified-upgrader/
  baseline/<date>.json  ← 版本 baseline 快照
  <date>.json           ← 每次 check 报告
  <date>-auto-update.json ← auto-update 结果

logs/unified-upgrader/
  <timestamp>.log       ← 运行日志

state/unified-upgrader/
  last-run.json         ← 最近一次运行状态
```

## CLI 使用

```bash
# 干跑检测（只读，不安装/不更新任何东西）
python3 skills/unified-upgrader/cli.py --run-mode check

# 干跑 + 计算哪些可更新（不实际更新）
python3 skills/unified-upgrader/cli.py --run-mode dry-run

# 自动更新（仅 auto_update=true 组件）
python3 skills/unified-upgrader/cli.py --run-mode auto-update

# 指定输出路径
python3 skills/unified-upgrader/cli.py --run-mode check --output reports/unified-upgrader/baseline/2026-06-14.json

# 只检测单个组件
python3 skills/unified-upgrader/cli.py --run-mode check --component smallcode
```

## 机制

- 首跑 dry-run/check + 低风险自动更新 + 高风险报告待批
- 组件级 `auto_update` 策略，不全局一刀切
- `cli.py` 是唯一升级入口；shell 脚本只设环境、调用 CLI、收集退出码
- registry 是开放集合，新增组件只改 `registry.yaml`，不改调度脚本
- 日志/报告默认脱敏，禁止打印 token/key

## 风险等级

| risk | 策略 | auto_update | 示例 |
|---|---|---|---|
| low | dry-run 首跑后 auto apply | true | smallcode, codegraph, hermes-lark, opencode, claude-code |
| medium | auto apply + smoke; 失败回滚 | false (Phase 2+) | Codex CLI（需处理 launchd 重叠）, cloakbrowser |
| high | dry_run_only / approve_required | false | Hermes core, llama.cpp, Python, Node, Bun, Rainevo/gbrain |
| artifact | manual approve + checksum + atomic swap | false | GGUF 模型 |
| credential | health check only | false | zsxq/jiuyan/lark/zhipu MCP |

## auto_update=true 组件（Phase 2 低风险自动更新）

| 组件 | 类型 | smoke |
|---|---|---|
| hermes-lark | npm | hermes-lark --version |
| smallcode | npm | smallcode --version |
| codegraph | npm | codegraph --version |
| opencode | npm | opencode --version |
| claude-code | npm | claude --version |
| understand-anything-candidate | git | plugin paths exist; active not switched |

## 调度

- 每周六 07:00 Asia/Shanghai，Hermes cron no-agent job
- Job ID: `unified-upgrader-weekly`
- delivery: errors-only 到飞书（成功静默 `[SILENT]`）
- 成功静默，失败/阻塞/需批准立即报

## 高风险组件策略

见 `high-risk-policy.yaml`。关键规则：

- 高风险组件默认 `dry_run_only`，只在 check 报告中报备
- 更新需要主公显式确认（passphrase / 飞书 / CLI 交互）
- 更新前必须生成 snapshot（版本/commit/sha256）
- 更新后必须 smoke test
- smoke 失败自动回滚

## 与旧脚本的关系

- `scripts/cron/weekly_skill_upgrade_sunday.sh`：保留共存，不删。Phase 5 评估后决定是否 deprecate。
- 新 skill 复用旧脚本 7 块检测逻辑作为第一版 registry。

## 约束

- 不改 hermes-agent 仓库源码
- 不改 provider / 凭证 / .env 文件
- 不在报告/输出里写明文 key/token
- 高风险组件更新需主公确认后才执行
