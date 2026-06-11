---
name: hermes-config-mgmt
title: Hermes Configuration Management
description: Manage Hermes approvals, cron, profiles, fallback models, memory systems, and config-safe editing.
triggers:
  - "改权限"
  - "approvals.mode"
  - "最大权限"
  - "开启权限"
  - "cron_mode"
  - "fallback 模型"
  - "fallback model"
  - "模型矩阵"
  - "修改配置"
  - "profile config"
  - "记忆系统"
  - "memory vs rainevo"
  - "权限门槛"
  - "不弹确认"
  - "批量改 cron"
  - "cron 通知都发到"
  - "config.yaml 修改"
  - "gitignore profiles"
  - "memory 容量"
  - "内存满"
  - "memory 已满"
brain_first: false
---

# Hermes Configuration Management

## 1. Approvals / Permissions

### 前置知识

Hermes 的安全审批配置在 `~/.hermes/config.yaml` 的 `approvals:` 段。

关键字段：

| 字段 | 值 | 含义 |
|------|-----|------|
| `approvals.mode` | `manual` | 每条命令需用户手动审批 |
| `approvals.mode` | `auto` | 命令自动执行，不再弹确认 |
| `approvals.cron_mode` | `deny` | cron 任务不得执行代码（`execute_code` 会被拒绝） |
| `approvals.cron_mode` | `auto` | cron 任务可执行代码 |

### 操作原则

```bash
# 查看当前 approvals 配置
grep -A 10 '^approvals:' ~/.hermes/config.yaml
```

`approvals.mode` / `approvals.cron_mode` 属于高后果配置。修改前必须确认目标值、影响范围和回滚方式；修改后必须检查 diff，并验证 gateway/cron 行为。

不要用行级 `sed` 修改敏感 YAML。优先使用结构化 YAML 编辑或 `apply_patch` 做小范围变更，避免误改相邻键或残留孤儿行。

### gateway 重启

改完后 gateway 需要重启才能生效。重启后 `config.yaml` 可能会自动追加已审批命令的记录到 `command_allowlist`，属正常行为。

### `execute_code` 阻断

在 `approvals.cron_mode=deny` 时，execute_code 会被安全策略阻断（错误："BLOCKED: execute_code runs arbitrary local Python... Cron jobs run without a user present to approve it"）。

切换 `approvals.cron_mode=auto` 后，execute_code 在 cron 场景下可正常使用。

## 2. Cron 管理

### 批量修改 cron 交付目标

场景：所有 cron 通知改发到微信。

```yaml
deliver: "weixin"   # 交付通道
```

Hermes 当前不支持一次更新多个 cron job。需要逐个调用 `cronjob(action="update", job_id="...", deliver="weixin")`。

只有在用户明确确认 `approvals.cron_mode=auto` 后，才可考虑用 `execute_code` 批量操作；否则逐个调用 `cronjob(action="update", ...)`。

### 查看所有 cron

```python
# 用 execute_code 获取 cron 列表
from hermes_tools import cronjob
result = cronjob(action="list")
```

### Cron 路由异常诊断与处理

**场景：** 大象（main/default profile）收到一个 cron 任务，但该任务的 `agentId` 配置为 qingshe / qinglong / xuanwu 等非 main profile。此时任务负载不完整（payload 中的 shell 命令未被传递），大象无法直接执行。

**诊断步骤：**

1. **判断是否为路由异常** — 检查任务 prompt 是否只包含通用 cron 头部（无具体 payload 指令）。如果只有 `[IMPORTANT: You are running as a scheduled cron job...]` 而无具体任务描述，高度怀疑路由异常。
2. **在 jobs.json 中定位原始配置** — 读取 `~/.hermes/cron/jobs.json`，按 job id/name 搜索配置：
   ```python
   import json
   data = json.load(open("/Users/loyuruan/.hermes/cron/jobs.json"))
   for j in data.get("jobs", []):
       if "huben" in j.get("id","").lower() or "huben" in j.get("name",""):
           print(j["agentId"], j.get("payload",{}).get("kind"))
   ```
3. **比对实际 agent** — 如果 `agentId` 不为 `main`/`default` 但任务到达了大象，说明路由异常。
4. **检查历史输出** — 在 `~/.hermes/cron/output/<job-id>/` 下查看历史执行记录，确认是否每次都路由错误。
5. **检查日志文件** — 如果任务负载包含 shell 命令（如 `exec:` 前缀），检查目标日志文件是否存在：`ls ~/.hermes/logs/system_crontab/<job-name>.log 2>/dev/null`。不存在说明脚本从未被调用。

**处理方式（大象视角）：**

| 情况 | 处理 |
|------|------|
| 已知问题（已由 cron-heal-watcher 报告） | 💡 [SILENT] — 避免重复通知 |
| 首次发现 / 尚无报告 | 🔔 产生诊断报告（包含 job id、配置的 agentId、payload 类型、影响范围），不依赖 cron-heal-watcher 单独报告 |
| 任务 payload 包含可执行的 shell 命令 | 检查日志路径是否必存，确认脚本从未调用；如果有高后果（今日完全未执行），在报告中标注 "影响：今日完全未执行" |
| payload 是 `agentTurn` 类型且无 shell 命令 | 检查是否为需要大象主动派工给正确 profile 的任务（如评分再平衡、每日信息汇总），若是则用 `delegate_task` 派工给目标 agent |

**常见错误：**
- 大象直接 [SILENT] 跳过 payload 类型为 `agentTurn` 的 cron 任务 — 这可能掩盖路由问题，导致关键任务整日未执行
- 重复报告已由 cron-heal-watcher 送达用户的问题 — cron-heal-watcher 每 3 小时运行一次，其报告已通过 weixin 送达用户；大象见到同一问题无需重复
- **`last_status: "ok"` 不保证执行！** 当 cron job 的 `agentId` 非 `main`/`default` 时，`last_status` 只反映大象会话是否正常结束，**不代表目标脚本或 payload 实际执行了**。前述 huben 案例的 `last_status` 为空/异常反而更诚实；wiki-route-22-20-final 案中状态为 `"ok"` 但实际是空跑。**必须验证产出物（日志文件、编译计划、输出目录）才能确认执行。**

**触发条件：** 当大象的 cron 会话 prompt 只包含通用的 cron header（< 200 字符，无具体 payload 指令），且 `~/.hermes/cron/jobs.json` 中存在该 id 但 `agentId` 不为 `main`。

**同一问题的两个案例：**
- `references/cron-routing-misroute-case-huben-2026-06-11.md` — huben-forward-regular (agentId: qingshe, 虚假异常)
- `references/cron-routing-misroute-case-wiki-2026-06-11.md` — wiki-route-22-20-final (agentId: xuanwu, 虚假正常)

### Cron 唤醒 — 正常间隙诊断

**场景：** 大象被 cron tick 唤醒，所有该时段 job 已按各自 `agentId` 正确执行，当前时间窗口无待执行任务。

**与路由异常的区别：** 路由异常是 `agentId` 不匹配且任务实际未执行；正常间隙是任务已正确路由，大象被 tick 唤醒时恰好处于两次调度之间。

**处理原则：** 核实所有 job 均已按计划执行后，直接 [SILENT]。不产生告警，不重复通知。

诊断流程详见参考文件 `references/cron-wake-idle-diagnosis-2026-06-11.md`。

## 3. Profile 配置管理

### 关键约束：profiles 在 gitignore 中

`~/.hermes/.gitignore` 包含 `/profiles/`，意味着：

- `profiles/zhuque/config.yaml`、`profiles/qinglong/config.yaml` 等**不受 git 跟踪**
- 对 profile 配置的变更 **无法通过 git commit 保留历史**
- 只能直接改磁盘文件，或通过文档（AGENTS.md）同步记录

### 模型 fallback 矩阵

每个 profile 有自己的 `fallback_model:` 段。结构：

```yaml
fallback_model:
- provider: zhipu
  model: glm-5.1
- provider: deepseek
  model: deepseek-v4-flash
```

查询方式：

```bash
for p in zhuque xuanwu qinglong qingshe baihu; do
  echo "=== $p ==="
  grep -A 4 'fallback_model:' ~/.hermes/profiles/$p/config.yaml
done
```

⚠️ **模型矩阵不再硬编码在任何文档中。** 模型/fallback 的唯一权威来源是各 profile 的 `config.yaml`。AGENTS.md 和 roles.md 中的模型矩阵表已删除（2026-06-11），因为多处副本互相冲突（已发现青龙 fallback 在 AGENTS.md、roles.md、profile config 三处不一致）。

查询各角色当前模型：
```bash
for p in default zhuque xuanwu qinglong qingshe baihu; do
  echo "=== $p ==="
  grep -E '^  default:|^fallback_model:' ~/.hermes/profiles/$p/config.yaml 2>/dev/null || grep -E '^\s+default:|^fallback_model:' ~/.hermes/config.yaml
  grep -A 3 'fallback_model:' ~/.hermes/profiles/$p/config.yaml 2>/dev/null || grep -A 3 'fallback_model:' ~/.hermes/config.yaml
done
```

修改 fallback 后 **不需要** 同步 AGENTS.md（因为已不再记录模型矩阵）。

### 安全修改 YAML

**不要用行级 sed 改 YAML**（容易残留孤儿行）。优先方式：

```bash
# 小范围人工补丁，改完必须复核 diff
apply_patch <<'PATCH'
*** Begin Patch
*** Update File: path/to/config.yaml
@@
-fallback_model: []
+fallback_model:
+- provider: new-provider
+  model: new-model
*** End Patch
PATCH

git diff -- path/to/config.yaml
```

## 4. 记忆系统边界（Hermes vs Rainevo）

### 架构

Hermes 和 Rainevo 是**两套独立的记忆系统，不冲突但需要明确定界**：

| 维度 | Hermes memory | Rainevo (gbrain) |
|------|--------------|------------------|
| 定位 | 运行时短平快事实 | 结构化长期知识库 |
| 存储介质 | SQLite（~2.2K chars 上限） | gbrain pages / Supabase |
| 当前用量 | **99%**（2,182/2,200） | 空间充足 |
| 存什么 | 环境配置、用户偏好、安全规则 | 复盘、策略、Wiki、经验结晶 |
| 召回方式 | 自动注入每次会话（memory工具） | `rainevo.cli recall` / Wiki 编译 / gbrain 查询 |
| 谁写 | agent 主动调用 `memory()` | 玄武编译 / agent 写入 gbrain |

### 分界规则

- **Hermes memory 只放:** 稳定不可变配置偏好（如"用户偏好微信推送"、"时区 Asia/Shanghai"）
- **Rainevo/gbrain 管:** 一切可沉淀的结构化知识、复盘、经验结晶、Wiki
- **Hermes memory 已近乎全满（99%）**，接近上限时应优先清理由 agent 写入但已沉淀到 gbrain 的历史条目

### 查询记忆

```bash
# Rainevo 召回（长期记忆）
python3 -m skills.rainevo.cli recall "<query>"

# Hermes memory 自动注入（无需手动调用）
```

### Hermes vs Rainevo 兼容性结论

朱雀调查结论（2026-06-11）：**两个系统可共存互补，不需要 Rainevo-only 方案。**

| 冲突项 | 等级 |
|--------|------|
| `memory-core` 残留 | ✅ 已彻底清除（零文件） |
| `fusion-memory-l1-reindex` cron 归属 | ✅ 是 Rainevo 的 cron（`skills/rainevo/scripts/memory_consolidation/`），不是 Hermes 原生的 |
| `~/.hermes/memory/` 目录共享 | ⚠️ 非致命重叠（Hermes 写子目录，Rainevo 写 `.dreams/`、`.logs/`，路径不同） |
| Hermes memory tool 写入无审批 | ⚠️ 建议补充写入约束（见下方） |
| 存量 legacy 数据 | ⚠️ 可选的索引噪声（可选归档 2026-04/05 的旧文件） |

**记忆层级分工（保持现状无需改）：**

| 层级 | 负责方 | 容量 | 说明 |
|------|--------|------|------|
| L1 会话上下文 | Hermes memory | 2200 chars | 自动注入每次会话 |
| L2 用户偏好 | Hermes user_profile | 1375 chars | 自动注入 |
| L3 跨会话长期知识 | Rainevo gbrain | 无上限 | Wiki compiled → 向量索引 |
| L4 结晶/复盘/决策 | Rainevo crystallize | 按需 | 入 Wiki |
| L5 真相源 | AGENTS.md / rules/memory.md / profile `config.yaml` / gbrain | — | 不回源不被信 |

**Hermes memory 写入约束（三段约束）：**

1. **只写会话级临时备忘**：当前 session 工作上下文、任务中间状态、临时提醒
2. **禁止写入**：跨会话长期知识、复盘结论、交易决策、结构化 Wiki 内容
3. **上述禁止范围的内容统一走 Rainevo**：`python3 -m skills.rainevo.cli crystallize / write` → 入 Wiki

### 参考文件

技能目录下的 `references/memory-compatibility-summary.md` 存有朱雀完整调查报告。

## 5. OpenClaw → Hermes 配置迁移审计

2026-06-11 朱雀全面审计了 17 项共 20+ 个文件，P0 已全部修复。

**核心原则：模型矩阵只存在 profile `config.yaml` 中，不在 AGENTS.md/roles.md/SKILL.md 硬编码。**

详细审计报告（P0 修复清单 + P1 待执行计划）见 `references/openclaw-to-hermes-audit-2026-06-11.md`。

## 6. Hermes 布局规范（OpenClaw 迁移）

### 背景

当前配置从 OpenClaw 迁移而来，部分文件遵循 OpenClaw 惯例而非 Hermes 规范。

### 已知差异

| 文件 | OpenClaw 位置 | Hermes 正确位置 | 当前状态 |
|------|--------------|----------------|----------|
| `MEMORY.md` | 根目录 | `rules/memory.md` | ✅ 已迁（2026-06-11） |
| `rules/memory.md` | — | 长期铁律、约束 | ✅ 已迁（2026-06-11） |
| `SOUL.md` | 根目录 | 根目录（正确） | ✅ Hermes 通过 prefill_messages_file 注入，位置正确 |
| `IDENTITY.md` | 不需要 | 不需要 | ✅ 身份信息由 SOUL.md 承载，无需单独文件 |
| `TOOLS.md` | 不需要 | 不需要 | ✅ Hermes 自动管理 tool 描述，无需手写 |
| `USER.md` | 不需要 | 不需要 | ✅ 用户偏好由 Hermes `user_profile` 自动注入 |
| 模型矩阵表 | AGENTS.md + roles.md 中硬编码 | 不需要 | ✅ 已删除（2026-06-11），归属 profile config.yaml |

### 迁移原则

1. **设计文件（架构、设计、说明）**放根目录或 `docs/`
2. **规则文件（约束、铁律、配置）**放 `rules/`
3. **运行数据（记忆、状态、日志）**放 `memory/`、`state/`、`logs/`
4. **模型类文件**放 `models/`
5. **脚本类文件**放 `scripts/`
6. **技能类文件**放 `skills/`

### 验证规则

结构变更后执行：

```bash
python3 scripts/check_hermes_layout.py --strict
```
