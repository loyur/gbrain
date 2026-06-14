# 角色路由细化纪要 — 2026-06-14

主公 2026-06-14 多轮明确：

1. **白虎 = 仅排查/审查**，**不**承接"暂停 cron / 改 profile config / 改 gitignore"等纯执行任务。
   - 修复只在"review 中发现 bug"时发生（自修 + review gate + commit）。
   - 大象过去误派：暂停 zsxq cron、改 qinglong opencode-go fallback、改 config.yaml provider 注册——均属违规派工，应派青蛇/青龙。

2. **青蛇 = 中低难度执行**，复杂任务必须同时调三件套：
   - `skills/smallcode/`（受限 diff）
   - `skills/codegraph/`（代码依赖理解）
   - `skills/understand-anything/`（仓库理解）

3. **青龙 = 高难度执行**，自修 + review gate + commit 闭环。

4. **朱雀 = 研究/方案 + 反复错误 2 次以上任务兜底**（权限提升）。
   - 错误兜底归朱雀，不属各执行角色。
   - 触发条件：同任务同角色连续失败 2 次。

5. **玄武 = WikiOps**：所有 wiki 编译/索引/健康度任务都应是玄武。
   - 20:30 每日信息汇总（玄武增量-晚间）：agentId=xuanwu ✅
   - 6 个 wiki 增量路由编译窗口（01/05/09/13/17/21 点）：agentId=xuanwu ✅
   - zsxq-notebooklm-md-ingest-2200：noAgentScript 不走 LLM（agentId 字段无效）

## 已记入 rules/roles.md

```markdown
## 角色路由细化（主公 2026-06-14 明确）
- 白虎 = 仅排查/审查；不承接执行/修复。修复发现的问题转青龙/青蛇，不再"白虎排查 + 白虎顺手修"。
- 青蛇 = 中低难度执行；复杂任务必须同时调用 skills/smallcode/ + skills/codegraph/ + skills/understand-anything/ 三件套。
- 青龙 = 高难度执行；自修 + review gate + commit 闭环。
- 朱雀 = 研究/方案 + 各角色反复错误 2 次以上任务兜底（主公 2026-06-14 明确提升朱雀权限）。
```

commit `bf07e27`（已入库）。

## 汇报格式偏好（主公 2026-06-14 选 C）

```
🏃 N跑 | ✅ N完 | ⏸ N阻

关键：
- ✅ <标题>（<关键数据>）
- 🏃 <标题>（pid XXXXX）
- ⏸ <标题>（原因）
```

- 成功静默；只有出错/阻塞/需决策/被问起时才报。
- 关键列表 ≤ 5 行；超出拆分或聚合。
- 详细数据/diff/log 仅在主公问起时调出。

## 大象自身踩坑（避免重犯）

1. **派白虎做执行任务**（暂停 zsxq cron / 改 opencode-go fallback / 改 config.yaml provider）—— 违规，应派青蛇/青龙。
2. **派工时 brief 文件路径不存在**——多个 background terminal 因 `/tmp/brief_xxx.md` 不存在失败（`FileNotFoundError: '/tmp/brief_xxx.md'`）。写 brief 后必须先确认文件存在再派工。
3. **shell heredoc 用 `$(cat ...)` 传含 `$(...)` 反引号的 brief**——bash 会展开命令替换。正确做法：写 `/tmp/brief.md` + `chmod 600` + 用 `python3 /tmp/hermes_dispatch.py` + `HERMES_BRIEF_FILE` 路径传参。
4. **不轮换已泄露的 API key**——明文 key 出现在 registry.json / 朱雀 grep 输出 / 飞书 DM 历史 = 已泄露，应主动轮换（除非主公明令保留）。
5. **汇报格式过长**——主公偏好"极简两段式"，不要展开详细分析/数据/diff。
6. **`hermes -q` 不存在**——白虎测试连通性时用 `-q` 报错，正确是 `-z`。
