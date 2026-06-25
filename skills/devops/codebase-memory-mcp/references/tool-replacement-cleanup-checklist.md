# 工具/技能替换清理清单

> 2026-06-25 实战：Understand-Anything → codebase-memory-mcp
> 本 checklist 适用于在 Hermes 生态中停用/替换任何一个工具或 skill 时的全量清理动作。

## 为什么要全量扫描

Hermes 的组件间耦合不是单点引用，而是分散在多个子系统中的：
- 安装 + 配置
- Cron 调度
- Skill 索引
- 角色 skill 引用（如 qwen27b runbook 表）
- 其他 skill 的条件逻辑（如 rainevo active_recall.py 硬编码 ARCH_GRAPH 路径）
- 审查脚本（如 codex_review_gate.sh）
- 版本升级巡检（如 unified-upgrader registry + 策略 + SKILL.md 风险表）
- 测试用例

遗漏任意一处都会导致：
- 死 cron 持续报错
- 旧 skill 被 curator 误删（转场瞬态）
- 编译/运行期硬编码路径炸裂
- 审查模板残留无用字段

## 标准化清理清单

### 1. 标识阶段

```bash
# 全量 grep 旧工具名
grep -rn 'understand-anything' --include='*.md' --include='*.py' --include='*.sh' --include='*.yaml' --include='*.json' ~/.hermes/ | grep -v venv | grep -v __pycache__ | grep -v state-snapshots
```

### 2. 清理顺序（按风险从高到低）

| # | 组件 | 动作 | 风险 | 实战参考 |
|---|------|------|------|---------|
| 1 | **二进制/仓库目录** | `rm -rf` | 低（确定不再使用） | 删 `~/.understand-anything/` |
| 2 | **Cron job** | `cronjob(action='remove', job_id='...')` | 高（否则持续空跑/报错） | 删 `understand-anything-update-weekly` + `understand-anything-suggestions-weekly` |
| 3 | **Cron 脚本文件** | `rm` | 中 | 删 `scripts/cron/no_agent/*understand-anything*.sh` + `scripts/cron/*understand-anything*.sh` |
| 4 | **Skill (SKILL.md)** | `skill_manage(action='delete')` | 中 | 删 `.disabled/understand-anything` |
| 5 | **Unified-upgrader registry** | 编辑 `registry.yaml` | 中（否则下次 upgrader 报找不到路径） | 删 understand-anything-candidate + understand-anything-active 条目 |
| 6 | **Unified-upgrader high-risk-policy** | 编辑 `high-risk-policy.yaml` | 中 | 删对应条目 + 更新低风险注释行 |
| 7 | **Unified-upgrader SKILL.md 风险表** | 编辑 | 低 | 更新 low/medium 示例列 |
| 8 | **其他 skill 的显式引用行** | 逐 skill patch | 中（编译/排版错误） | 如 `qwen27b/SKILL.md` 工具对比表 |
| 9 | **其他 skill 的条件逻辑** | 逐文件 patch | 高（运行期 ImportError/FileNotFoundError） | 如 `rainevo/scripts/active_recall.py` 的 `ARCH_GRAPH` 硬编码路径 |
| 10 | **审查脚本模板** | 编辑 | 中（残留变量引 None） | 如 `codex_review_gate.sh` 的 `UNDERSTAND_ANYTHING_NOTICE` 变量 + 模板引用 |
| 11 | **测试用例** | 编辑 | 低 | 如 `tests/fixtures/rainevo_recall_cases.jsonl` |
| 12 | **Upgrader 快照文件** | `rm -rf` | 低 | 如 `snapshots/*/understand-anything-candidate.json` |
| 13 | **Memory 更新** | `memory(action='add')` | 低 | 记录替换事实 |

### 3. 交叉验证（清理后确认无残留）

```bash
# 确认无残留引用（理想：0 条，incidents/ + state-snapshots/ 可豁免）
grep -rn 'understand-anything' ~/.hermes/ --include='*.md' --include='*.py' --include='*.sh' --include='*.yaml' --include='*.json' | grep -v venv | grep -v __pycache__ | grep -v state-snapshots | grep -v incidents | grep -v cron/jobs.config.json

# 确认 cron 已清除
cronjob(action='list') | grep -i 'understand-anything'

# 确认 skill 已清除
ls ~/.hermes/skills/.disabled/ | grep -i 'understand-anything'

# 确认统一升级器不再报错
cd ~/.hermes && python3 -m pip install pyyaml -q 2>/dev/null; python3 -c "import yaml; yaml.safe_load(open('skills/unified-upgrader/registry.yaml'))" && python3 -c "import yaml; yaml.safe_load(open('skills/unified-upgrader/high-risk-policy.yaml'))"
```

### 4. 补充动作

- **保留备份**：`incidents/` 和 `state-snapshots/` 中的历史记录保留不改
- **新增 skill**：创建新工具的 skill（含 triggers、使用场景、角色分工、与现有工具边界表）
- **Hermes MCP 注册**：通过 `hermes config set mcp_servers.<name>.*` 逐字段注册（patch 被安全保护拒绝时的正确方式）

## 本次实战数据

| 指标 | 值 |
|------|-----|
| 清理的 cron jobs | 2 |
| 删除的脚本文件 | 3 |
| 删除的 skill | 1（.disabled 目录） |
| 编辑的 registry/policy 文件 | 3（unified-upgrader） |
| 编辑的 skill/脚本文件 | 5 |
| 惰性文件（保留历史不改） | 3（incidents/ backups, state-snapshots, cron/jobs.config.json） |
| 总操作项 | 16+ |
