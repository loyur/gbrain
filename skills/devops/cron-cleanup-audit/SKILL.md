---
name: cron-cleanup-audit
description: 系统性审查所有 Hermes cron jobs，识别可精简任务（删除/合并/降低频率/静默化）。与 hermes-cron-ops（日常运维）互补——本 skill 覆盖全量审计，不是单次补跑。
---

# Cron Cleanup Audit — 全量 cron 精简审查

## 触发条件

| 主公信号 | 动作 |
|---|---|
| "精简 cron"、"清理 cron"、"审查 cron 使用率" | 加载本 skill |
| "哪些 cron 可以去掉"、"cron 太多了" | 加载本 skill |
| "检查 cron 是否有冗余/重复/废弃" | 加载本 skill |
| 每季度/每半年主动做一次全量审查 | 按 schedule 触发 |

## 方法论：七维审查框架

### 维度 1：已暂停/已废弃残留

检查每个 job 的 `enabled`、`state`、`paused_at` 字段：

```bash
# 拉全量 cron 列表
cronjob(action='list')
```

**找以下特征**：
- `enabled: false` — 人为禁用，但可能未清理定义
- `state: paused` — 暂停中，可能已永久弃用
- `state: completed` — 一次性任务已完成，残留定义
- `last_status: error` 且已停止维护 — 废弃但未标记
- description 含"已禁用/已停用/已归档"等明确弃用语

**对每项判断**：
1. 是否仍有脚本文件？→ 检查 `~/.hermes/scripts/cron/no_agent/<script>.sh`
2. 脚本是否被其他任务引用？→ `grep -r <script_name> ~/.hermes/`
3. 输出文件是否被下游使用？→ `grep -r <output_path> ~/.hermes/skills/`
4. 该 job 是否有替代者？（如 5 个旧 Wiki 增量窗口被 3 个新窗口替代）

### 维度 2：重复/功能重叠

寻找同时段/功能区交叉的多个任务：

**同源爬虫检查**：
- crawl-01~05 分别从不同来源在同一或者不同时段运行
- 检查是否有重复数据源混入（如雪球既有 crawl 又有独立窗口 dd274ee2）
- 检查是否有不同管道抓取相同数据（情绪爬虫 vs crawl 雪球组件）

**同功能维护检查**：
- 健康检查重叠：full-check + quick-check 是否必须并存
- 维护重叠：maintain + dream-fallback 是否功能包含
- 评分闭环流水线中的相互包含

**诊断命令**：
```bash
# 列出所有 job 的 schedule + name + type（no_agent vs agent）
cat ~/.hermes/cron/jobs.json | python3 -c "
import json, sys
data = json.load(sys.stdin)
jobs = data.get('jobs', []) if isinstance(data, dict) else data
for j in jobs:
    name = j.get('name', j.get('id', ''))[:50]
    sched = j.get('schedule', {}).get('expr', j.get('schedule_display', ''))
    no_agent = j.get('no_agent', False)
    enabled = j.get('enabled', True)
    status = j.get('last_status', '')
    deliver = j.get('deliver', '')
    print(f'{enabled!s:6s} {status:8s} {deliver:8s} {no_agent!s:6s} {sched:18s} {name}')
"
```

### 维度 3：频率过高

评估每个周期性 job 的实际产出量 vs 调度频率。高频率不代表高利用率。

**诊断流程**：

```bash
# 1. 对每个高频率 job（每小时/每2小时/每30分钟），检查最近运行轮次的产出
# huben-forward 示例：看各轮 forwarded 值
ls -lt ~/.hermes/logs/cron/no_agent/huben-forward-regular_*.log | head -10 \
  | awk '{print $NF}' | while read f; do
    echo -n "$(basename $f) "
    grep -o '"forwarded": [0-9]*' "$f" 2>/dev/null
    grep -o 'total_posts_today: [0-9]*' "$f" 2>/dev/null
done

# 2. fusion-pending-drain：看过去 N 次中 skips 比例
grep -c 'pending_count=0' ~/.hermes/logs/cron/no_agent/fusion-pending-drain_*.log 2>/dev/null
grep -c 'pending_count=' ~/.hermes/logs/cron/no_agent/fusion-pending-drain_*.log 2>/dev/null
```

**频率降低指导原则**：

| 当前频率 | 建议缩减模式 | 典型场景 |
|---|---|---|
| 每 30 分钟 | → 每 1~2 小时 | 空轮询型任务（pending drain） |
| 每 1~2 小时 | → 每 3~4 小时 | 内容推送型（已可估每日总量） |
| 每 4 小时 | → 每 8 小时 | 维护型（无大量新数据的日常维护） |
| 每天 6 次+ | → 每天 3~4 次 | 信息推送（聚焦高峰时段） |

**关键认知**：频率降低 ≠ 功能缺失。超量轮询浪费系统资源（进程创建、Python 启动、DB 连接），且测试/健康检查都在空转。

### 维度 4：产出未被使用（静默空转）

检查 `deliver=local` + `no_agent=true` 的任务——它们在静默写文件，但文件可能无人消费。

**诊断流程**：

```bash
# 1. 找出所有 deliver=local 的 job
cat ~/.hermes/cron/jobs.json | python3 -c "
import json, sys
data = json.load(sys.stdin)
for j in (data.get('jobs', data) if isinstance(data, dict) else data):
    if isinstance(j, dict) and j.get('deliver') == 'local':
        print(f'{j.get(\"id\",\"?\"):45s} {j.get(\"name\",\"?\")}'
)

# 2. 对每个，检查其 output 文件是否为空（成功静默 = 正常）
ls -la ~/.hermes/cron/output/<job_id>/ 2>/dev/null

# 3. 追踪产出去向：该脚本的输出文件是否被其他脚本/管道消费
grep -r '<output_path_pattern>' ~/.hermes/skills/ ~/.hermes/scripts/ 2>/dev/null
```

**信号**：
- 只有 `silent (empty output)` 的 output 文件，且从未被下游 grep 到
- 脚本写入 macraw/ 的路径未出现在任何 compiler 的 source whitelist 中
- 产出的 compiled 报告从未被主公查阅（如 GitHub AI 热点）

### 维度 5：代码&脚本级审查

当 cron job 的功能不确定性高时，直接读脚本：

```bash
# 读 job 脚本（no_agent 模式）
cat ~/.hermes/scripts/cron/no_agent/<job_script>.sh

# 检查它调用了什么业务逻辑
grep 'python.*\.py' ~/.hermes/scripts/cron/no_agent/<job_script>.sh
```

**核心检查项**：
1. 脚本是否真的在采集/处理数据？还是只写了一个空日志？
2. 脚本的输出去向是静态文件还是 DB？（DB → 可能被下游消费；静态文件 → 需确认谁在读）
3. 脚本引用的路径是否失效？（`scripts/scripts/` 双重路径陷阱）
4. 脚本是否有排他锁、PID 文件等资源冲突逻辑？

### 维度 6：Token 浪费 / LLM 调用成本

评估 cron 任务中不必要的 LLM 推理调用。这是 cron 审计中**最有经济价值的维度**——减少一次不必要的 LLM 调用比节省一次文件 I/O 节省数十到数百倍成本。

**LLM 驱动的 cron 分类**：

| 类型 | 特征 | 典型例子 |
|------|------|----------|
| **A-内容生成型** | 每次调用产出新内容 | 虎贲发帖每次生成新帖子内容 |
| **B-健康检查型** | 用 LLM 判断状态是否正常 | cron-heal-watcher 每 6h 用白虎 27B 巡检 |
| **C-提炼/分析型** | 逐条调用 LLM 做结构化提取 | 每日读书笔记、自动进化 trace |
| **D-空跑型** | 被触发但无目标可处理 | 自动进化发现 NO_CHANGE |

**诊断流程**：

```bash
# 1. 统计每个 LLM 驱动的 cron 在过去的 N 次运行的「有效产出比」
# 虎贲示例：看各轮 forwarded 值，对比每轮是否都有 post
ls -lt ~/.hermes/logs/cron/no_agent/huben-forward-regular_*.log | head -14 \
  | awk '{print $NF}' | while read f; do
    forwarded=$(grep -o '"forwarded": [0-9]*' "$f" 2>/dev/null | grep -oE '[0-9]+')
    [ -z "$forwarded" ] && forwarded=0
    echo "$(basename $f): forwarded=$forwarded"
done

# 2. 对 agent-driven cron（非 no_agent），检查每次运行的 token/API 开销
grep 'total_tokens' ~/.hermes/logs/cron/<job_id>_*.log 2>/dev/null | tail -5

# 3. 看是否有 cron 在做其他 cron 已覆盖的工作（双重 LLM 消耗）
# 如 cron-heal-watcher（LLM 巡检） vs wiki_self_heal.py（确定性脚本）覆盖同一件事
```

**识别信号**：

| 信号 | 含义 | 优化方向 |
|------|------|----------|
| 连续 ≥2 次 `forwarded=0` + `total_posts_today` 恒定 | 内容已耗尽，多发轮空 | 降低调度频率或提前退出 |
| cron-heal-watcher 检查项与 wiki_self_heal.py 重叠 | LLM → 纯脚本可替代 | 降级为纯 Python/shell 脚本 |
| 自动进化输出 `NO_CHANGE` 频率 >50% | 无合适目标但仍跑全流程 | 加前置检查脚本过滤 |
| 每日读书笔记等无人消费的产出 | LLM 产出无读者 | 降频或取消 |
| 同属评分流水线的多个 cron 独立触发 | 重复遍历同一数据集 | 合并为单一编排脚本 |

**LLM 调用可降级为确定性脚本的场景**：

| 当前 | 替代 | 典型 job | 节省 |
|------|------|---------|------|
| 白虎 27B 每 6h 做健康检查 | Python 脚本 + exit code 三级语义 | cron-heal-watcher | 4 次/天 ≈ 4000-8000 tokens |
| 自动进化每轮全流程三段评测 | 前置 git diff/scan 脚本过滤 | 自动进化 dispatcher | 每次失败日 ≈ 5000 tokens |
| 虎贲发帖每轮 LLM 生成内容（部分轮次） | 纯 SQL 查询+静态模板 | huben-forward-regular | 每少一轮 ≈ 2000 tokens |
| 每日读书笔记每次 LLM 摘要 | 或改为每周 2-3 次 | 每日随机读书笔记 | 每周 ≈ 3000 tokens |

**核心原则**：LLM 调用不是免费资源。每次 cron hook 时问自己：「这个任务真的需要 LLM 来理解/推理/生成吗？还是纯脚本能完成？」能脚本化的就脚本化，能降频的就降频。

### 维度 7：跨 Cron 时序依赖 / 串行瓶颈

cron 之间没有显式依赖链（Hermes 无 DAG 调度），但业务逻辑存在隐式时序约定。当这些约定被打破时，产生「运行成功但结果错误」或「依赖未就绪」的隐性故障。

**诊断流程**：

```bash
# 1. 按时间排序所有 job 的 schedule，标注数据依赖关系
# 用 python 解析所有 schedule，按小时分桶，标注每组的功能链
cat ~/.hermes/cron/jobs.json | python3 -c "
import json, sys
from collections import defaultdict
data = json.load(sys.stdin)
jobs = data if isinstance(data, list) else data.get('jobs', data.get('cron', []))
# 按 schedule expr 分组
for j in sorted(jobs, key=lambda x: str(x.get('schedule', x.get('cron', '')))):
    name = j.get('name', j.get('id', '?'))
    sched = j.get('schedule', {})
    if isinstance(sched, dict):
        expr = sched.get('expr', j.get('schedule_display', '?'))
    else:
        expr = str(sched)
    print(f'{expr:<28} {name}')
"

# 2. 检查已知的隐式依赖链：
#    爬虫 → 提炼 → 编译 → 评分 → 回望
#    每个阶段的产出是下个阶段的输入，但 cron 只按时间约排不强制校验

# 3. 检查同时间段密集触发的多个 job 是否共享同一数据源
#    (如评分反馈闭环 17:05 + PnL 评分 20:30 + 评分再平衡 20:35 + 验证闭环 21:25)
```

**常见时序反模式**：

| 反模式 | 例子 | 风险 | 修复方向 |
|--------|------|------|----------|
| **依赖倒挂** | 回望 S7→S3 闭环(16:35) → verified_score(17:00) → 健康检查(18:00)，无协调 | verified_score 基于不完整状态计算 | 合并为顺序执行的单脚本 |
| **同数据源竞态** | 评分再平衡(20:35) vs 评分验证-闭环(21:25)，间隔 5 分钟 | 再平衡未完成时验证读到了中间状态 | 时间错开 55 分钟 |
| **爬虫→提炼窗口错位** | 知识星球附件(19:30) → 晚间爬虫(20:06) → 晚间提炼(20:45) | 附件内容错过当日爬虫窗口，延迟 12h | 附件提前到 18:00 |
| **空转等待** | 每日信息汇总 morning window 早于爬虫 | 永远收不到当日数据 | 调窗口顺序 |
| **高频无产出轮询** | 夜间 fusion-pending-drain 每 30min | pending=0 时仍全速轮询 | 夜间降频 |
| **周期重叠导致瞬时并发** | maintain(每 4h) + dream-fallback(每 4h) + quick-check(每 6h) 在某个时段同时触发 | 瞬时资源争抢 | 错开 base 偏移分钟 |

**修复优先级判断**：

| 严重度 | 判断标准 | 应对 |
|--------|----------|------|
| 🔴 高 | 依赖倒挂导致计算结果错误 | 合并脚本，加数据就绪校验 |
| 🟡 中 | 时序错位导致内容延迟（12-24h） | 调整 cron 时间，或改脚本使其幂等 |
| 🟢 低 | 空转但无实质影响 | 降低空闲时段频率 |

## 报告结构

审查完成后，按以下五类输出：

```
## 1. 建议直接删除（N 项）
| job_id | job_name | 原因 |
|---|---|

## 2. 建议合并/替代（N 组）
| jobs | 建议方案 | 原因 |
|---|---|

## 3. 建议降低频率（N 项）
| job_id | 当前频率 | 建议频率 | 原因 |
|---|---|

## 4. 建议保持不变（N 项）
按数据采集层、分析层、评分层、系统维护层分组列出，附简单理由

## 5. 需要主公确认的争议项（N 项）
| 问题 | 现状 | 待决策点 |
|---|---|
```

### 报告附带指标统计

```
| 指标 | 当前 | 精简后 | 降低 |
|---|---|---|---|
| 总 job 数 | ~N | ~N | ~% |
| 每日触发次数 | ~N | ~N | ~% |
```

## 实战案例：2026-07-06 全量审计 + 2026-07-08 深度分析

### 检查样本（68 个活跃 job）

| 维度 | 发现 | 结果 |
|---|---|---|
| 已暂停残留 | 5 个旧 Wiki 增量窗口（已暂停）、1 个已禁用任务 | 8 个建议删除 |
| 重复重叠 | maintain + dream-fallback 功能包含 | 建议合并 |
| 频率过高 | fusion 每30分钟、change-push 每2小时 | 建议降频 3 项 |
| 产出未用 | 全体 deliver=local 任务输出为 silent，管道需确认 | 6 项待主公确认 |

### 2026-07-08 扩展分析（新增维度 6+7）

在 75 个 cron jobs 基础上用七维框架审查，新增发现：

| 维度 | 发现 | 结果 |
|---|---|---|
| Token 浪费（维度 6） | cron-heal-watcher 白虎 27B 每天 4 次健康检查，可降级为 Python 脚本；虎贲发帖 9 次/天仅 5-6 次有实际内容；自动进化高频输出 NO_CHANGE | 每天可节省 30-50 次不必要 LLM 调用 |
| 跨 Cron 时序依赖（维度 7） | 评分体系 4 个 cron 隐式依赖链无协调，间隔仅 5min 存在竞态；知识星球附件(19:30)→晚间爬虫(20:06)错位 | 消除 3 个时序隐患点 |

### 完整分析报告

- 首次全量审计：`~/.hermes/cron/cron_cleanup_analysis_report.md`
- 七维扩展分析：`references/cron-cleanup-audit-2026-07-08.md`

## 核心坑与规则

### 不可直接修改 jobs.json 文件

Cron 调度系统使用 `jobs.json`（runtime 生效）和 `jobs.config.json`（git 跟踪）双文件。编辑操作必须通过 `cronjob(action='update/job_id/...')` API，不可直接写 JSON 文件。直接编辑会导致调度器不读取或 git 丢失改动。

参考 `hermes-cron-ops` skill 的《新建 cron 铁律》节。

### 删除前必须确认

删除 job 定义前，**务必确认**：
1. 该 job 的脚本文件不再被任何其他配置引用
2. 该 job 的 output/cron 记录不需要保留
3. 不存在通过 `schedule` 依赖该 job 的其他任务（Hermes 无显式依赖，但可能有时间顺序约定）

### 降低频率时避免削足适履

- 非工作日（周末）产出量低是正常的，不需要因此降低频率——频率应匹配峰值需求
- 降低后要预留足够的缓冲：如果高峰值 2h 能处理完，不应降到 4h（留1轮余量）
- 降频后观察 1 周再判断是否进一步调整

### 合并时先合并功能再清除定义

流程：先确认功能已合并到目标 job → 修改目标 job 的脚本（如需要） → 删除源 job 定义 → 确认目标 job 正常运行

### 已暂停状态不要直接删除

对于 `state: paused` 的 cron job，如果暂停原因不明：
- 查 `paused_reason` 字段（如果有）
- 查该 job 是否有替代者正在运行
- 确认是永久暂停还是暂时挂起
- 才能决定是删除还是保持 paused

## 与相关技能的边界

| 技能 | 覆盖范围 | 与 cron-cleanup-audit 的区别 |
|---|---|---|
| `hermes-cron-ops` | 日常诊断、补跑、故障排查 | 本 skill 覆盖全量审计优化，不处理单次故障 |
| `hermes-cron-health-watcher` | 每6小时自动巡检自愈 | 本 skill 是主观分析，非自动巡检 |
| `weekly-health-inspection` | 周级系统健康排查（含 cron 运行状态） | 本 skill 专注 cron 任务本身的可精简性，不含磁盘/资源/state 检查 |

## Reference Files

报告中引用到的详细分析：`references/cron-cleanup-audit-2026-07-06.md` — 68 个 cron job 的完整审查笔记和发现清单。

- `references/devops/hermes-cron-ops/SKILL.md` — 相关 cron 运维技能（故障模式、陷阱等），审计中遇到的具体故障可跳转参考
