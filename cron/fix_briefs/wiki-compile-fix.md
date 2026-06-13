# Fix Brief: Wiki 编译 13:20 + 17:20 光模块.md 质量失败

你是玄武 xuanwu profile 的执行角色。请修复 Wiki 增量路由编译 13:20 / 17:20 两个 cron 窗口因 `finance/compiled/AI算力/光模块.md` 质量检查失败的同源问题，并**单独 commit**。

## 问题
- Job IDs:
  - `bed995a5-962f-4a80-933e-7ba9b466f7e9`（13:20）
  - `f0533c96-c285-4a78-a46f-5e5700b93e64`（17:20）
- 两个 job 调用的命令相同：`cd ~/.hermes && /usr/bin/env python3 scripts/wiki_compile_router.py --domains all --tiers all --json`
- 包装脚本:
  - `~/.hermes/scripts/cron/no_agent/bed995a5-962f-4a80-933e-7ba9b466f7e9.sh`
  - `~/.hermes/scripts/cron/no_agent/f0533c96-c285-4a78-a46f-5e5700b93e64.sh`
- 详细日志: `~/.hermes/logs/wiki_compile_router_cron.log`
- 失败 run_report 位置: `~/.hermes/state/run_reports/wiki-route-parallel-finance-raw-20260613-{1320,1720}.json`
- 质量检查的 compiled 文件: `~/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/AI算力/光模块.md`
- 质量分: 33（低于阈值），`duplicate_paragraphs: 23`（penalty=25）。同时还有 missing_source_anchor 等 minor。

## 根因（已确认）
- tier=parallel, domain=finance 的编译任务对 `finance/compiled/AI算力/光模块.md` 反复注入相同段落："Meta NPO 订单传言" + "云南锗业谈判涨价传闻" + "小作文/市场传闻（2026-W22，5.28）" 至少 23 次。
- 注入路径上有 AUTO-GENERATED:WIKI-MANAGER 标记，是 wiki_manager 增量编译管线产物，但去重逻辑失效或被跳过。

## 任务步骤
1. 排查 duplicate 源头：
   - 读 `scripts/wiki_compile_router.py` 和 `skills/rainevo/wiki_manager/compile` 路径
   - grep `finance/raw/AI算力/` 或 `finance/compiled/AI算力/` 的源文件，看是哪一份 raw 在多次被 compile 链路注入。
   - 查 `--resume` + `--peak-behavior normal` 是否引入了 re-inject。
2. 三选一（按实际情况选最优）：
   - A) 修复 raw source 去重（推荐，最稳）
   - B) 修复 wiki_compile_router / wiki_manager 去重逻辑
   - C) 清掉 `光模块.md` 中 23 个重复段，让 quality gate 通过，路由自然恢复
3. 验证（fresh verification）：
   - 跑 `cd ~/.hermes && /usr/bin/env python3 scripts/wiki_compile_router.py --domains finance --tiers parallel --json`，确认 quality_gate.passed=true 且 duplicate_paragraphs=0
   - 然后跑一次完整：`python3 scripts/wiki_compile_router.py --domains all --tiers all --json`，确认 exit 0
   - 同时手跑两个 no_agent 包装脚本，确认 status=ok
4. 走门禁：`~/.hermes/scripts/review_gate.sh`，无阻断才继续。
5. **单独 commit**：
   - commit message: `fix(wiki/compile): resolve 光模块.md duplicate_paragraphs quality failure`
   - 单独一个 commit，不要混入其他。

## 边界与约束
- 不要改 cron schedule，不要动 jobs.json。
- 不要去删 raw source（除非确认是损坏的源头）。优先选 A/B。
- 涉及 wiki content 修改要明确告诉主公：哪些 .md 被改了。
- 如果 duplicate 的本质是 raw 文件真的重复 23 份（导入错误），那是数据问题，要明确报告，建议单独任务处理。
- 中文回复。

## 产出（必须回报）
1. 修复后的 patch（git diff 摘要）
2. 一次完整 manual run 的 exit code + 关键日志（quality_gate 段落）
3. `scripts/review_gate.sh` 通过证据
4. 单独 commit SHA
5. 根因 + 选了哪个选项（ABC）一段话
6. 受影响 .md 文件清单

如果走 A/B 路径都涉及跨模块副作用（wiki_manager / wiki_compile_router 都动），升级朱雀方案。
