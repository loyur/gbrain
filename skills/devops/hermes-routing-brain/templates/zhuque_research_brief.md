# 朱雀研究 Brief 模板

> 派工给朱雀 (zhuque) profile 做**根因研究 / 方案设计 / 跨模块技术取舍 / 宏观扫描复盘**时使用。Brief 写到 `/tmp/zhuque_<scope>_<topic>_brief.md`。
>
> 本模板**强针对 SIGKILL 根因复盘**（证据 4-6、要求 5 段、SIGKILL 家族分类）。对于**宽泛的定期扫描复盘**（如"近一周可优化项"、"系统健康度大盘"）——见 `references/zhuque-weekly-scan-brief.md`，其证据结构更轻量、要求更多元。（2026-06-27 实战：朱雀研报近一周 8 项异常 + 7 项优化，产出 8 个子任务方案。）
>
> 对于**多个已知问题的系统性治理方案**（P0-P1-P2 分级 + 分 Phase 路线图）——见 `references/governance-plan-brief-pattern.md`，含断定表、Brief 骨架、2026-07-08 wiki 编译管线实战案例。（2026-07-08 实战：6 大问题 P0-P1-P2 分 Phase 治理方案派朱雀。）
>
> **派工方式（2026-06-28 验证）**：朱雀 profile 使用 OAuth 认证，`terminal(background=true)` 会静默失败（进程消失无输出），foreground 也因长任务 >10min 超时。**优先用 `delegate_task`** 派工——child agent 继承 parent OAuth 上下文，兼容认证。实测朱雀研究：terminal 失败 vs `delegate_task` 2.5min 完成。详见 skill §OAuth dispatch。
>
> ```bash
> # 优先（推荐）
> delegate_task(goal="<brief>", context="<补充背景>")
>
> # 仅当 delegate_task 不可用时才用 terminal
> hermes --profile zhuque chat -q "$(cat /tmp/zhuque_<scope>_<topic>_brief.md)" --yolo
> ```

---

## Brief 骨架

```markdown
# 朱雀 Research Brief — <scope> <topic> 根因研究（YYYY-MM-DD HH:MM）

## 目标
<一句话目标：复盘/研究 X 的根因，输出最小修复方案 + 派给青龙的执行 brief>

## 背景
- <事件 timeline，时间点 + 现象 + 已知产物>
- <已走的 fallback / 缓解措施>
- <不查清根因的后果：每天重犯 / 浪费 N min / governance 风险>

## 关键证据（5 项必带）

1. **目标脚本/文件**：`<绝对路径>`（mtime + 字节数）
2. **jobs.json entry**（cron 任务）：`python3 -c "..."` 抽 id/schedule/last_status/last_error
3. **失败留痕文件**：start marker / log / crash trace（绝对路径 + 字节数）
4. **launchd log 时间窗命令模板**：
   ```bash
   log show --predicate '<predicate>' --start "YYYY-MM-DD HH:MM:00" --end "YYYY-MM-DD HH:MM:00" --style compact
   ```
   - `eventMessage CONTAINS "hermes-cron"`（dispatcher 启动链路）
   - `eventMessage CONTAINS "jetsam" OR (process == "runningboardd" AND eventMessage CONTAINS "Ignoring jetsam")`
   - `eventMessage CONTAINS "service inactive"`
   - `kern.memorystatus_vm_pressure_level` post-mortem（仅辅助）
   - `ps -o pid,rss,etime,command -ax | grep -i "<keyword>"`
5. **同 fingerprint 历史**：
   - `git log --oneline -- <script>` 找修复 commit
   - `git log --oneline --since="<N days ago>"` 找近期改动
   - 比对 3 天内是否 ≥2 次同 fingerprint（达"提前推广"阈值）

6. **SIGKILL 家族分类参考**（per `skills/devops/hermes-cron-ops/SKILL.md` pitfall 8b + 18）：
   - 家族 A：0 字节 run_log（启动期被杀）
   - 家族 B：非零字节 + `Killed: 9`（运行中段被杀）
   - jettison 风暴：launchd `Ignoring jetsam update` × N + `service inactive` × N

## 要求（5 段必填输出）

1. **根因**（带证据：哪行/哪个 syscall/哪个 race）+ **家族分类**（A / B / jettison / 其他）
2. **最小修复方案**（待改文件/函数/命令/配置；优先 1-2 个最小改动；可叠加 A1/A2/A3 三件套/pitfall 14 模板）
3. **风险边界**（不影响其他 cron / 不影响 prewarm / 不影响 review_gate / 不影响 27B fallback）
4. **验证设计**（fresh verification 命令 + 期望输出 + 怎么证明同类 fingerprint 不再发生）
5. **派给青龙的执行 brief 全文**（含 `scope / risk_tier / allowed_files / forbidden_files / verification / source_gate / no_commit_reason` 字段；brief 必须可直接 `hermes --profile qinglong chat -q "<brief>" --yolo` 用）

## 边界（朱雀硬约束）
- 禁止改 provider/key/权限/交易/删除/迁移/重启/系统 crontab
- 禁止动 wiki/memory/runtime record
- **不要执行任何 fix**（朱雀不执行落地） / 不要 commit / 不要外部副作用
- 派给青龙的 brief 必须可直接 `hermes --profile qinglong chat -q "<brief>" --yolo` 用

## 失败信号
- <N> min 没出根因 → 主动 SIGTERM 自己 + 写 INCONCLUSIVE wiki + 标 "manual retry needed" + 把已查到的 evidence 列清
- 同一执行角色同 fingerprint 连续失败 ≥3 次 → 升级朱雀复盘（红线 9）

## 输出（朱雀回包格式）
- stdout 终态：`ROOT_CAUSE_FOUND` / `BLOCKED` / `INCONCLUSIVE`
- 写一份 wiki research record 到 `~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/朱雀研究/YYYY-MM-DD-<scope>-<topic>.md`
- brief 草案 + 修复方案必含上述 5 段

## 模式（auto-evolution 合约对齐）
- mode: manual_single（默认）/ manual_multi_round（多目标）
- run_date: YYYY-MM-DD
- target: `<绝对路径>`
- risk_tier: low / medium-low / medium-high
- trace_dir: `/Users/loyuruan/.hermes/reports/agent_artifacts/YYYY-MM-DD/`
- trace 文件命名：`trace_<NN>.json`（NN 从已有 trace 数量 +1，避免覆盖；同一日期已有 trace 时 preflight 归档）
```

---

## 启动命令核对清单

派工前必跑（避免 auto-evolution skill Pitfall 6-19 反复踩）：

- [ ] brief 已 write_file 到 `/tmp/zhuque_<scope>_<topic>_brief.md`
- [ ] brief 内**不含 `***` placeholder**（markdown 渲染会把 `***` 当粗斜体开始截断命令）
- [ ] 派工命令用文件 + `cat`（**不用** heredoc 嵌 `$(...)`，避免 bash parse error）：
  ```bash
  hermes --profile zhuque chat -q "$(cat /tmp/zhuque_<scope>_<topic>_brief.md)" --yolo
  ```
- [ ] **派工方式**：朱雀 OAuth profile → `delegate_task` 优先（terminal 后台派工会静默失败）。详见模板头部 §派工方式
- [ ] `delegate_task` 不可用时 → 走 `hermes --profile zhuque chat -q \"$(cat /tmp/zhuque_<scope>_<topic>_brief.md)\" --yolo` + 配 `terminal(background=true) + notify_on_complete=true`
- [ ] trace_dir 已有 trace 时，brief 内**显式说明** trace 编号起点 + 强制不覆盖

---

## 填写示例

### Cron 任务 SIGKILL 复盘（典型 L4）

```markdown
## 目标
复盘 2026-06-20 05:00:05 `scripts/cron/no_agent/auto_evolution_dispatcher.sh` 启动后 SIGKILL 的根因，输出最小修复方案 + 派给青龙的执行 brief。

## 背景
- 今天 05:00:05 dispatcher 启动，写了空 start marker：`<path>` (0 字节)
- 之后 SIGKILL / qingshe 启动失败
- 大象兜底走 manual_single（per `skills/local-imports/auto-evolution/references/dispatcher-fallback-manual-delegate.md` §场景一）
- 后续 daily_cron 风险：每天 5:00 都可能 SIGKILL，**根因不查清 = 每天走 fallback 浪费 30-40 min**
```

### Wiki 编译失败（典型 L4）

```markdown
## 目标
复盘 wiki compile 任务 6/18 反复 SIGKILL 的根因，输出最小修复方案 + 派青龙 brief。

## 背景
- wiki-compile-router 6 cron 共享脚本，5 天内 3 次 SIGKILL
- 同 fingerprint 已超 pitfall 19 "批量修" 阈值
- 不批量修 = 修 1 个仍 4 个裸奔
```

---

## 必带元素自检

派工前确认 brief 包含：

- [ ] 目标（一句话）
- [ ] 背景 timeline + 缓解措施 + 不查清后果
- [ ] 关键证据 5 项（文件/jobs.json/留痕/launchd 命令/同 fingerprint 历史）
- [ ] SIGKILL 家族分类参考段（如涉及 SIGKILL）
- [ ] 要求 5 段必填（根因+家族 / 最小修复 / 风险边界 / 验证设计 / 派青龙 brief）
- [ ] 边界 4 条（provider/cron/wiki/外部副作用）
- [ ] 失败信号（N min 超时处理）
- [ ] 输出格式（终态 + wiki record 路径 + 回包精简）
- [ ] 模式字段（mode/target/risk_tier/trace_dir）
- [ ] **不含 `***` placeholder**（防 markdown 截断）
- [ ] brief 启动命令用文件 + `cat`（防 bash parse error）
- [ ] trace 编号不覆盖（防 daily_cron 撞 trace_01/02）