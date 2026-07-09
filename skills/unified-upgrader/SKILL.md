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
| low | snapshot → update → smoke → rollback | true | hermes-lark, smallcode, codebase-memory-mcp, opencode |
| medium | 只检测不更新 | false | openai-codex-cli, cloakbrowser |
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

- `~/.hermes/scripts/cron/weekly_skill_upgrade_sunday.sh`：保留共存，不删。Phase 5 评估后决定是否 deprecate。
- 新 skill 复用旧脚本 7 块检测逻辑作为第一版 registry。

## 约束

- 不改 hermes-agent 仓库源码
- 不改 provider / 凭证 / .env 文件
- 不在报告/输出里写明文 key/token
- 不碰常驻进程（pid 3887 / 4466 / 20313 / dashboard 等）
- 不在 unified-upgrader 里做凭证轮换（Red 项；如发现报告给大象）

## 移除组件

移除一个组件需要**原子性修改 3 个文件**，否则统一升级器会在下次运行时报错：

| 文件 | 修改内容 |
|------|---------|
| `registry.yaml` | 删除整个组件条目（含注释头） |
| `high-risk-policy.yaml` | 如果组件在清单中，删除对应条目 |
| `SKILL.md` | 如果组件在风险等级表/示例中出现，删除引用 |

### ⚠️ Pitfall: patch 工具修改 YAML 可能破坏结构

删除 YAML 数组元素时，如果 `old_string` 包含的内容跨多个数组项，patch 可能留下不完整的 YAML 结构（缩进错位、键名缺失、条目合并到上一个对象中）。

**修复后的安全流程（2026-06-25 实战验证）：**

1. 先确认 3 个文件的精确 old_string 都是**唯一的**（含前后注释头提高唯一性）
2. 每次 patch 后**立即 `lint` 验证**（YAML 文件用 `python3 -c "import yaml; yaml.safe_load(open('path'))"`）
3. 如果 YAML 结构断裂，**不要追加 patch**——用 `read_file` 确认当前结构后，一次性的完整修复 patch（恢复被删除的同级条目 + 修正错误的键归属）
4. patch 完成后用 `git diff` 确认只有目标变更

**案例（2026-06-25 understand-anything-active 清理）：** 删除 high-risk-policy.yaml 中的组件条目后，`cloakbrowser` 获取了 `codex-cli-launchd-autoupdate` 的 `update_policy: report_conflict_only`（缩进错位），需要第二次 patch 恢复正确结构。
