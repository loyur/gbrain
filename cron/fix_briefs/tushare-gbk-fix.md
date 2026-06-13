# Fix Brief: tushare-ths-member-weekly GBK decode

你是青蛇 qingshe profile 的执行角色。请修复 `tushare-ths-member-weekly` cron 的 UTF-8 decode 失败，并**单独 commit**。

## 问题
- Job ID: `tushare-ths-member-weekly`
- 包装脚本: `~/.hermes/scripts/cron/no_agent/tushare-ths-member-weekly.sh`
- 工作目录: `/Users/loyuruan/.hermes/skills/SupremeFormless`
- 实际调用: `bash scripts/run_tushare_group.sh ths_member`
- 已设: `PYTHONIOENCODING=gbk:replace`（stdout 已处理，但 Python 内部 read 仍失败）
- 报错原文: `'utf-8' codec can't decode byte 0xbc in position 376: invalid start byte`
- 历史失败日志: `~/.hermes/cron/output/tushare-ths-member-weekly/2026-06-13_14-01-48.md`
- 详细运行日志: `~/.hermes/logs/cron/no_agent/tushare-ths-member-weekly_*.log` 和 `~/.hermes/skills/SupremeFormless/logs/tushare_ths_member_weekly_crontab.log`

## 任务步骤
1. 定位 decode 失败源头：grep `SupremeFormless/scripts/` 和 `SupremeFormless/` 内相关模块，找到 `open(..., encoding='utf-8')` 或类似硬编码读取 GBK 字节流的位置。
2. 加编码 fallback：优先 utf-8 → 失败回退 gbk → 失败回退 gb18030 → 最后 `errors='replace'`。建议封装成 helper 避免散落。
3. 验证（fresh verification）：
   - 手动跑一次 `cd /Users/loyuruan/.hermes/skills/SupremeFormless && bash scripts/run_tushare_group.sh ths_member`，确认 exit 0 且无 UTF-8 decode 报错。
   - 跑 `~/.hermes/scripts/cron/no_agent/tushare-ths-member-weekly.sh`，确认 status=ok。
4. 走门禁：跑 `~/.hermes/scripts/review_gate.sh`（或按 `rules/gates.md` 指明的入口），无阻断 findings 才继续。
5. **单独 commit**：
   - commit message: `fix(cron/tushare-ths): handle GBK decode fallback for ths_member`
   - 必须单独一个 commit，不要混入其他变更。

## 边界与约束
- 不要改 cron schedule、不要动 jobs.json。
- 不要新增 env var（按 `rules/gates.md` 行为配置走 config，不走 env）。
- 只动必要文件，最小改动面。
- 如果发现是 SupremeFormless 内部多个文件都有同类问题，一并修；但 commit 仍只一个。
- 中文回复。

## 产出（必须回报）
1. 修复后的 patch（git diff 摘要）
2. 一次 manual run 的 exit code + 关键日志尾巴
3. `scripts/review_gate.sh` 通过证据
4. 单独 commit 的 SHA
5. 简要根因 1 段话（≤3 行）

如果遇到不显然根因 / 跨模块副作用，升级朱雀方案，不要硬猜。
