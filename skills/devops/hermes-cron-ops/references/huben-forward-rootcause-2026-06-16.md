# 虎贲发帖连续失败 → 朱雀复盘 → 青龙 + Kanban 落地（2026-06-16）

完整端到端案例：no_agent cron 任务连续失败 ≥3 次 → 升级朱雀复盘 → 方案 A/B 拆分 → 青龙热修 A + Kanban 卡跟踪 B。**下次同类场景（连续失败升级朱雀）可直接复用本案例的链路模板。**

## 时间线

| 时间 | 事件 | 结果 |
|---|---|---|
| 06-16 15:00 | huben-forward-regular rc=127 | ❌ `mktemp File exists`（残留旧模板文件） |
| 06-16 17:00 | huben-forward-regular rc=127 | ❌ 同 mktemp 错误（wrapper 仍未修） |
| 06-16 17:11 | huben-forward-regular rc=-9 | ❌ SIGKILL（前次失败连带） |
| 06-16 17:59 | huben-forward-final rc=1 | ❌ Chrome `launch_persistent_context` 180s 超时 |
| 06-16 19:13 | huben-forward-regular | ✅ silent 成功 |
| 06-16 19:20 | 朱雀出 A3 修复（commit 19:20） | ✅ |
| 06-16 21:14 | huben-forward-regular | ✅ silent 成功（自愈） |
| 06-16 21:30 | 主公问"虎贲发帖不是默认静默吗？查一下" | 🔍 大象查 cron output 找到 3 次失败 |
| 06-16 21:34 | 大象按规则升级朱雀复盘（朱雀建议选 A） | 📋 |
| 06-16 21:35 | 主公选 A → 大象派朱雀 session proc_64a645a3c0e9 | 🔧 |
| 06-16 21:39 | 朱雀方案回 session 20260616_212941_8fdbc2 | 📄 4 根因 + A/B 方案 |
| 06-16 21:42 | 大象派青龙 A + 入 Kanban t_42cb62cf（assignee=qinglong, P1, B 方案） | 🚀 |
| 06-16 21:46 | 青龙 commit c9515db7（A1 + A2 完成） | ✅ DONE |

## 关键根因（朱雀复盘）

1. **mktemp 旧模板** — `huben-forward-regular.sh` 当前 wrapper 已修（X 在末尾、无 `.sh` 后缀），但 17:00 跑出的错误信息仍带 `.sh` 后缀——说明 17:00 跑的是旧版本 wrapper（被 19:20 commit 修了）。**wrapper 改了 ≠ 旧进程残留文件被清**。
2. **SingletonLock 残留** — `/Users/loyuruan/.hermes/browser_profiles/zsxq_forward/SingletonLock` 残留 → Chrome `launch_persistent_context` 启动超时 180s → browser fallback 失败。
3. **browser fallback 失败拖累整轮 rc=1** — `forward_zsjx_to_huben.py` 第 1897-1906 行 `except BrowserFallbackUnavailable: break` 让单条 browser 失败终止整轮；HTTP API 主路径走通了也不算数。
4. **17:11 SIGKILL** — gtimeout watchdog 或前次失败连带；不影响修复方案。

## 朱雀方案 A（10 分钟热修，青龙执行）

| ID | 任务 | 状态 |
|---|---|---|
| A1 | 清 `zsxq_forward` profile 下 SingletonLock/SingletonSocket | ✅ c9515db7 |
| A2 | 修 `huben-forward-final.sh` 的 mktemp（X 在末尾、去 `.sh` 后缀） | ✅ c9515db7 |
| A3 | 19:20 commit 已落（修 `forward_zsjx_to_huben.py` API only 路径） | ✅ 跳过 |

## 朱雀方案 B（本周内，Kanban 卡跟踪）

- **B1** 批量修 ~30 个 no_agent 脚本的 mktemp 模板（grep `\.XXXXXX\.sh`）
- **B2** `BrowserSession._start()` 增加 SingletonLock 预清理
- **B3** `forward_zsjx_to_huben.py` browser fallback 失败降级为非阻塞（`break` → `continue`）
- **B4** wrapper 加 mktemp 失败立即退出（`set -e` 或 `[ -z "$cmd_file" ] && exit 1`）
- **B5** 统一 `scripts/cron/lib/mktemp_safe.sh` 片段，所有 wrapper source 它

## 派工链路模板（下次直接复用）

```
1. 主公问/大象发现 cron 任务连续失败 ≥3 次
   ↓
2. 大象按 AGENTS.md 红线 9 升级朱雀复盘（L4 特难）
   - 不直接分析根因（违反 Pitfall 47：cron 失败不分析）
   - 给朱雀 brief：时间线 + 错误信息 + 已知事实 + 派工 carrier（hermes --profile zhuque chat -q ...）
   ↓
3. 朱雀回方案（大象派工 brief 必带 "派 <profile>" 之前 cat config.yaml 校验，见 Pitfall 56）
   ↓
4. 大象给主公"朱雀建议"标签 + 选项 A/B/C
   - A = 热修（10-30 min，青龙直派）
   - B = 根治（本周内，入 Kanban 卡 P1）
   - 大象默认朱雀建议为主公选项（主公 2026-06-15 选 A 流程）
   ↓
5. 主公拍板
   ↓
6. 大象派青龙 A（hermes --profile qinglong chat -q brief --yolo --cli -Q）
   + 大象入 Kanban B（hermes kanban create --assignee qinglong --priority 1 --body "..."）
   ↓
7. 青龙完成 commit → 大象跑 2 件套（角色汇报 + path 抽查，见 Pitfall 41）
   ↓
8. B 卡等青龙下次空闲自行 claim，或主公指定触发
```

## 关键命令（实战验证）

派朱雀（注意 `-q` 不是 `-z`，见 Pitfall 57）：

```bash
cat > /tmp/huben-zhuque-brief.md <<'BRIEF_EOF'
【Brief 内容】...
BRIEF_EOF

hermes --profile zhuque chat -q "$(cat /tmp/huben-zhuque-brief.md)" --yolo --cli -Q
```

派青龙 + 入 Kanban：

```bash
# 派青龙
cat > /tmp/huben-qinglong-brief.md <<'BRIEF_EOF'
【Brief 内容】...
BRIEF_EOF

hermes --profile qinglong chat -q "$(cat /tmp/huben-qinglong-brief.md)" --yolo --cli -Q

# 入 Kanban
hermes kanban create --assignee qinglong --priority 1 \
  --body "$(cat /tmp/huben-kanban-b-body.md)" \
  "虎贲发帖-B方案根治(mktemp+浏览器降级)"
```

查 cron 任务当前状态（确认 silent = 成功）：

```bash
python3 ~/.hermes/scripts/hermes_cron_lookup.py --include-crontab | grep huben
ls -lt ~/.hermes/cron/output/huben-forward-regular/*.md | head -5
cat ~/.hermes/cron/output/huben-forward-regular/<latest>.md
```

## 派工 brief 模板要点（本案例验证）

1. **必填** — 任务 / 难度 / 边界（允许/禁止改动路径）/ 验收 / 执行闭环（review_gate + crystallize + commit）/ 输出要求（中文 + 默认静默 + 精简）
2. **派朱雀必加** — "只给建议不执行 / 不动业务文件 / 不 commit"（朱雀 profile disabled_toolsets 已禁用 code_execution/cronjob/delegation/messaging/computer_use，但 brief 显式说更稳）
3. **派青龙必加** — "边界：不改其他 ~30 个 no_agent 脚本（那是 B 方案，本周内单独排期）/ 不重启 huben 业务流程 / 不改 profile config.yaml"
4. **必跑 fresh verification 2 件套**（见 Pitfall 41）：
   - 件套 1：角色汇报（执行角色回传 commit hash + 主题 + 文件数 + tier + verdict）
   - 件套 2：path 抽查（大象跑 `git show <sha> --name-only --format=` × N commits，对账 brief 允许/禁止路径）

## 反例信号（命中立即警觉）

- cron 任务失败 ≥3 次但大象自己开始分析堆栈 → 违反 Pitfall 47（cron 失败不分析），应直接派朱雀
- 派工 brief 写"派 zhuque"但没 `cat ~/.hermes/profiles/zhuque/config.yaml` 校验 → 违反 Pitfall 56（profile config 漂移）
- 派工命令含 `chat -z` → 违反 Pitfall 57（应改为 `chat -q`）
- 大象给主公 A/B/C 但没标"朱雀建议"标签 → 违反主公 2026-06-15 偏好（先朱雀后选项）
- 青龙 commit 后大象没跑 2 件套 → 违反 Pitfall 41（path 抽查是唯一不能砍的越界 commit 防御）

## 与 SKILL.md 已有规则的对应

- 重要陷阱 9（cron-ops SKILL.md）：同一执行角色同一任务连续失败 ≥3 次 → 升级朱雀复盘（AGENTS.md 红线 9）
- Pitfall 47（routing-brain SKILL.md）：cron 失败通知 → 不分析 → 立即派工 + 修完必须补跑验证
- Pitfall 56（routing-brain SKILL.md）：派工前必校验 profile 实际 config
- Pitfall 57（routing-brain SKILL.md）：hermes CLI 派工 flag 错误（`-z` vs `-q`）
- Pitfall 41（routing-brain SKILL.md）：派工后 fresh verification 2 件套
- 主公 2026-06-15 选 A 流程：朱雀任何方案（含高后果）都直接落地，不再主公拍板（仅方案歧义/元规则/已 commit 规则冲突时例外）