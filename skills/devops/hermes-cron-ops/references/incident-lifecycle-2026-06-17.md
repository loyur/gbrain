# Incident 完整生命周期模板（立项 → 朱雀方案 → 青龙执行 → 大象验收 → Crystallize 收口）

> 2026-06-17 I-001 形态选股 SIGKILL 实战总结。本文档是大象 + 朱雀 + 青龙链式治理的完整模板，下次 incident 直接复用（拷贝 I-001 实际文档结构 + 替换事实）。

## 0. 何时升级为 Incident

满足以下任一即升级为 incident（不再走"诊断 + 补跑"轻流程）：

1. **主公明示"立项"**（最优先信号）
2. **同执行角色同任务连续失败 ≥3 次**（AGENTS.md 红线 9）
3. **根因不清 + 跨模块**（cron + 业务脚本 + DB + 飞书）
4. **修复涉及 ~10+ 文件批量改动**（结构性变更）
5. **同 fingerprint 一周 ≥3 次偶发**（按各陷阱升级阈值）

派工级别：**L4 特难**（朱雀出方案 + 青龙执行）。

---

## 1. 大象立项文档模板

**文件**：`~/.hermes/incidents/YYYY-MM-DD-I<NNN>-<short-name>.md`

**frontmatter**：
```yaml
---
incident_id: YYYY-MM-DD-I<NNN>
title: <短描述>
created_at: YYYY-MM-DDTHH:MM+08:00
created_by: 大象(main)
status: open
severity: P1 / P2 / P3
job_id: <cron job uuid>
job_name: <中文名>
next_owner: 朱雀(zhuque) — 出根因 + 治理方案
---
```

**章节大纲**（参考 I-001 §1-§8）：

### §1. 一句话结论
1-2 句话：发生了什么、当前数据是否完整、初步根因归属。

### §2. 事实链（已验证）
时间线表格 | 时间 | 事件 | 证据 |
**关键**：每条事实必须给**证据路径**（log/cron output/系统快照）——没有证据的事实在 §1+§2 不能出现。

### §3. 已排除的假设
表格 | 假设 | 验证方式 | 结果 |
常见排除项：OOM jetsam、mktemp File exists、调度配置、Python 异常、超时、DB 断连。

### §4. 待朱雀评估的假设
1. 候选 1（最可能）+ 支持证据 + 反驳 + 验证方法
2. 候选 2（次可能）
3. ...

### §5. 历史 fingerprint（最近 7 天）
表格 | 日期 | exit_code | log_size | 备注 |
**关键**：让朱雀评估"同 fingerprint 一周 ≥3 次"是否成立。

### §6. 派工 Brief（待主公确认后派朱雀）
完整 brief（含 self-contained context，朱雀无 chat 上下文也能用）。

### §7. 大象自检
- ✅ 不写代码、不改配置、不跑业务脚本
- ✅ 证据完整
- ✅ 未派工（等待主公确认 Brief 是否派朱雀）
- ✅ 不假设根因

### §8. 下一步（建议主公决策）
A 派朱雀（推荐）/ B 仅补日志加重试（最小改动） / C 仅观察

**大象自检项**（不变量）：
- 不写代码、不改配置、不跑业务脚本
- 证据完整（log 路径 + 时间戳 + 原始输出 + 系统快照）
- 未派工前不要伪造已派工
- 不假设根因（留给朱雀评估）

---

## 2. 朱雀方案标准结构

**文件**：`incidents/YYYY-MM-DD-I<NNN>-<short-name>.zhuque-plan.md`

**末行必须含 `PLAN_READY`**（大象检测这个字符串确认收方案）。

### §0. 结论速览（TL;DR）
5 条以内，**含关键技术纠正**（朱雀常纠正 Brief 错误认知）。

### §1. 根因诊断（按可能性排序）
每个候选：
- 似然 %
- 支持证据
- 反驳证据 / 不确定点
- 验证方法

**关键技术纠正**（朱雀主动指出 Brief 错误，I-001 案例）：
- "捕获 SIGKILL" 不可行 → SIGKILL 不可捕获
- "已排除 OOM" 证据不严密 → 事后快照排除不了运行期瞬时压力

### §2. 治理方案 A / B / C（明确取舍）
| 方案 | 做法 | 解决什么 | 风险 |
每个方案含：子项（表格列出每个子项的具体做法 + 解决 + 风险）。

### §3. 推荐执行组合与理由
明确：本期落地 = X（哪几项） + Y；不做的列入后续。

### §4. 验证设计
- 4.1 复现（确认根因归属）
- 4.2 证伪（逐假设排除）
- 4.3 回归（X+Y 上线后）

### §5. 派青龙执行清单
每个模块含：
- 改哪个文件（路径）
- diff 方向（不写完整代码，只指方向 + 原因）
- 验证（如何判断修好了）
- 回滚（如何撤回）
- 优先级

**关键陷阱**（青龙必读）：
- 兼容性陷阱（如 psycopg2 vs psycopg v3，I-001 §5 B-perf）
- 前置清理（mktemp 字面残留必须先清）
- 推广策略（X 改前先单点验证再扩）

### §6. 剩余风险与不变量声明
- 剩余风险（无法 100% 消除）
- 不变量遵守（朱雀不执行 / 可验证 / 可回滚 / 低风险优先 / 不假设 100% 修复）

### §7. 大象收方案后的动作建议
1. 收方案（PLAN_READY）
2. 2 件套预检
3. 派青龙
4. fresh verification
5. crystallize
6. 通知主公

---

## 3. 青龙执行 Brief 模板

**关键**：大象派的青龙 brief 必须：
- **self-contained**（青龙无上下文）
- 明确"派工决策（主公已确认）"——含主公在 §"派工 Brief"中做的具体决策
- 列"派工边界"——可做/不可做的明确清单
- 列"关键陷阱"——含朱雀方案中识别的陷阱（如 psycopg 兼容性）
- 列"收口要求"——按 rules/gates.md 走 review_gate + commit

**Brief 结构**：
1. 任务定位（含派工依据）
2. 必读文件清单
3. 已发生（不重做，仅引用）
4. 模块清单（按朱雀方案 §5，每模块含：文件/改法/验证/回滚）
5. 关键陷阱（青龙必读）
6. Commit 策略（按方案 §4 汇总表）
7. 收口要求（review_gate + commit message 模板）
8. 派工边界（可做/不可做）
9. 不变量
10. 输出格式（青龙完工后向大象汇报的格式）

---

## 4. 大象验收 Checklist

```bash
# 1. 静态检查
bash -n <改的 wrapper>
python3 -c "import ast; ast.parse(open('<改的 .py>').read())"

# 2. grep 验证（按方案 §验证 项）
grep -L 'XXX' ~/.hermes/scripts/cron/no_agent/*.sh   # 应为空
grep 'XXX' ~/.hermes/.../file                        # 应有命中

# 3. 抽样回归
cronjob action=run job_id=<job_id>
ls -lt ~/.hermes/cron/output/<job_id>/*.md | head -2  # 看 silent/ok

# 4. commit 对账（关键：识别超规改动）
git log --oneline -<N>                                # 看 N 个 commit 是否都在 brief 范围内

# 5. review_gate 状态确认
git log --format=%B -<N> | grep -E "review_gate: PASS"  # 每个 commit 都有
```

**超规改动处理**（验收时**必做**）：

发现 brief 之外 commit → 明确标出 → 报主公决策：

| 选项 | 动作 | 适用 |
|---|---|---|
| A 接受 | 保留 commit，纳入 I-NNN 收口 | 改动合理（bug 修复 / 相关 skill 完善）|
| B 回滚 | git revert <sha>，bug 修复转立新 incident | 改动越界 / 高风险 |
| C 不处置 | 当前默认接受，下次 review 规范时纳入流程改进 | 灰色地带 |

不要默认吞下超规 commit（违反 brief 边界），也不要因噎废食（一律回滚）——按改动合理性判断。

---

## 5. Crystallize 收口（Rainevo 三步管道）

**为什么是硬步骤**：按主公 2026-06-15 决策"每次任务无论成败都结晶"——不结晶 = 知识库漏，未来同类事件重新踩坑。

### 步 1: 写知识 atoms

```bash
python3 -m skills.rainevo.cli crystallize \
  --task "I-NNN <短描述>：<主要改动 1> + <主要改动 2>" \
  --verdict pass \
  --conclusions "1.<关键认知 1>;2.<关键认知 2>;3.<关键认知 3>;4.<关键认知 4>;5.<关键认知 5>" \
  --domain infra    # supremeformless / process / infra 三选一
```

**`--conclusions` 模板**（5 条以内，每条 <100 字符，semicolon 分隔）：
1. 根因核心认知
2. 已根治 commit ref（如 commit 97c6f78d）
3. 防范/治理措施
4. 剩余风险
5. 可推广条件

### 步 2 + 3: auto_confirm + retry_pending（routing-brain Pitfall 54 三步管道）

```bash
python3 -m skills.rainevo.cli auto_confirm
python3 -m skills.rainevo.cli retry_pending
```

**验证**：`crystallize` 命令 exit=0；`auto_confirm` + `retry_pending` 无 pending 堆积。

### SKILL 状态过期检查（C1-C4 类型必做）

Crystallize 落地时同步检查 skill 状态是否需要更新：

```bash
# 1. 查找过时描述（落地后应改成"已根治/已修/已落地"）
grep -nE '未修|立项派|待修|haven.t been' <skill>.md

# 2. 悬空引用检查
grep -nE 'references/.+\.md' <skill>.md | xargs -I{} test -f {}
```

**典型修复**（I-001 C1-C4）：
- C1: 创建悬空 reference 文件
- C2: §"修复现状" 从"未修：~30 个" 改为"全仓根治 commit 97c6f78d"
- C3: §"根治"行 从"立项派朱雀出方案+青龙执行" 改为"已根治"
- C4: 加 wrapper 层缓解注记

### 立项文档收口（C5 类型）

在 `incidents/...md` 末尾追加 §9-§12：

- **§9 执行回执**：表格 | 阶段 | 角色 | commit | 文件数 | 内容 | 验证 |
- **§10 观察期**：起算 + 截止 + 跟踪机制 + 大象巡检节点
- **§11 关闭条件**：5 项全满足才改 status=closed
- **§12 本次未做但需跟踪的事项**：触发条件 + 升级路径表格

**关键**：frontmatter `status: open` **观察期内不改**。

---

## 6. 观察期管理模板

### 6.1 观察期参数

| 参数 | 值 |
|---|---|
| 起算 | 验收 PASS 时间 |
| 截止 | 第 N 个交易日 cron 执行后 |
| 跟踪对象 | job_id = <cron job uuid> |
| 跟踪机制 | 大象人工巡检（每日收盘后查 cron output）|

### 6.2 决策树（每日巡检判定）

```
每日 cron 执行结果
├─ status=ok
│  ├─ cron.log 有 [STAGE] 行 → ✅ 正常
│  ├─ cron.log 无 [STAGE] 行 → ⚠️ A2 日志未生效
│  └─ log 有 [RETRY] → ⚠️ A1 自愈（本周首次记录，≥2 次提前复盘）
├─ status=silent → 按 silent 误报排查
├─ status=failed, exit=-9
│  ├─ run_log 0 字节 → 家族 A（启动期，查 mktemp 残留）
│  ├─ run_log 非零 → 家族 B（运行期，查 [STAGE] 最后阶段）
│  └─ 本周 ≥3 次 → 升级（立 B-perf 或 C）
└─ status=failed, mktemp File exists → 清残留 + 查 wrapper 是否 revert
```

### 6.3 主公复盘节点

| 节点 | 触发 | 动作 |
|---|---|---|
| 节点 1：观察期结束 | 截止日 | 大象汇总 → 满足关闭条件 → status=closed |
| 节点 2：提前复盘 | 第 2 次 SIGKILL | 不等结束，立即报主公 |
| 节点 3：4 周稳定 | closed 后再 3 周 | 0 次 SIGKILL 确认根治 |
| 节点 4：推广评估 | closed 时 | 按 SKILL §"可推广条件"评估 |

### 6.4 关闭条件（5 项全满足）

1. 观察期内 ≥5 次执行
2. 0 次 exit=-9 或被 A1 自愈
3. 0 次 mktemp File exists 失败
4. 0 次 silent 误报
5. A2 阶段日志数据已采集

---

## 7. 实战案例参考

**I-001 形态选股 cron SIGKILL**（2026-06-17）：

| 阶段 | 文档 |
|---|---|
| 立项 | `incidents/2026-06-17-I001-pattern-selector-sigkill.md` |
| 朱雀方案 | `incidents/2026-06-17-I001-pattern-selector-sigkill.zhuque-plan.md` |
| 朱雀 crystallize | `incidents/2026-06-17-I001-pattern-selector-sigkill.zhuque-crystallize.md` |
| 案例 reference | `skills/devops/hermes-cron-ops/references/incidents-2026-06-17-I001-pattern-selector-sigkill.md` |

**关键经验**：
- 主公明示"立项" + "统一 + 同意" 链式触发完整流程
- 朱雀在 crystallize 阶段主动指出 SKILL 状态过期 3 处（C1-C3）—— 大象立项时未察觉
- 青龙超规 commit 4b49652e/a073abaf（合理但应先报）—— 大象验收时识别并报主公决策
- Crystallize 用 Rainevo 三步管道（crystallize → auto_confirm → retry_pending）落 5 atoms

---

## 8. 关键不变量汇总

| 角色 | 可做 | 不可做 |
|---|---|---|
| 大象 | 立项登记 / 验收 / 派工 / Crystallize 收口 | 写业务代码 / commit 业务改动 / 复核 |
| 朱雀 | 根因 / 方案 / 验证设计 / 派青龙清单 | 任何执行（config.yaml 已禁 execution/delegation/messaging/computer_use/cronjob/memory）|
| 青龙 | 按清单落地 / review_gate / commit | 超规改动（发现新问题先停报）/ 跳 review_gate |

**链式治理铁律**：
- 大象不修不 commit
- 朱雀不执行
- 青龙按清单落地（不超规）
- Crystallize 是硬步骤（不可跳）
- 观察期内不关 incident（5 项关闭条件全满足才 status=closed）
