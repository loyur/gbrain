# 大象被 cron 唤醒且无具体任务 — 正常间隙诊断

> 2026-06-11 21:02 会话实录 + 2026-06-12 00:08 午夜窗扩展

## 场景

大象（main/default）被 Hermes cron tick 唤醒，但 prompt 仅包含通用 cron header（`[IMPORTANT: You are running as a scheduled cron job...]`），无具体 payload 指令。所有该时段 cron job 均已按各自 `agentId` 正确执行。

## 与路由异常的区别

| 维度 | 路由异常 | 正常间隙 |
|------|---------|---------|
| 触发条件 | 任务 `agentId` 非 main 但路由到大象 | 无任务在大象时间槽，或所有任务已正确路由到各自 agent |
| jobs.json 印证 | 找到 job id，agentId != main | 找到 job id，agentId 正确，有 `last_run_at` 且状态 ok |
| 历史输出 | 输出目录有之前错误路由的记录 | 输出目录正常，各 job 输出文件完整 |
| 处理 | 报告诊断 / 派工 / 标记 | [SILENT] |

## 诊断流程

### Step 1 — 获取当前时间

```bash
TZ='Asia/Shanghai' date '+%Y-%m-%d %H:%M:%S %A'
```

### Step 2 — 列出所有 cron 及最近运行状态

**两种方式，按运行环境选择：**

| 环境 | 方式 | 工具 |
|------|------|------|
| 交互式会话（有大象完整工具集） | `hermes cron list` | hermes CLI |
| **Cron 任务运行中**（仅 exec 工具或受限工具集） | 直接读 `~/.hermes/cron/jobs.json` | `cat \| python3` |

**方式 A：交互式会话（推荐）**

```bash
hermes cron list
```

关注：每个 job 的 `Next run`、`Last run`、`Last status`。

**方式 B：Cron 任务内自诊断（无权调 hermes CLI 时）**

```bash
cat ~/.hermes/cron/jobs.json | python3 -c "
import json,sys
data=json.load(sys.stdin)
for j in data['jobs']:
    aid = j.get('agentId','?')
    ls = j.get('last_status','?')
    en = j.get('enabled',False)
    lr = j.get('last_run_at','never')
    nr = j.get('next_run_at','?')
    name = j['name']
    print(f'{aid:12s} | enabled={str(en):5s} | last_status={ls:10s} | last_run={lr:25s} | next={nr:25s} | {name}')
"
```

还可并行检查系统 crontab 是否真有活跃条目（Hermes cron 是全权调度器时系统 crontab 应为空或仅注释）：

```bash
crontab -l 2>/dev/null | grep -v '^#' | grep -v '^$'
# 若输出为空 → 全部调度由 Hermes cron 完成
```

### Step 3 — 比对时间窗口

对当前时间 ±5 分钟内的 job：
- 检查 `last_status` 是否为 `ok`
- 检查 `last_run_at` 是否在本轮窗口
- **⚠️ 陷阱：`last_status: "ok"` 在 agentId 不匹配时不保证执行**。如果某个 job 的 `agentId` 不是 `main`/`default`，即使 `last_status` 为 `"ok"`，实际 payload 可能根本没执行（大象无法调用 exec，脚本未运行）。此时**必须额外验证产出物**：
  ```bash
  # 对 wiki 编译任务：检查计划文件和日志
  ls -la ~/.hermes/state/compile_plans/wiki-route-*-$(TZ=Asia/Shanghai date +%Y%m%d)-*.json 2>/dev/null
  ls -la ~/.hermes/logs/wiki_compile_router_cron.log 2>/dev/null
  
  # 对 shell 脚本任务：检查日志文件和 pid
  ls -lt ~/.hermes/logs/system_crontab/<job-name>.log 2>/dev/null
  
  # 通用方法：检查 cron 输出目录
  ls -lt ~/.hermes/cron/output/<job-id>/ 2>/dev/null
  ```
- 若以上产出物缺失 → **路由异常，即使 `last_status: "ok"`**

若全部正常，进入 Step 4。

### Step 4 — 检查输出目录 (可选)

```bash
ls -lt ~/.hermes/cron/output/ | head -10
```

若输出目录时间戳与 cron list 的 `last_run_at` 匹配且状态正常，则无异常。

### Step 5 — 决策

| 结论 | 动作 |
|------|------|
| 所有 job 已按计划执行，无异常 | [SILENT] |
| 某 job 状态非 ok / 未按时运行 | 产生诊断报告 |
| 某 job 路由异常 (agentId != main 但到达大象) | 按路由异常诊断流程处理 |

## 常见误判

| 看起来像问题 | 实际是正常 | 如何区分 |
|-------------|-----------|---------|
| 30+ job 显示 `last_status: "?"` | 这些 job 的 JSON 对象中 **state 为 `{}`（空对象）**，`last_status` 键根本不存在。这只是 state 尚未被 cron gateway 更新（通常是新创建或尚未触发首次运行），不是失败。 | 检查 job 是否有 `last_run_at` 字段。有 last_run_at 且 state 为 scheduled → 正常；既无 last_run_at 也无 state → 新创建未运行。 |
| 系统 crontab 几乎为空 | 这是预期架构——全部调度已迁移到 Hermes cron jobs.json。system crontab 仅用作可选的高频补充调度（理论上），实际当前无任何活跃条目。 | 在 crontab -l 输出中，所有 `#` 行是注释模板，无 `#` 前缀的行才是活跃条目。若输出只有 MAILTO/PATH/SHELL/TZ 和无的内容行 → 正常。 |

## 常见时间窗口

| 窗口 | 附近作业 | 典型触发 | 注意 |
|------|---------|---------|------|
| 00:00–01:00 (午夜) | Memory L1 reindex (23:55), crawl-01-midnight (00:00), Wiki compiles (01:20) | Hermes cron tick | 午夜窗: 系统 crontab 通常无活跃条目，全部调度靠 Hermes cron jobs.json。qingshe 日志清理 (03:15) 等凌晨作业尚未运行。 |
| 20:00–22:00 (晚间) | four-dimension-evening (21:00), Wiki full route (22:20) | Hermes cron tick | 晚间收盘后密集批处理时间窗 |
| 07:00–09:00 (早间) | huben-post (07:00), crawl-02-morning (08:00), daily-summary (08:45) | Hermes cron tick | 盘前数据管道启动 |

午夜窗口特别说明：系统 crontab (`crontab -l`) 输出中全部有效行应为空——所有 `#` 注释行是模板占位符，表明调度已全部迁移到 Hermes cron。如发现系统 crontab 有活跃条目（非注释、非空行），应确认是否为遗留调度。

## 本会话验证

2026-06-11 21:02，比对结果：

| Job | 计划 | 实际运行 | 状态 |
|-----|------|---------|------|
| supremeformless-four-dimension-evening | 21:00 | 21:02:06 | ✅ ok |
| 每日信息汇总-20:30 | 20:30 | 20:32:34 | ✅ ok |
| 评分再平衡 | 20:30 | 20:47:47 | ✅ ok |

下一批 job 均在 21:20 之后，当前窗口无待执行任务 → [SILENT]。