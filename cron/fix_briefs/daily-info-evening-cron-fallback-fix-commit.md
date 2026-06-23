# Fix Brief (续): 仅 verify + commit 两目标文件

你是 **青龙 qinglong** profile 执行角色。前次 brief 的代码修改已完成，但 600s 超时前未 commit。本次只做收尾。

## 现状
- 已修改文件（git status）：
  - ✅ **目标**：`skills/rainevo/scripts/daily_info_important_report.py`（删 /compiled）+ `skills/rainevo/wiki_manager/daily_info_compile.py`（audit 加 zai→deepseek fallback chain）
  - ⚠️ **不在本次 brief 范围、不要动**：scripts/news_knowledge_extractor.py、skills/rainevo/SKILL.md、skills/rainevo/rainevo-brain-maintenance/SKILL.md、skills/rainevo/wiki_manager/README.md、skills/rainevo/wiki_manager/SKILL.md（这些是其他工作遗留或本批未授权范围，**不要纳入本 commit**）

## 任务步骤（严格收尾，不重做代码）

1. **只 stage 两个目标文件**：`git add skills/rainevo/scripts/daily_info_important_report.py skills/rainevo/wiki_manager/daily_info_compile.py`
2. **门禁**：`bash ~/.hermes/scripts/review_gate.sh`，无阻断 findings 才继续。
3. **Fresh verification**（任一即可）：
   - a. 跑 `python skills/rainevo/scripts/daily_info_important_report.py --date 2026-06-23` 期望 rc=0。
   - b. 跑 `python scripts/daily_info_daily_cron.py --window evening --date 2026-06-23 --dry-run` 看是否所有 6 步走通（dry-run 不实际发 LLM，但能验证脚本可执行）。**不要在 production 时间窗跑完整 evening cron（避免重复推送飞书）**。
4. **单独 commit**：
   - commit message: `fix(daily-info-evening): add deepseek fallback to structure audit + fix wiki path`
   - 仅 stage 上一步列的两个文件。
   - 不要 amend、不要 merge、不要 include 其他改动。
5. **结束后 git status 截图确认**：剩下未提交的修改文件保持原状（不是你的责任）。

## 边界与约束

- 不要碰其它 5 个 modified 文件。
- 不要 amend 其他 commit。
- 不要为 audit 步骤新增 env var。
- 不要重跑 evening production cron（飞书会再推一次）。
- 中文回复。

## 产出（精简回报，**默认静默**）

1. commit SHA（一行）
2. 状态：`DONE` / `DONE_WITH_CONCERNS` / `BLOCKED`
3. review_gate 输出（"无阻断"/具体 findings）
4. verification 结果（rc=0 或具体错）
5. git status 截图确认未授权文件未动

不要回报完整 diff。