---
name: unified-upgrader
description: "每周六 07:00 统一检测并按组件策略更新日常使用的 skill/plugin/app/tooling。32 组件覆盖：Hermes/bundled/npm/git/llama.cpp/GGUF/Python venv/MCP/vendored browser。模式(B) 全自动 apply + 安全网。"
version: 3
---

# unified-upgrader

> 每周六 07:00 Asia/Shanghai 统一检测并按组件策略更新日常使用 skill/plugin/app/tooling。
> **模式 (B) 全自动 apply** + 安全网（snapshot + rollback + smoke test）。

## 身份

统一升级器。覆盖 32 个日常组件：Hermes 自身 / bundled / npm / git-based / llama.cpp / GGUF / Python venv / MCP/凭证 / vendored browser 等。

## 模式 (B) 全自动 apply + 安全网

- **auto_update=true 组件**：snapshot → update → smoke test → (rollback on smoke failure)
- **auto_update=false 组件**：只检测不更新，报告中列出状态
- **高风险首跑强制 dry-run**：凭证/brew/venv/launchd 类型首次运行只做 dry-run，标记 `.first_run_<name>` 后后续仍只检测
- **安全网不可省**：
  - 每个更新组件**必须带 snapshot**（版本/commit/sha256）
  - 每个更新组件**必须跑 smoke test**
  - smoke 失败**自动回滚**
  - 回滚失败 → 立即中止 + 飞书报警
- **默认静默**：成功无飞书推送；失败/阻塞/回滚失败立即报

## 文件结构

```
skills/unified-upgrader/
  SKILL.md              ← 本文件
  cli.py                ← 唯一升级入口 CLI
  registry.yaml         ← 32 组件注册表
  high-risk-policy.yaml ← 高风险组件更新策略

scripts/cron/
  unified-upgrader-weekly.sh  ← no-agent cron 包装脚本

reports/unified-upgrader/
  <date>/dry-run.md      ← 每次运行报告
  <date>.json            ← JSON 格式报告

logs/unified-upgrader/
  <timestamp>.log        ← 运行日志

state/unified-upgrader/
  last-run.json          ← 最近一次运行状态
  snapshots/<run_id>/    ← 更新前快照
  .first_run_<name>      ← 首跑标记文件
```

## CLI 使用

```bash
# 列出所有组件及版本状态
python3 -m skills.unified_upgrader.cli list

# 全量检测（dry-run，不更新任何东西）
python3 -m skills.unified_upgrader.cli run --all --dry-run

# 全量自动更新（auto_update=true 组件）
python3 -m skills.unified_upgrader.cli run --all

# 更新单个组件
python3 -m skills.unified_upgrader.cli run --component <name>

# 回滚指定 run 的组件
python3 -m skills.unified_upgrader.cli rollback --run-id <run_id> [--component <name>]

# 兼容旧命令（dry-run 别名）
python3 -m skills.unified_upgrader.cli dry-run
```

## 机制

- `cli.py` 是唯一升级入口；shell 脚本只设环境、调用 CLI、收集退出码
- registry 是开放集合，新增组件只改 `registry.yaml`，不改调度脚本
- 日志/报告默认脱敏，禁止打印 token/key
- 退出码：0=成功, 1=内部错误, 2=更新/回滚失败

## 风险等级与策略

| risk | 策略 | auto_update | 示例 |
|---|---|---|---|
| low | snapshot → update → smoke → rollback | true | hermes-lark, smallcode, codegraph, opencode, understand-anything-candidate |
| medium | 只检测不更新 | false | openai-codex-cli, understand-anything-active, cloakbrowser |
| high | 只检测不更新 | false | Hermes core, llama.cpp, Python, Node, Bun, Rainevo/gbrain, venvs, GGUF |
| artifact | 只检测不更新 | false | GGUF 模型 |
| credential | 只健康检查 | false | zsxq/lark/jiuyan MCP |

## 调度

- 每周六 07:00 Asia/Shanghai，Hermes cron no-agent job
- Job ID: `unified-upgrader-weekly`
- delivery: errors-only 到飞书（成功静默 `[SILENT]`）
- 成功静默，失败/阻塞/需批准立即报
- 超时 2h（7200s）

## 高风险组件策略

见 `high-risk-policy.yaml`。关键规则：

- 高风险组件默认只检测不更新
- 更新需要主公显式确认
- 更新前必须生成 snapshot（版本/commit/sha256）
- 更新后必须 smoke test
- smoke 失败自动回滚

## Usage-Aware 动态优先级（方向 A：skill-index 联动）

unified-upgrader 在 `run --all` 时自动读取 `reports/skill-index/latest.json`（max_age=8天），为 auto_update=true 组件叠加使用频率感知：

| skill-index 分类 | 对 auto_update=true 组件的影响 | Priority |
|---|---|---|
| Core（高频） | 正常更新，最先处理 | 0 |
| Occasional（偶尔） | 正常更新，次优先级 | 1 |
| Standby（待命） | 降级为 dry-run，status=`usage-aware-held` | 2 |
| Unused（长期未用） | 降级为 dry-run，status=`usage-aware-held` | 3 |
| 无 SKILL.md 匹配 | 保持 registry.yaml 原行为（priority=999） | 999 |

**映射策略**：组件名精确匹配 skill-index skill name → 子串包含模糊匹配（取最短名称优先）。skill-index 数据缺失/过期时静默 fallback 到原行为。

**前提**：auto_update 组件需有对应 SKILL.md（被 skill-index 追踪），否则永远走 fallback。报告新增 Usage Class / Priority 列和独立 Usage-Aware Held section。

## 与旧脚本的关系

- `scripts/cron/weekly_skill_upgrade_sunday.sh`：保留共存，不删。Phase 5 评估后决定是否 deprecate。
- 新 skill 复用旧脚本 7 块检测逻辑作为第一版 registry。

## 约束

- 不改 hermes-agent 仓库源码
- 不改 provider / 凭证 / .env 文件
- 不在报告/输出里写明文 key/token
- 不碰常驻进程（pid 3887 / 4466 / 20313 / dashboard 等）
- 不在 unified-upgrader 里做凭证轮换（Red 项；如发现报告给大象）
