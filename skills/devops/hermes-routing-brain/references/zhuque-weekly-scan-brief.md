# 朱雀宏观扫描复盘 Brief 参考

> 2026-06-27 实战沉淀。与 `templates/zhuque_research_brief.md`（强 SIGKILL 根因复盘）互补。
>
> **适用场景**：宽泛的定期扫描复盘——"近一周有哪些可优化和需要修复的地方"、"系统健康度大盘"、"模块审计"、"一周工作总结"。不是某个 cron 故障的根因排查。

## 与本模板的差异

| 维度 | SIGKILL 根因模板 | 宏观扫描模板（本文件） |
|------|-----------------|----------------------|
| 证据要求 | 5 项必带（文件/jobs/留痕/launchd/历史） | 6 个数据源任取，不强制全部 |
| 输出格式 | 5 段必填（根因→修复→边界→验证→派工 brief） | 状态总览 + 需修复项 + 可优化项 + 执行建议 |
| 子任务结构 | 单个根因 → 一条修复方案 | N 个问题/优化点 → N 个子任务（角色+难度+验收） |
| 验收 | 单次验证 + 是否适配 auto-evolution | 每项独立验收 + 是否适配 auto-evolution |
| 派工输出 | 一条派青龙的完整 brief | 8 个可直接拆派子任务列表（含角色/难度/scope/验收） |

## 研究数据源（6 项）

写给朱雀 research brief 时，列数据源的方式：

```markdown
## 研究方法

### 数据源
1. git log（近 N 天）：`git -C ~/.hermes log --oneline --since="<YYYY-MM-DD>" --until="<YYYY-MM-DD>"`
2. cron job 状态：检查 `~/.hermes/cron/jobs.json` 中 `last_status=error` 的 job
3. working tree 状态：`git -C ~/.hermes status --short`
4. cron output 目录：检查 `~/.hermes/cron/output/<job_id>/` 中近期失败的 job output
5. Rainevo session（如可用）：`gbrain list --type hermes-session`
6. health watcher 状态：最新 watcher output
```

## 产出方案格式

要求朱雀输出到 `/tmp/zhuque_<scope>_<date>.md`，格式：

```markdown
# <scope> 近<N天> 优化与修复方案

## 状态总览
- 总 commits: N
- cron 失败: N job
- 异常/阻塞: N 项
- 待优化: N 项
- 核心结论: <3 行摘要>

## 一、需修复项（按优先级）
### P0 紧急
- 问题描述 | 根因判断 | 修复方案 | 适配 auto-evolution?

### P1 重要
...

### P2 一般
...

## 二、可优化项（按 ROI）
### 高 ROI / 中 ROI
- 优化点描述 | 当前成本/瓶颈 | 优化方案 | 预期收益

## 三、执行建议
- 执行顺序
- 依赖关系
- 推荐执行角色分配
- auto-evolution 集成方式

## 可直接拆派的子任务清单
| # | ID | 角色 | 难度 | 范围 | 验收 |
|---|----|------|------|------|------|
```

## 完整实战案例

2026-06-27 实战产物（朱雀研究近一周可优化项 + auto-evolution dispatcher P0 修复）：

1. **Brief**：`/tmp/zhuque_weekly_research_20260627.md`（研究指令 + 数据源 + 产出格式）
2. **方案**：`/tmp/zhuque_weekly_plan_20260627.md`（8 异常 + 7 优化 + 8 个子任务）
3. **执行**：逐项串行——P0(青龙)→P1(青龙/玄武/白虎)→P2(各角色)，完成后调用 auto-evolution

### Brief 关键要素（从 2026-06-27 实战提炼）

研究 Brief 必须包含：

1. **主公约束**——从 memory / user profile 收集已知偏好（如"先结论后依据"、"金额差异1%容忍"）
2. **研究方法**——明确列出数据源（git / cron / working tree / gbrain 等）
3. **产出要求**——指定方案文件路径 + 格式模板（如上）
4. **边界**——允许/禁止的操作（朱雀只读+写方案，不修改业务文件）
5. **验收**——方案完整标准
