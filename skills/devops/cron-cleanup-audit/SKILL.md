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

## 方法论：五维审查框架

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

## 实战案例：2026-07-06 全量审计

### 检查样本（68 个活跃 job）

| 维度 | 发现 | 结果 |
|---|---|---|
| 已暂停残留 | 5 个旧 Wiki 增量窗口（已暂停）、1 个已禁用任务 | 8 个建议删除 |
| 重复重叠 | maintain + dream-fallback 功能包含 | 建议合并 |
| 频率过高 | fusion 每30分钟、change-push 每2小时 | 建议降频 3 项 |
| 产出未用 | 全体 deliver=local 任务输出为 silent，管道需确认 | 6 项待主公确认 |

### 完整分析报告

参考：`~/.hermes/cron/cron_cleanup_analysis_report.md`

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
