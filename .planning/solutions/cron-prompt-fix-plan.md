# 方案：修复旧式 exec/wrapper Cron 任务 Prompt

> 朱雀方案 | 2026-06-13 | 状态：待审批

## 方案摘要

jobs.json 中共 55 个 cron 任务，其中 6 个已修复为新式 prompt（trading-day-summary、daily-a-share-review、supremeformless-four-dimension-evening、每日信息汇总×3），另有 13 个已有完整 prompt 但仍残留 `lightContext`/`toolsAllow`（需清理），3 个使用旧 cron schema（`prompt` 字段代替 `payload.message`，缺少 `agentId`），以及 **30 个核心旧式 `exec:` 前缀任务**需要完整重写 prompt。本方案按 7 个任务类别分组，提供每类的 prompt 模板、agentId 归属和批量执行计划，分 5 批由青蛇/青龙执行，优先处理低风险高频任务。

---

## 一、任务盘点

### 已完成（6 个，无需修改）
| ID | 名称 | agentId |
|---|---|---|
| `ed38ffb5` | trading-day-summary | main |
| `d4886774` | daily-a-share-review | main |
| `3387f249` | supremeformless-four-dimension-evening | main |
| `68f17d30` | 每日信息汇总-08:45 | xuanwu |
| `d2a1df47` | 每日信息汇总-12:25 | xuanwu |
| `97ed15dc` | 每日信息汇总-20:30 | xuanwu |

### 需要清理残留字段（13 个，已有好 prompt）
> 仅需移除 `lightContext` 和 `toolsAllow`，prompt 内容不变。

| ID | 名称 | agentId |
|---|---|---|
| `crawl-01-midnight` | 爬虫-午夜 | qinglong |
| `crawl-03-noon` | 爬虫-午间 | qinglong |
| `huben-forward-regular` | 虎贲发帖-常规轮 | qinglong |
| `huben-forward-final` | 虎贲发帖-末轮补发 | qinglong |
| `4f870ad3` | Wiki 编译 01:20 | xuanwu |
| `821e3498` | Wiki 编译 05:20 | xuanwu |
| `715139d4` | Wiki 编译 09:20 | xuanwu |
| `bed995a5` | Wiki 编译 13:20 | xuanwu |
| `f0533c96` | Wiki 编译 17:20 | xuanwu |
| `9a016110` | Wiki 编译 21:20 | xuanwu |
| `f8cfe63e` | wiki-review-notify | xuanwu |
| `wiki-route-22-20-final` | Wiki 编译全等级 22:20 | xuanwu |
| `skill-regression-gate-daily` | Skill Regression Gate | qingshe |

### 旧式 `exec:` 前缀任务（30 个，核心修改目标）

| # | ID | 名称 | 当前 agentId | 分类 |
|---|---|---|---|---|
| 1 | `finalize-pending-close-1505` | T+0 回转确认 | qingshe | 评分/交易 |
| 2 | `7200fc66` | 回望-三策略自动监控 | qingshe | 回望/评分 |
| 3 | `9552b781` | 形态选股 | qingshe | 评分/选股 |
| 4 | `5f5f3fcd` | 评分再平衡 | qingshe | 评分 |
| 5 | `hindsight-s73-auto-close-loop-1630` | 回望-S7→S3 自动闭环 | qingshe | 回望 |
| 6 | `hindsight-verified-score-calc-1700` | 回望-verified_score 批量计算 | qingshe | 回望/评分 |
| 7 | `9cc9f901` | 星选资讯分析 | qingshe | 分析/选股 |
| 8 | `f3287833` | Tushare 核心日更新 | qingshe | 数据同步 |
| 9 | `3c467cd5` | Tushare 全量周更新 | qingshe | 数据同步 |
| 10 | `tushare-ths-member-weekly` | Tushare 同花顺会员 | qingshe | 数据同步 |
| 11 | `a10a7f2d` | QMT模拟盘-早盘买入 | qingshe | QMT模拟盘 |
| 12 | `f9cef12c` | QMT模拟盘-午间持仓报送 | qingshe | QMT模拟盘 |
| 13 | `6ff88ff7` | QMT模拟盘-收盘持仓报送 | qingshe | QMT模拟盘 |
| 14 | `459a5d6c` | 日志清理 | qingshe | 系统维护 |
| 15 | `session-archive-weekly-wed-sat-0630` | session-archive-weekly | qingshe | 系统维护 |
| 16 | `0417dad0` | understand-anything-update-weekly | qingshe | 系统进化 |
| 17 | `understand-anything-suggestions-weekly` | understand-anything-suggestions-weekly | qingshe | 系统进化 |
| 18 | `crawl-02-morning` | 爬虫-早间 | qinglong | 爬虫 |
| 19 | `crawl-04-post-market` | 爬虫-盘后 | qinglong | 爬虫 |
| 20 | `crawl-05-evening` | crawl-05-evening | qinglong | 爬虫 |
| 21 | `dd274ee2` | 爬虫-雪球独立窗口 | qinglong | 爬虫 |
| 22 | `aa0a51e3` | 爬虫-金斧头离峰补预处理 | qinglong | 爬虫 |
| 23 | `zsxq-jych-attachment-ingest-1630` | NotebookLM 文件/MP3 上传转换 | qinglong | 知识星球 |
| 24 | `zsxq-notebooklm-md-ingest-2200` | NotebookLM Markdown 编译入库 | qinglong | 知识星球 |
| 25 | `fusion-memory-l1-reindex` | Memory L1 索引每日重建 | xuanwu | Wiki/Memory |
| 26 | `885b8f67` | rainevo-forget-prune | xuanwu | Wiki/Memory |
| 27 | `4ea7577b` | cron-heal-watcher | xuanwu | Wiki/Memory |
| 28 | `0f155239` | rainevo-sunday | xuanwu | Wiki/Memory |
| 29 | `e42b313e` | rainevo-maintain | xuanwu | Wiki/Memory |
| 30 | `wiki-daily-info-essay-retention-cleanup-saturday` | 每日信息汇总+小作文清理 | xuanwu | Wiki/Memory |

### 旧 schema 特殊任务（3 个，需结构迁移）
| ID | 名称 | 问题 | agentId |
|---|---|---|---|
| `a8fc70e87d0d` | 评分效果验证-闭环 | 无 agentId，用 `prompt` 字段 | **待确认** |
| `0b1d13eceee1` | 回望闭环健康检查 | 无 agentId，用 `prompt` 字段 | **待确认** |
| `d24893ab9e12` | 评分质量周报-闭环 | 无 agentId，用 `prompt` 字段 | **待确认** |

---

## 二、分类策略

按任务类型 + agent 归属分 7 类：

| 类别 | 数量 | agentId | 风险等级 | 说明 |
|---|---|---|---|---|
| A. 评分/回望/选股 | 7 | qingshe | 中低 | repo-contained，脚本执行+结果报告 |
| B. 数据同步 (Tushare) | 3 | qingshe | 中低 | repo-contained，数据同步+摘要 |
| C. QMT 模拟盘 | 3 | qingshe | 中低 | repo-contained，模拟交易+持仓报告 |
| D. 系统维护 | 2+2 | qingshe | 低 | repo-contained，日志清理+session归档+UA更新 |
| E. 爬虫 | 5 | qinglong | **中高** | 爬虫运行态=Red 项，外部副作用 |
| F. 知识星球/NotebookLM | 2 | qinglong | **中高** | Browser CDP 外部副作用 |
| G. Wiki/Memory 维护 | 6 | xuanwu | 低 | repo-contained，Memory/Wiki 操作 |

---

## 三、Prompt 模板

### 模板 A：评分/回望/选股类（agentId: qingshe）

适用于：形态选股、评分再平衡、回望-S7→S3、回望-verified_score、星选资讯分析、T+0回转确认、回望-三策略自动监控

```
你是 {任务名称} 执行 Agent。这是定时 cron 任务。

## 任务
执行 {具体任务描述}，完成后汇报结果给主公。

## 执行步骤

1. 运行以下命令：
```bash
{原 shell 命令}
```

2. 检查命令输出，提取关键信息：
   - 执行状态（成功/失败）
   - {任务特定指标，如：处理的股票数量、评分范围、触发信号等}
   - 耗时和异常

3. 如果命令失败（exit code ≠ 0），汇报错误信息。

## 输出格式
```
📊 {任务名称} — YYYY-MM-DD HH:MM

✅ 状态: 成功/失败
📈 {关键指标摘要}
⚠️ 异常: {如有}
```

如果没有异常且执行正常，简洁汇报即可。
```

**每个任务的具体 prompt 差异：**

| 任务 | 关键指标 |
|---|---|
| T+0 回转确认 | 待确认的 pending_close 数量、确认结果 |
| 三策略自动监控 | 各策略运行状态、backtest 结果概要 |
| 形态选股 | 选中股票数量、top 股票代码及评分 |
| 评分再平衡 | 重新评分的股票数、评分变化统计 |
| S7→S3 自动闭环 | 分派的 task 数量、各 stage/status 分布 |
| verified_score 批量计算 | 计算的 score 数量、平均分、高分占比 |
| 星选资讯分析 | 分析的资讯数、关注建议摘要 |

### 模板 B：数据同步 Tushare（agentId: qingshe）

适用于：Tushare 核心日更新、全量周更新、同花顺会员

```
你是 Tushare 数据同步 Agent。这是定时 cron 任务。

## 任务
执行 {核心日更新/全量周更新/同花顺会员} 数据同步，完成后汇报同步结果给主公。

## 执行步骤

1. 运行以下命令（timeout 必须设为 {timeoutSeconds} 秒）：
```bash
{原 shell 命令}
```

2. 检查命令输出，提取关键信息：
   - 同步了哪些数据组
   - 每组成功/失败/跳过的记录数
   - 总耗时
   - 是否有锁文件冲突（run/locks/）

3. 如果命令失败（exit code ≠ 0）：
   - 报告失败的数据组
   - 检查 logs/ 目录下的日志文件获取详细错误

## 输出格式
```
🔄 Tushare {更新类型} — YYYY-MM-DD HH:MM

✅ 状态: 成功/部分成功/失败
📊 数据组:
  - {组名}: {成功数} 成功, {失败数} 失败
⏱️ 耗时: {分钟}
⚠️ 异常: {如有}
```
```

### 模板 C：QMT 模拟盘（agentId: qingshe）

适用于：早盘买入、午间持仓报送、收盘持仓报送

```
你是 QMT 模拟盘 {操作名称} Agent。这是定时 cron 任务。

## 任务
执行 QMT 模拟盘 {操作描述}，完成后汇报结果给主公。

## 执行步骤

1. 运行以下命令：
```bash
{原 shell 命令}
```

2. 检查命令输出，提取关键信息：
   - {早盘: 买入的股票代码、价格、数量}
   - {午间/收盘: 持仓列表、盈亏、总资产}
   - 执行状态和异常

3. 如果命令失败，汇报错误信息。

## 输出格式
```
💰 QMT 模拟盘 · {操作名称} — YYYY-MM-DD HH:MM

{早盘:}
  📈 买入: {代码} {价格} × {数量}
{午间/收盘:}
  📊 持仓数: {n} 只
  💵 总资产: {金额}
  📈 当日盈亏: {百分比}
✅ 状态: 成功/失败
```
```

### 模板 D：系统维护（agentId: qingshe）

适用于：日志清理、session-archive、understand-anything-update、understand-anything-suggestions

```
你是系统维护 Agent。这是定时 cron 任务。

## 任务
{具体任务描述}，完成后汇报执行结果。

## 执行步骤

1. 运行以下命令：
```bash
{原 shell 命令}
```

2. 检查命令输出，确认：
   - 执行成功/失败
   - {任务特定指标：清理的日志大小/归档的 session 数/更新的仓库列表}
   - 是否有异常

3. 如果成功且无异常，简洁汇报即可。

## 输出格式
```
🔧 {任务名称} — YYYY-MM-DD HH:MM
✅ 状态: 成功
📋 结果: {简要结果}
```

如果无异常且执行正常，可以用更简洁的格式汇报。
```

### 模板 E：爬虫类（agentId: qinglong）

适用于：crawl-02-morning、crawl-04-post-market、crawl-05-evening、雪球独立窗口、金斧头补预处理

```
这是确定性 cron 执行任务。只调用 exec 工具运行 shell 命令，timeout 必须设为 {1200/1800} 秒，不要把工具调用 JSON 当文本输出：

```bash
{原完整 shell 命令，保留所有环境变量}
```

验收：exec 输出应包含 HERMES_CRON_STARTED；然后检查 {pid路径/.pid} 存在，并 tail -20 {日志路径}。最终只汇报 pid、log 路径和启动状态。将通知发到飞书。
```

> 注：crawl-01 和 crawl-03 已有此格式的好 prompt，可复用。

### 模板 F：知识星球/NotebookLM（agentId: qinglong）

适用于：NotebookLM 文件上传转换、Markdown 编译入库

```
这是确定性 cron 执行任务。只调用 exec 工具运行 shell 命令，timeout 必须设为 {7200} 秒，不要把工具调用 JSON 当文本输出：

```bash
{原完整 shell 命令，保留所有环境变量}
```

验收：检查日志输出中的处理数量统计（上传成功/失败/跳过），tail -30 日志文件确认最终状态。汇报处理文件数和入库状态。将通知发到飞书。
```

### 模板 G：Wiki/Memory 维护（agentId: xuanwu）

适用于：Memory L1 重建、rainevo-forget-prune、cron-heal-watcher、rainevo-sunday、rainevo-maintain、Wiki 清理

```
这是确定性 cron 执行任务。只调用 exec 工具运行 shell 命令，timeout 必须设为 {对应 timeout} 秒，不要把工具调用 JSON 当文本输出：

```bash
{原完整 shell 命令}
```

验收：检查命令 exit code 和输出。汇报执行结果（{任务特定指标：索引条目数/清理的记录数/编译的 Wiki 数}）。将通知发到飞书。
```

---

## 四、agentId 归属

| 类别 | 当前 agentId | 建议 agentId | 理由 |
|---|---|---|---|
| 评分/回望/选股 | qingshe | **qingshe** | repo-contained 中低难度，保持不变 |
| Tushare 数据同步 | qingshe | **qingshe** | repo-contained 中低难度 |
| QMT 模拟盘 | qingshe | **qingshe** | repo-contained 模拟交易 |
| 系统维护 (qingshe) | qingshe | **qingshe** | repo-contained 中低难度 |
| 系统进化 (UA) | qingshe | **qingshe** | repo-contained 中低难度 |
| 爬虫 | qinglong | **qinglong** | 爬虫运行态 = Red 项，需青龙 |
| 知识星球/NotebookLM | qinglong | **qinglong** | Browser CDP 外部副作用 = Red 项 |
| Wiki/Memory | xuanwu | **xuanwu** | Wiki/Memory 是玄武专职 |
| 评分效果验证-闭环 | 无 | **待确认** | 需要 DB 查询 + 统计分析，建议 qingshe |
| 回望闭环健康检查 | 无 | **待确认** | DB 查询 + 状态报告，建议 qingshe |
| 评分质量周报-闭环 | 无 | **待确认** | DB 查询 + 趋势分析，建议 qingshe |

### 每个 payload 的结构变更

**旧式 → 新式变更清单：**
```json
// 旧式（需改）
{
  "kind": "agentTurn",
  "message": "exec:/bin/zsh -lc '...'",
  "thinking": "off",
  "timeoutSeconds": 300,
  "lightContext": true,          // ← 删除
  "toolsAllow": ["exec"]         // ← 删除
}

// 新式（目标）
{
  "kind": "agentTurn",
  "message": "完整 prompt 文本...",  // ← 替换
  "thinking": "off",
  "timeoutSeconds": 300           // ← 保留原值
}
```

---

## 五、分批执行计划

### 批次 0：残留清理（13 个，纯机械操作）
- **内容**：移除 `lightContext`、`toolsAllow` 字段，prompt 内容不变
- **风险**：极低（只是删字段，prompt 已验证可用）
- **执行角色**：青蛇
- **载体**：delegate_task batch 或直接 `hermes cron` JSON 编辑
- **预计耗时**：5 分钟

### 批次 1：评分/回望/选股 + 数据同步（10 个）
- **任务列表**：形态选股、评分再平衡、S7→S3闭环、verified_score计算、星选资讯分析、T+0回转确认、三策略自动监控、Tushare×3
- **风险**：中低（repo-contained，脚本是现成的）
- **执行角色**：青蛇
- **载体**：delegate_task batch，每次 3-4 个并行
- **验证**：
  - 修改后检查 JSON 语法合法
  - 次日 cron 自动触发后检查 `last_status` 和 delivery 输出
  - 对 Tushare 任务可手动 `hermes cron run <id>` 补跑验证
- **预计耗时**：15-20 分钟

### 批次 2：QMT 模拟盘 + 系统维护（6 个）
- **任务列表**：QMT×3 + 日志清理 + session-archive + UA×2
- **风险**：低
- **执行角色**：青蛇
- **载体**：delegate_task batch
- **验证**：次日自动触发 + 检查 last_status
- **预计耗时**：10 分钟

### 批次 3：爬虫 + 知识星球（7 个）
- **任务列表**：crawl-02/04/05 + 雪球独立窗口 + 金斧头补预处理 + NotebookLM×2
- **风险**：**中高**（爬虫 = Red 项，Browser CDP 外部副作用）
- **执行角色**：**青龙**（爬虫/NotebookLM 任务需青龙确认）
- **载体**：`hermes --profile qinglong` 进程，逐个修改
- **验证**：
  - 修改后不立即补跑（避免重复爬取/发送）
  - 等下次自然 cron 触发时检查 delivery 输出
  - 可先检查 JSON 语法正确性
- **预计耗时**：20 分钟

### 批次 4：Wiki/Memory 维护（6 个）
- **任务列表**：Memory L1 重建、rainevo-forget-prune、cron-heal-watcher、rainevo-sunday、rainevo-maintain、Wiki 清理
- **风险**：低（repo-contained，玄武专职）
- **执行角色**：青蛇（修改 JSON）或玄武
- **载体**：delegate_task
- **验证**：次日自动触发
- **预计耗时**：10 分钟

### 批次 5：旧 schema 特殊任务（3 个）
- **任务列表**：评分效果验证-闭环、回望闭环健康检查、评分质量周报-闭环
- **风险**：**中**（需要确认 agentId、迁移 schema 结构）
- **执行角色**：青蛇
- **前置条件**：
  1. 主公确认 3 个任务的正确 agentId（建议 qingshe）
  2. 确认旧 `prompt` 字段内容是否需要更新
- **schema 迁移操作**：
  ```json
  // 旧 schema
  { "prompt": "...", "schedule": {...}, "enabled_toolsets": ["terminal"] }
  // ↓ 迁移为
  { "agentId": "qingshe", "payload": { "kind": "agentTurn", "message": "...", "thinking": "off", "timeoutSeconds": 1200 } }
  ```
- **预计耗时**：10 分钟

### 总体时间线

| 批次 | 数量 | 执行角色 | 可并行 | 等待验证 |
|---|---|---|---|---|
| 0. 残留清理 | 13 | 青蛇 | ✅ 可与批次1并行 | 即时（JSON 检查） |
| 1. 评分/数据 | 10 | 青蛇 | ✅ 可与批次0并行 | 次日触发 |
| 2. QMT/维护 | 6 | 青蛇 | ✅ 批次1完成后 | 次日触发 |
| 3. 爬虫/NotebookLM | 7 | **青龙** | ❌ 逐个 | 下次自然触发 |
| 4. Wiki/Memory | 6 | 青蛇 | ✅ 批次3可并行 | 次日触发 |
| 5. 旧 schema | 3 | 青蛇 | 需确认后 | 次日触发 |

**推荐执行顺序**：批次 0+1 并行 → 批次 2 → 批次 3+4 并行 → 批次 5

---

## 六、风险和注意事项

### 🔴 高风险项

1. **爬虫任务（批次 3）= Red 项**
   - 爬虫运行态验证是 routing.md 明确的 Red 项
   - 改 prompt 后首次触发可能行为不同，需观察
   - **建议**：批次 3 的爬虫任务改完后不补跑，等自然触发
   - 已有 crawl-01 和 crawl-03 的好 prompt 作为参考模板

2. **NotebookLM 任务（批次 3）**
   - 涉及 Browser CDP 自动化（127.0.0.1:9223），外部副作用
   - `run_zsxq_notebooklm_ingest.py` 有 `--limit` 和 `--mode` 参数，prompt 中必须保留
   - **建议**：不补跑，等自然触发

3. **评分效果验证-闭环 agentId 待确认**
   - 当前无 `agentId`，使用旧 schema
   - prompt 内容涉及 DB 查询和统计分析
   - **建议**：先确认主公期望的 agentId（默认 qingshe），再执行批次 5

### 🟡 中风险项

4. **Tushare 核心日更新 timeout=7800s**
   - 这是所有任务中 timeout 最长的（2+ 小时）
   - 改 prompt 后需确保 agent 不会提前中断等待
   - prompt 中应明确告知"此任务可能运行 1-2 小时，耐心等待"

5. **评分再平衡 timeout=2400s**
   - 较长执行时间，需确保 prompt 中有等待说明

6. **cron-heal-watcher 上次运行 error**
   - `last_error: "RuntimeError: [Errno 32] Broken pipe"`
   - 改 prompt 前应先修复 Broken pipe 问题（可能是 `| tee` 管道问题）
   - **建议**：使用 `> file 2>&1` 替代 `| tee -a`

7. **部分任务无 `thinking` 字段**
   - QMT 模拟盘 3 个任务没有 `"thinking": "off"`
   - 新 prompt 应统一添加 `"thinking": "off"` 以保持一致

### 🟢 低风险项

8. **JSON 编辑格式**
   - 修改 message 时需确保 JSON 字符串正确转义
   - 建议用 Python 脚本做 JSON 编辑而非手动 sed

9. **已修复任务的 delivery channel**
   - 部分旧任务 delivery 用 `feishu`，部分有 `bestEffort: true`
   - 保持原有 delivery 配置不变

---

## 七、推荐执行角色和载体

| 操作 | 执行角色 | 载体 |
|---|---|---|
| JSON 批量编辑（批次 0/1/2/4/5） | 青蛇 `qingshe` | delegate_task batch，或 Python 脚本直接编辑 jobs.json |
| 爬虫/NotebookLM（批次 3） | 青龙 `qinglong` | `hermes --profile qinglong` 进程 |
| 方案审批 | 主公 | 飞书确认 |
| 验证 | 青蛇/对应 agent | 次日检查 last_status + delivery |

### 推荐的具体执行方式

**方式 A（推荐）：Python 脚本批量编辑**

写一个 Python 脚本 `scripts/fix_cron_prompts.py`：
1. 读取 jobs.json
2. 按 job id 匹配预定义的 prompt 模板
3. 替换 payload.message、移除 lightContext/toolsAllow
4. 写回 jobs.json
5. 输出修改摘要

优点：精确、可审计、可回滚（git diff）

**方式 B：逐个 delegate_task**

青蛇通过 delegate_task 逐个修改每个 job。

优点：每步可验证
缺点：43 个任务太多，效率低

**建议**：批次 0 用方式 A（批量），批次 1-4 用方式 A（模板化），批次 5 用方式 B（逐个确认）。

---

## 八、验证清单

修改完成后，对每个批次执行以下验证：

- [ ] JSON 语法检查：`python3 -c "import json; json.load(open('jobs.json'))"`
- [ ] 每个 job 的 payload.message 不以 `exec:` 开头
- [ ] 每个 job 无 `lightContext` 字段
- [ ] 每个 job 无 `toolsAllow` 字段（批次 3 的爬虫可保留如有需要）
- [ ] agentId 与方案一致
- [ ] timeoutSeconds 保持原值
- [ ] 次日 cron 触发后检查 `last_status = "ok"`
- [ ] 次日 delivery 输出包含有意义的摘要（非 "没有具体任务"）

---

## 附录：旧 Schema 迁移详情（3 个特殊任务）

### a8fc70e87d0d 评分效果验证-闭环
- **当前状态**：使用 `prompt` 字段，无 `agentId`，有 `enabled_toolsets: ["terminal"]`
- **prompt 内容**：完整的评分效果验证分析（DB 查询 + 相关性计算）
- **建议操作**：
  1. 添加 `agentId: "qingshe"`（需确认）
  2. 将 `prompt` 内容迁移到 `payload.message`
  3. 添加 `payload.kind: "agentTurn"`、`payload.thinking: "off"`
  4. 移除 `enabled_toolsets`（agentTurn 模式不需要）
  5. 保留 `enabled_toolsets` 如确实需要 terminal 访问

### 0b1d13eceee1 回望闭环健康检查
- **当前状态**：同上旧 schema
- **prompt 内容**：回望体系健康检查（DB 表状态、claim 分布、评分状态）
- **建议操作**：同上

### d24893ab9e12 评分质量周报-闭环
- **当前状态**：同上旧 schema
- **prompt 内容**：评分质量周报（本周评分记录、高分产出趋势、评分分布变化）
- **注意**：`last_status: null`，从未运行过
- **建议操作**：同上

---

*方案结束。待主公审批后，由大象派青蛇/青龙执行。*
