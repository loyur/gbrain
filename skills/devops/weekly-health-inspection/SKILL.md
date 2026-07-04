---
name: weekly-health-inspection
description: 朱雀执行周级系统健康排查——扫描 cron 运行状态、git 工作树、磁盘空间、系统资源、state.db，输出结构化优化计划并注册 auto-evolution 候选。适用于主公要求"排查近期运行状态"、"输出优化计划"、"定期巡检"场景。
triggers:
  - "排查近期运行状态"
  - "输出优化计划"
  - "周排查"
  - "定期巡检"
  - "health check 周报"
  - "系统运行状态排查"
  - "输出优化计划供 auto-evolution"
  - "周检"
  - "优化计划"
  - "系统健康排查"
  - "最近一周运行状态"
---

# 周级系统健康排查

## 角色边界

你是**朱雀(zhuque)**，只出方案、不下结论修、不修改文件和配置。

产出标准输出格式：`优化计划.md`，含 P0/P1/P2 优先级、每个优化项的现象/根因/建议/预期收益/难度/角色，以及 auto-evolution 候选池注册段。

## 触发条件

主公明确要求以下场景之一即加载本 skill：

- "排查最近一周运行状态"
- "看看最近系统有什么问题"
- "输出现阶段优化计划"
- "做一次全面健康检查"
- "出优化计划供 auto-evolution 拣选"
- "周检"、"周排查"、"每周巡检"

## 数据源清单

每次排查必须采集以下 **5 个数据源**，缺一不可（互不依赖，可并行检查）：

### 1. Cron 运行状态（jobs.json）

```python
import json
with open('/Users/loyuruan/.hermes/cron/jobs.json') as f:
    jobs = json.load(f)
jlist = jobs.get('jobs', [])  # 注意：是 list 不是 dict！
```

**结构陷阱**：`jobs.json` 的 `jobs` 字段是 **list of dicts**，不是 dict of dicts。每个元素的 `state` 字段可以是字符串 `"scheduled"` 或 dict（含 `runs`）。`last_status` 可能为 `"ok"`/`"error"`/`None`。

**必查项**：
- 状态分布（ok/error/none 各多少个）
- 详细查看 `last_status == "error"` 的 job：name、schedule、last_error、last_delivery_error
- 确认已知 fix 是否已落地（git log + script 当前内容对比）
- `last_status == None` 的新建 job：是否有 enabled=True 但从未运行过的
- disabled job 的残留 error 是否应清理

### 2. Git 历史与工作树（~/.hermes）

```bash
# 近一周 commit 概览
cd ~/.hermes && git log --oneline --since="YYYY-MM-DD" --until="YYYY-MM-DD"

# working tree 堆积
cd ~/.hermes && git status --short
# 分类：M = modified, M（左列）= staged, ?? = untracked
```

**分析要点**：
- commit 密度反映修复活跃度
- working tree 堆积数 > 15 说明 review_gate 或结晶环节卡住
- 区分 modified（已跟踪但未提交）vs untracked（新建文件）
- untracked 的 reference/ 文件多为调研/排查产出，需检查是否适合保留

### 3. 系统资源与磁盘空间

```bash
# 整体磁盘
df -h /
uptime
# ~/.hermes 各子目录大小（按降序）
du -sh ~/.hermes/*/ | sort -rh | head -15
# 深入可疑大目录
du -sh ~/.hermes/model_tuning/*/ | sort -rh
du -sh ~/.hermes/external_archive/*/ | sort -rh
du -sh ~/.hermes/models/*/ | sort -rh
```

**常见空间占用大户**：
- `model_tuning/` — 微调残留，通常可回收 100GB+。实际执行清理可参考 `references/model-tuning-cleanup-execution.md`
- `external_archive/old-models/` — 旧模型归档。清理执行可参考 `references/external-archive-cleanup.md`
- `models/gguf/` — 本地 GGUF 模型文件
- `skills/SupremeFormless/` — data 目录、venv
- `state/compile_plans/` — wiki 编译 JSON 堆积（2213+ 文件常见）
- `logs/` — 日志积累
- `profiles/*/` — 各 profile 的 state.db、venv 等

### 4. state.db 健康

```python
import sqlite3
db = sqlite3.connect('/Users/loyuruan/.hermes/state.db')
cur = db.execute("SELECT name FROM sqlite_master WHERE type='table'")
tables = cur.fetchall()
# 检查 sessions 表是否存在
cur = db.execute('SELECT COUNT(*) FROM sessions')
cur = db.execute('SELECT MAX(ended_at) FROM sessions')
# 若 latest session 为空或 < 4 天前，说明写入可能停滞
```

### 5. 各 profile 状态

```bash
ls ~/.hermes/profiles/*/config.yaml
# 检查是否有异常的 git 分支情况
for profile in qinglong baihu xuanwu zhuque; do
  if [ -d ~/.hermes/profiles/$profile ]; then
    cd ~/.hermes/profiles/$profile && git log --oneline -3
  fi
done
```

## 已知 pitfall 清单

### jobs.json 是 list of dicts，不是 dict of dicts（高频踩坑）

`jobs.json` 的 `jobs` 字段是 **list**。遍历时必须用 `for j in jlist:` 而不是 `for jid, j in jlist.items()`。每个 job dict 包含：
- `id`, `name`, `description`, `enabled`
- `schedule`: `{"kind": "cron", "expr": "...", "tz": "Asia/Shanghai"}`
- `last_status`: `"ok"` / `"error"` / `None`
- `last_error`: 字符串（可能含 stdout + stderr 片段）；`None` 表示无错误
- `last_delivery_error`: 投递层 error，与 `last_error` 独立
- `state`: 可为字符串 `"scheduled"` 或 dict（含 `runs` 列表）
- `no_agent`: bool 字段
- `deliver`: 投递方式

### `last_status` 为 None 不代表故障

新建 cron 首次 `last_status` 为 `None`。用 `last_run_at` 辅助判断：若 `last_run_at is None` 且 `next_run_at` 在未来，则只是未到首调窗口。

### disabled job 的 `last_status=error` 是历史快照

禁用 job 的 `last_error` 是最后运行的快照，**不会自动覆写**。不要误判为"当前可复现的 error"。先检查 `enabled` 字段。

### `last_error` 可能包含 stale 旧错误

jobs.json 只在每次 run 成功时才覆写 `last_error` 为 `None`。如果 job 使用了新的 wrapper/修复但没有再次 run（next_run 未到），`last_error` 仍保留旧错误。需要结合 git log fix commit 时间 + next_run_at 判断是否为已修待验证。

### Feishu 投递错误与业务错误分离

`last_delivery_error` 与 `last_error` 独立。常见投递 error `[99992402] field validation failed` 是消息格式问题，不在业务脚本层面。`deliver: "origin"` 的 job 如果投递失败但业务成功，`last_status=ok` 但 `last_delivery_error` 非空。

### `last_success` 字段可能始终为 None 即使运行成功

部分 cron job 的 `last_success` 字段可能始终为 `None`（即使多次成功），这是 runner 的物理实现行为——不能以 `last_success is None` 作为"从未成功过"的判定依据。更可靠的是看 output 目录是否有产出文件。

## 优化计划输出格式

输出为 `/tmp/` 下的 `.md` 文件，规范结构如下：

### Executive Summary
- 整体健康度一句话总结
- 问题清单表格（#，优先级，问题，类别，难度）

### 优先级 P0（迫切）
表格：| # | 优化项 | 问题/现象 | 建议方案 | 预期收益 | 难度 | 涉及角色 |

### 优先级 P1（重要）
同上格式

### 优先级 P2（建议）
同上格式

### 候选池注册（供 auto-evolution 拣选执行）
```yaml
candidates:
  - target: <kebab-case-identifier>
    priority: P0/P1/P2
    risk: low/medium/high
    scope: <涉及的文件/模块范围描述>
    allowed_files: <可供修改的路径>
    primary_role: qinglong/baihu/xuanwu
```

### 各优化项必须包含
1. **现象/数据**（当前值、代码行、日志行）
2. **根因分析**（1-2 句话）
3. **修复/优化建议**（具体改什么）
4. **预期收益**（量化，如"恢复 1 次/周自动投递"）
5. **难度判定**（L1-L4，按 hermes-routing-brain §难度判定）
6. **执行角色建议**（白虎/青龙/玄武）

## 验证

排查完成后验证：
- [ ] 5 个数据源均已采集（cron / git / disk / state.db / profiles）
- [ ] 每项优化包含现象/根因/建议/收益/难度/角色
- [ ] auto-evolution 候选段格式正确（YAML 可解析）
- [ ] 未修改任何文件、未 commit、未配置 cron
