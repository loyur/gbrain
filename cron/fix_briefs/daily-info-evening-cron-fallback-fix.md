# Fix Brief: 每日信息汇总-20:30 cron 失败（zai 无 fallback + wiki 路径错）

你是 **青龙 qinglong** profile 的执行角色。请修复 `每日信息汇总-20:30（玄武增量-晚间）` 的两个真实 bug，并**单独 commit**。

## 问题

- Job ID: `97ed15dc-c3c7-4617-84ed-433c7228e8aa`
- 包装脚本: `/Users/loyuruan/.hermes/scripts/cron/no_agent/97ed15dc-c3c7-4617-84ed-433c7228e8aa.sh`
- 入口命令: `cd /Users/loyuruan/.hermes && /Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python scripts/daily_info_daily_cron.py --window evening`
- 工作目录: `/Users/loyuruan/.hermes`
- 报错原文: 12 次 `zai transient error (attempt X/4): TimeoutError: The read operation timed out` + `zai/glm-4.7 failed` ×3 组，最终步骤 deepseek_audit / important_report 都 rc=1。
- 失败日志: `/Users/loyuruan/.hermes/logs/cron/no_agent/97ed15dc-c3c7-4617-84ed-433c7228e8aa_20260623_203046.log`
- Feishu 已收到红卡：步骤状态里 audit 和 important_report 都 ❌。compile 阶段 ✅，日报本体（28KB）已成功生成。

## 根因（已确认）

**Bug 1 — `_run_structure_audit` 没有 fallback**

- 位置：`/Users/loyuruan/.hermes/skills/rainevo/wiki_manager/daily_info_compile.py:1245-1325`
- 文档串写"glm-4.7 primary, deepseek fallback"，但代码只调 `model="zai/glm-4.7"`。
- 真相：`call_llm(model="zai/glm-4.7", route="finality", ...)` 在 `llm_config.py:652` 是 `chain = [model] if model else get_llm_route_chain(route)`，所以 model 显式给时**chain 只有 zai 一项**，根本没 fallback。
- 当 zai 持续 TimeoutError，3 次外层重试 × 4 次内层重试 = 12 次全失败，最终 `ok=False` 返回。

**Bug 2 — `daily_info_important_report.py` wiki 路径错了**

- 位置：`/Users/loyuruan/.hermes/skills/rainevo/scripts/daily_info_important_report.py:33-42`
- `DAILY_INFO_WIKI_DIR = .../macwiki/finance/compiled/每日信息汇总`（多了一层 `compiled/`）
- 实际文件：`/Users/loyuruan/.hermes/skills/rainevo/memory/macwiki/finance/每日信息汇总/2026-06-23.md`（28KB，今天已生成）
- `compiled/每日信息汇总/` 目录根本不存在 → `wiki_path.exists() == False` → 返回 `ok=False` → rc=1
- 该脚本纯 markdown 解析（不调 LLM），错误和 zai 无关，但跟 cron 同进同出被一起标红。

## 任务步骤

1. **修 Bug 1**：把 `_run_structure_audit`（`daily_info_compile.py:1245`）改成显式 fallback 链。参考：
   - 把单一 `call_llm(model="zai/glm-4.7", ...)` 改成 `for model in ("zai/glm-4.7", "deepseek/deepseek-v4-flash"): result = call_llm(model=model, route=None, ...)`（注意：显式给 model 时不能同时给 route，否则 chain 又被 route 覆盖成只 1 项）。
   - 任一模型返回 `ok=True` 且 `_parse_deepseek_audit_json` 解析成功 → 立刻 return 成功结果，记录 `model_used`。
   - 都失败 → 返回现有的 fail-closed 结构（保留 severity=high + issue code）。
   - `model_used`、`retries` 字段语义保留。
   - 解析失败的 JSON 也算"下一模型试"，不要在 zai 上死磕 3 次。

2. **修 Bug 2**：把 `daily_info_important_report.py:33-42` 的 `DAILY_INFO_WIKI_DIR` 改成：
   ```python
   DAILY_INFO_WIKI_DIR = (
       WORKSPACE_ROOT
       / "skills" / "rainevo" / "memory" / "macwiki" / "finance" / "每日信息汇总"
   )
   ```
   删除多出来的 `/compiled/`。脚本逻辑不变（已是纯 markdown 解析）。

3. **Fresh verification**（两脚本都要跑）：
   - a. `python scripts/daily_info_daily_cron.py --window evening --date 2026-06-23` → 期望 rc=0，6 步全 ✅，feishu 卡片显示绿卡"成功"。如果 zai 仍超时，确认 deepseek fallback 至少让 audit 通过。
   - b. `python skills/rainevo/scripts/daily_info_important_report.py --date 2026-06-23` → 期望 rc=0，输出 JSON 写到 `state/reports/daily_news_important/2026-06-23.json`。
   - c. 查生成产物存在 + 内容非空 + 与日报原文一致（`items` 数 ≥ 5）。

4. **门禁**：`~/.hermes/scripts/review_gate.sh`，无阻断 findings 才继续。

5. **单独 commit**：
   - commit message: `fix(daily-info-evening): add deepseek fallback to structure audit + fix wiki path`
   - 必须独立 commit，不要混入其他改动。
   - 涉及文件：`skills/rainevo/wiki_manager/daily_info_compile.py`、`skills/rainevo/scripts/daily_info_important_report.py`。

## 边界与约束

- **不要**改 cron schedule、不要动 jobs.json。
- **不要**改 `_FALLBACK_CHAIN` 默认配置（影响其他调用点）。
- **不要**改 `get_llm_route_chain(route="finality")` 的默认值（这是给 compile reduce 用的）。
- **不要**为 audit 步骤新增 env var；fallback chain 写死在调用处。
- 只动必要 2 个文件，最小改动面。
- 中文回复。

## 产出（精简回报，**默认静默**）

1. commit SHA（一行）
2. 状态：`DONE` / `DONE_WITH_CONCERNS` / `BLOCKED`
3. 如 BLOCKED：阻塞原因 + 所需确认（精简）
4. 如 DONE_WITH_CONCERNS：concerns 1-3 行
5. 如需主公进一步验证：明确说"需要验证 X"

不要回报完整 diff、log 尾巴、命令输出。遇到不显然根因升级朱雀，不要硬猜。