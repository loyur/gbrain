# 链式派工（Chain Dispatch）

**触发信号**：主公说「B 跑完后直接跑 A」「派完后接着派 X」类指令。

**核心约束**：B+A 是同一逻辑链路（前置修复 → 后置验证/补抓），中间不打断主公决策。

## 实施模式（4 步）

1. **同时落两份 brief 文件**：
   - B：`~/.hermes/cron/fix_briefs/<scope>-B.md`
   - A：`~/.hermes/cron/fix_briefs/<scope>-A.md`
   - A brief 开头必须含 **触发条件 gate**（例：`git log -1 --oneline` 必须含 B 的 commit message；不满足则 BLOCKED 返回，不重做 B）

2. **派 B 时 `notify_on_complete=true`**：hermes 完成时会自动注入回执到对话

3. **大象收到 B 回执 → 自动启动 A**：不再次问主公，不打扰，直接 `terminal(background=true)` 跑 A session
   ```bash
   HERMES_PROFILE=qinglong hermes chat -Q -q "$(cat ~/.hermes/cron/fix_briefs/<scope>-A.md)" 2>&1
   ```

4. **A 完成后再回报主公**：B+A 双 commit SHA + 关键证据一次性汇报

## 典型场景

- ✅ **修复+回灌**（2026-06-22 zsxq-preprocess-lock + 09:04 backfill）：修锁后必须用修复后的代码回灌漏数据
- ✅ **重构+回归**：改完核心代码后跑回归测试
- ✅ **数据迁移+验证**：迁完数据后用查询验证完整性
- ✅ **环境修复+cron 复跑**：修完 cron 后手动触发一次

## 禁忌

- ❌ B 没完成时直接派 A（缺前置条件，A 会 BLOCKED）
- ❌ Chain 中夹「问主公决策」节点（破坏自动闭环）
- ❌ Chain 长度 ≥3（应拆成多个独立 chain，避免回执串联太长）

## 首次落地案例（2026-06-22）

| 工单 | Brief | commit SHA | trace |
|---|---|---|---|
| B 修锁 | `zsxq-preprocess-lock-fix.md` | `c59b6629` | — |
| A 回灌 | `zsxq-backfill-0904.md` | `ac2a25ee` | `zsxq-backfill-0904-trace.md` |

B 完成后 hermes `notify_on_complete` 自动注入回执 → 大象立即派 A → A 完成再一次性汇报。

完整证据（含 PostgreSQL 入库验证）：`supremeformless-crawler-arch/references/preprocess-lock-deadlock-2026-06-22.md`。
