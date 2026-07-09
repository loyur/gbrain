---
name: hermes-cron-health-watcher
description: 当需要执行 Hermes cron 健康巡检与自愈派工时使用（jobs.json 中 cron-heal-watcher 的 agentId 为白虎 baihu，schedule `0 */6 * * *`）。覆盖读取 jobs.json、识别需修复项、按 SILENT/异常规则输出报告、避免重复派工已修复问题。修复链路按难度分流：L1简单（脚本改造/wrapper修复/参数调整）→白虎(baihu)；L2+困难（多模块/根因复杂/跨profile）→青龙。青龙失败后朱雀研究方案；再交青龙按方案落地。
---

# Hermes Cron Health Watcher

## 角色边界

你是白虎(baihu)，**只做**健康巡检、证据汇总、低风险重试结果核验和派工。不要直接修改代码、配置、权限、凭证、provider、SQL、迁移；不要删除/清理、重启服务、实盘交易或对外发送消息。

发现需要修复的问题时，按固定自愈链路处理：

1. 首次修复派青龙(qinglong)执行。
2. 青龙失败、超时、BLOCKED、gate fail、无 commit 或结论不清时，派朱雀(zhuque)只做根因复盘和修复方案。
3. 朱雀产出方案后，再派青龙按方案落地修复、fresh verification、review gate 和 commit。

朱雀不执行落地、不提交、不做外部副作用。青龙处理高后果项（权限/凭证/provider、SQL/迁移、删除/清理、重启、实盘或对外发送）时必须先 BLOCKED 并说明所需确认。

## no_agent 工作目录陷阱：相对路径解析失败（高频 bug class）

no_agent cron runner 执行脚本时 **cwd = 脚本所在目录**（`~/.hermes/scripts/cron/no_agent/`），**不是** `~/.hermes/`。因此 wrapper 内用相对路径 `python3 scripts/crawlers/foo.py` 会解析到错误目录，报 `[Errno 2] No such file or directory`。

- 诊断：日志尾部 `can't open file '.../scripts/cron/no_agent/scripts/...'` 即命中。
- 修复：`python3` 前加 `cd "$HERMES_HOME"`。
- 预防：创建新 no_agent wrapper 时第一条业务命令前必须 `cd "$HERMES_HOME"`。
- 完整诊断流程、修复模板、批量检查命令详见 `references/cron-no_agent-relative-path-pitfall.md`。

## cron job `script` 字段前导 `scripts/` 陷阱（与 cd 陷阱同症状、不同根因）

cron job 的 `script` 字段在 jobs.json 中存为 `scripts/rainevo_reading/foo.sh`（带前导 `scripts/`），scheduler `_get_hermes_home() / "scripts" / script` 拼接后变 `HERMES_HOME/scripts/scripts/rainevo_reading/foo.sh`，报 `Script not found: .../scripts/scripts/...`。 <!-- REPLACED by ~/.hermes/scripts/review_gate.sh -->

**与 cd 陷阱的关键区别**：cd 陷阱是 wrapper 内 `python3` 相对路径错位（修 wrapper）；本陷阱是 job **配置层** `script` 字段本身错位（修 jobs.json 或修创建 cron job 的 plan 模板）。症状都是路径里多一层 `scripts/`，但前者用 `rg 'scripts/cron/no_agent/scripts'` 命中（cwd 在 wrapper 目录），后者用 `rg 'scripts/scripts/'` 命中（无 `cron/no_agent/`，单纯双 `scripts/`）。

- **诊断**：`last_error` 含 `Script not found: .../scripts/scripts/...` + jobs.json 中对应 job 的 `script` 字段以 `scripts/` 开头 → 命中本陷阱。
- **修复**：将 jobs.json 中该 job 的 `script` 字段去掉前导 `scripts/`（改为 `rainevo_reading/foo.sh`）。同时检查创建该 job 的 plan / 模板（如朱雀/青龙派工的执行 brief），把错误的 `script: scripts/...` 改成 `script: ...`，避免下次再用同一模板又造出坏 job。
- **预防**：cron 创建 brief / 配置模板中 `script:` 字段一律用相对 `HERMES_HOME/scripts/` 的路径（**不含** `scripts/` 前缀）。

### 子陷阱（2026-06-26 新增）：新格式 job 缺失 agentId + payload.kind → 同症状、不同根因

**症状**与主陷阱**完全一致**：`last_error = "Script not found: .../scripts/scripts/cron/no_agent/<name>.sh"`，错误路径出现双 `scripts/` 前缀。

**关键区别**：jobs.json 中该 job 的 `script` 字段已经是正确的 `cron/no_agent/<name>.sh`（**不**以 `scripts/` 开头）。真正的原因是 job 缺少 `agentId` 和 `payload.kind: "noAgentScript"` 字段——以「新格式」注册（通过 `hermes cron create` 或直接写入 jobs.json），只有 `script`/`no_agent`/`schedule` 等顶层字段，没有 `agentId` + `payload.kind: "noAgentScript"` 结构。scheduler 对两种格式走不同路径解析逻辑，新格式下即使 `script` 字段正确，路径拼接仍出错。

**诊断三步**：

```bash
# 1. 确认 symptom 一致（但 script 字段正确）
rg '"script":\s*"cron/no_agent/<job-id>.sh"' ~/.hermes/cron/jobs.json  # 不带 scripts/ 前缀

# 2. 检查缺失字段
python3 -c "
import json
d = json.load(open('/Users/loyuruan/.hermes/cron/jobs.json'))
for j in d['jobs']:
    if j['id'] == '<target-id>':
        missing = [k for k in ['agentId', 'payload'] if k not in j]
        if missing:
            print(f'MISSING: {missing}')
        else:
            print('Has agentId + payload — root cause is not here.')
"

# 3. 对比 config 源——job 是否只存在于 jobs.json（runtime）而不在 jobs.config.json（config source）
python3 -c "
import json
for path in ['cron/jobs.json', 'cron/jobs.config.json']:
    d = json.load(open(path))
    found = any(j['id'] == '<target-id>' for j in d.get('jobs', []))
    print(f'{path}: {\"FOUND\" if found else \"NOT FOUND\"}')
"
```

- **修复**：补全 `agentId`（按语义选 `baihu`/`qinglong`/`xuanwu`）和 `payload.kind: "noAgentScript"` + `payload.timeoutSeconds` + `payload.command_sha256`（可留空或按同类 job 模板填充），或在 `jobs.config.json` 中重建该 job。
- **预防**：通过 `hermes cron create` 创建 job 后，手动验证 jobs.json 中该 job 包含 `agentId` 和 `payload.kind: "noAgentScript"` 字段。缺少则在 `jobs.config.json`（配置源）中补全。
- **派工去重**：由于根因是 job 字段不全（非代码 bug），**不派青龙/朱雀**。修复建议直接在报告中输出，等主公或下轮 watcher 按报告手动修 jobs.config.json。
- **dedup sub-pattern（jobs.json 经验性修正）**：当 `last_error` 报 `scripts/scripts/` 路径，但当前 jobs.json 的 `script` 字段已经不带前导 `scripts/`（即 `(scripts_dir / script).resolve()` 路径上文件已存在），说明 jobs.json 在失败后被手动修正。无需派青龙，**等下次调度窗口验证**；若同 fingerprint 复发，升级青龙修 cron 创建链路 + plan 模板。
- **dedup 正向佐证：curator 备份取证**（关键诊断步骤）：当 jobs.json 经验性修正 dedup 命中时，**`skills/.curator_backups/<timestamp>/cron-jobs.json` 是确认「修正前值」的关键证据**。该目录按时间戳存有 jobs.json 的历史快照（每次 cron curator 备份触发时写入），对比备份中**创建时**的 `script` 字段值与当前 jobs.json 值：若备份里是 `scripts/rainevo_reading/...`（带前导）而当前是 `rainevo_reading/...`（无前导），则强证明「post-fix / pre-error」是真实手动修正而非分析错误。**没有 curator 备份佐证的 dedup 判别只是经验推断，有 curator 佐证则是闭环证据**。取证命令：
  ```bash
  ls -dt /Users/loyuruan/.hermes/skills/.curator_backups/*/cron-jobs.json | head -3
  # 在最新一份备份中查目标 job：
```python3
import json
with open('<最新备份路径>/cron-jobs.json') as f: bk=json.load(f)
for j in bk['jobs']:
    if j['id']=='0bea68e1a538': print('BACKUP script:', repr(j.get('script')))
```
  ```
- **实战（2026-06-19 12:00 巡检）**：命中 `0bea68e1a538` rainevo-finance-daily-brief——jobs.json 当前 `script: raineescript`（无前导）已自愈；`profiles/zhuque/reports/rainevo-reading-system-plan-2026-06-18.md` plan 模板仍错写 `script: ~/.hermes/scripts/rainevo_reading/finance_daily_brief.sh`，下轮复发需升级青龙修创建链路。 <!-- REPLACED by ~/.hermes/scripts/review_gate.sh -->
- **实战（2026-06-19 18:00 巡检）**：同一 fingerprint 第 2 次连续命中（12:00 → 18:00）。last_run_at=2026-06-19T08:00:56、last_error 与 12:00 一致（双 `scripts/` 路径错误），但当前 jobs.json `script` 字段已无前导 → 仍是经验性修正 dedup，不是「同 fingerprint 复发」。维持「等下次窗口验证」，未到 2026-06-22 08:00 周一 schedule 不重复派工。**判别要点**：跨 watcher 周期看到同一 last_error 时，先比对「last_error 时间戳 vs jobs.json `script` 字段当前值 vs 首次修正时间戳」再判 dedup；若 last_error pre-fix / jobs.json post-fix / 未到下次窗口 → 纯 dedup；只有 post-fix 仍 fail 才升级青龙。完整跨周期观察记录见 `references/cron-job-script-field-leading-prefix-pitfall.md` 「实战案例 18:00 巡检」一节。
- **实战（2026-06-20 00:00 巡检）**：同 fingerprint 第 3 轮稳定命中 dedup（12:00 / 18:00 / 00:00 连续 3 个 6h 周期）。关键观察：jobs.json 整个 6/19 无新 run（schedule `0 8 * * 1-5` 下次 = 6/22 08:00），last_error 一直是 6/19 08:00 pre-fix 数据，last_status 字段未刷新。**旁证 `c6ae4bc14bc2` (rainevo-finance-change-push) 同结构 job 2 天内 16 次成功执行**，确认当前 jobs.json 路径解析机制无 bug，问题确实在已修正的 0bea68e1a538 个案。**本轮同时命中 3 型 dedup**（Type A 自愈 commit / Type B jobs.json 经验性修正 / Type C 首次调度未到点）—— 6h 巡检的"低噪声常态"。闭环触发条件：6/22 08:00 跑成功 → 主动派青龙修 `profiles/zhuque/reports/rainevo-reading-system-plan-2026-06-18.md` plan 模板（预防性不等复发）；若 6/22 仍 fail → 升级青龙同步修 script 字段 + plan 模板。
- **实战（2026-06-20 06:00 巡检）**：同 fingerprint 第 4 轮稳定命中 dedup。**新增正向取证**：用 `skills/.curator_backups/2026-06-18T13-19-53Z/cron-jobs.json`（创建时刻）对比当前 jobs.json，确认备份里 `script: '~/.hermes/scripts/rainevo_reading/finance_daily_brief.sh'`（**带前导**）而当前 `script: 'rainevo_reading/finance_daily_brief.sh'`（**无前导**）——给「post-fix dedup」判别加上闭环证据，从经验推断升级为正向佐证。**3 个旁证叠加**：① curator 备份证明创建时字段错位 ② 同结构兄弟 job `c6ae4bc14bc2` 当日 06:00 已成功执行 ③ 脚本本身手动 `bash` 执行 exit 0 + 输出正常简报。`tushare-ths-member-weekly` 同步命中 Type A dedup（fix commit `210d0dec` gbk fallback，今日 14:00 ~8h 后验证），新增 `codex-health-check-daily` 命中 Type C dedup（`87a40002 (2026-06-19 F3)` 新建，next 2026-06-21 02:00 未到首调窗口）。

## no_agent wrapper 桥接：real script 在 skills/ 树外（scheduler 强制 `scripts/` 前缀的根因侧）

**与上面两个 sub-pattern 的关键区分**（症状相似、根因不同、修法不同）：

| 模式 | 错误路径特征 | 根因 | 修法 |
|---|---|---|---|
| cwd 陷阱 | `.../scripts/cron/no_agent/scripts/...` | wrapper 内 `python3 scripts/...` 相对路径，cwd 在 wrapper dir | wrapper 内 `cd "$HERMES_HOME"` |
| jobs.json `script` 字段双 `scripts/` | `.../scripts/scripts/...` | jobs.json 字段以 `scripts/` 开头，scheduler 再拼一个 | jobs.json 字段去掉前导 `scripts/` |
| **wrapper 桥接（本节）** | `.../scripts/skills/...` 或 `.../scripts/<其它非脚本树>/...` | real script 在 `~/.hermes/skills/<x>/scripts/...` 或 `~/.hermes/<其它树>/`，scheduler 强制加 `scripts/` 前缀，**无论 jobs.json 字段怎么改都解不开** | **创建薄 wrapper** at `~/.hermes/scripts/cron/no_agent/<id>.sh` exec 真实脚本的绝对路径 |
| **zsh -lc PATH 不可靠** | `exit 127` + `command not found: <binary>`，但 binary 文件存在、wrapper 中 `export PATH=...` 已设置 | `zsh -lc` 登录 shell 在 cron 环境下可能不参与 PATH export，或 rc 文件覆盖 PATH | wrapper 内命令改用**绝对路径**；详见 `references/no-agent-zsh-lc-path-pitfall.md` |

**症状诊断**：
- `jobs.json last_error` 含 `Script not found: .../scripts/skills/<x>/...` 或 `.../scripts/<非脚本树>/...`
- 路径中**没有** `cron/no_agent/` 子串（区别于 cwd 陷阱）
- 路径中**没有** `scripts/scripts/` 双前缀（区别于字段前导陷阱）
- 推测 jobs.json `script` 字段值（如 `skills/SupremeFormless/scripts/crawling/foo.sh`）去掉 `scripts/` 前导后**仍是真实脚本所在的目录**（如 `skills/...`），但 scheduler 解析时强制把它当相对路径拼到 `scripts/` 下 → `scripts/skills/...` → 文件不存在

**根因**：scheduler 解析 `script` 字段时**总是**用 `(scripts_dir / script).resolve()`，无法跨树引用。jobs.json 字段改成 `../skills/<x>/...` 也救不了（resolve 后仍会被归一化到 `scripts/`）。**唯一**正确做法是在 `scripts/cron/no_agent/` 下放一个 wrapper shell 脚本，把绝对路径 exec 出去。

**修复模式**（薄 wrapper，3 行核心 + 注释 + chmod +x）：

```bash
#!/usr/bin/env bash
# Wrapper for job <id> (<job-name>)
# delegates to the real script under skills/ tree.
#
# scheduler resolves non-absolute script paths relative to HERMES_HOME/scripts/.
# The real script lives under HERMES_HOME/skills/ (not scripts/), so we need
# this wrapper in the scripts/ tree to bridge the path.
set -euo pipefail
exec /Users/loyuruan/.hermes/skills/<skill-name>/scripts/<real-script>.sh "$@"
```

- jobs.json `script` 字段：`cron/no_agent/<id>.sh`
- wrapper 必须 `chmod +x`
- wrapper 第一行业务命令必须 `exec <abs-path> "$@"`（**绝对路径**，避免 cwd 陷阱叠加）
- commit message：`fix(self-heal): <id> <job-name> wrapper bridge`

**dedup 判定（修复后等下次窗口验证）**：
- wrapper 文件 `ls -la` 显示 `-rwx--x--x` + 路径正确
- `bash <wrapper> --help` 或 dry-run 参数 → exit 0（验证 `exec` 路径可达）
- jobs.json `script` 字段 = `cron/no_agent/<id>.sh`（basename，无 `scripts/` 前导）
- `git log` 有 `fix(self-heal)` commit + commit 时间 > last_error 时间
- next_run_at 未到

满足以上 5 条 → dedup，等下次自然窗口验证。

**实战（2026-06-24 00:04 巡检）**：命中 `983573625640` (爬虫-preprocess-batch-兜底)——`last_error: Script not found: /Users/loyuruan/.hermes/scripts/skills/SupremeFormless/scripts/crawling/run_preprocess_batch.sh`（注意是 `scripts/skills/` 不是 `scripts/scripts/`，与字段前导陷阱区分）。fix commit `3557ee67 fix(self-heal): 983573625640 preprocess-batch-兜底 script path wrapper` (2026-06-23 06:14) 在 `~/.hermes/scripts/cron/no_agent/983573625640.sh` 落薄 wrapper + `exec` 真实脚本绝对路径；本轮手动 `bash wrapper --help` exit 0 → dedup 命中；next_run_at 2026-06-24 03:30（约 3h 后）。**升级朱雀触发条件**：若 06-24 03:30 仍报 `Script not found: .../scripts/skills/...`，升级朱雀排查 wrapper exec 链 / scheduler 路径解析逻辑。

## cron-heal-watcher 自指失败：provider 余额类 402（非代码可修，必走 dedup）

白虎 cron-heal-watcher 自己报 `last_error: RuntimeError: Error code: 402 - {'error': {'message': 'Insufficient Balance', 'type': 'unknown_error', 'code': 'invalid_request_error'}}` 时，是当前 active 模型的 provider 账户余额耗尽，**非代码可修**，派青龙无效。

- **诊断**：jobs.json 中 `id=4ea7577b-fdc6-4592-9a13-91c6a80fbdcc` 的 `last_error` 含 `Insufficient Balance` / `402` / `invalid_request_error`；当前 watcher 跑通说明已切换到有余额的 fallback 模型或余额已恢复。
- **dedup**：`consecutive_failures=1`（单次），未到 suspend 阈值，**不派青龙、不派朱雀**，等下次 6h 窗口观察；若下轮再次 402 连续 ≥3 次才升级主公确认 provider 充值策略。
- **与 LLM provider 级联失败的区别**：provider 级联失败是**某个 job** 用的多模型流水线（主模型空 + 降级 401），本模式是**watcher 自己**用的 active 模型 402；前者升级朱雀查 credential，后者只能等主公充值或切换 fallback。
- **实战**：2026-06-19 12:00 巡检命中 `4ea7577b` 自指——06:00 报 402（balance 耗尽），12:00 watcher（本轮）用 fallback 模型成功跑通，next_run_at=2026-06-19 18:00 验证。

## 单 job rc=-9 SIGKILL = macOS jetsam 杀进程，可参照 huben 三点加固模板跨 job 移植（高频 bug class）

症状：`jobs.json` `last_error` 含 `Script exited with code -9` 或 `output=(empty)` + `logs/cron/no_agent/<job-id>_<stamp>.log` 0 字节 + 业务子任务日志多个 `returncode=-9`，但**同窗口其他 job 正常**。根因：macOS `kern.memorystatus_vm_pressure_level>=4` 时 jetsam 主动 SIGKILL，wrapper 在 write flush 之前被杀。

**关键差异**：与下方「空日志窗口」reference（多 job 系统级压力、不派工）不同——本模式是**单 job 命中 + 共享可移植根因**，必须派青龙；不派会让同根因持续炸到下一个 SIGKILL 窗口。

修复模式（commit 306514ea 的 huben 三点加固，可直接移植）：
1. preflight `sysctl -n kern.memorystatus_vm_pressure_level`：`>=4` 跳过 + `>=3` soft-degrade（按业务调整降级参数）
2. early echo 到 run_log 留痕
3. SIGKILL 诊断：rc=-9/137 时记录 mem_pressure + 业务日志 tail
4. 幂等重试 1 次（forward 类靠 mark，compile 类靠 `--resume <run_id>`）

**跨 job 移植 dedup**：当 wrapper A 已落地此类 fix、wrapper B 出现同症状时，Brief 应**显式引用 A 的 commit hash** 作为模板，避免青龙重造轮子。完整诊断流程、跨 job 移植模板、soft-degrade 参数映射、实战示例（2026-06-18 Wiki 05:20 → huben 移植）见 `references/cron-sigkill-mem-pressure-fix-pattern.md`。

## no_agent 嵌套子进程超时（高频 bug class）

cron 报 `last_error="Script timed out after Xs"` 但 `logs/cron/no_agent/<job>_<stamp>.log` 内容显示 `HERMES_CRON_EXIT rc=0` + 业务成功 JSON → **几乎确定是 `subprocess.run` 不杀进程组的孤儿 pgrp**（wrapper 死，zsh/Python 持 fd 续写 run_log）。这是 hermes-agent 上游设计缺陷，影响任何含嵌套子进程的 no_agent 任务。

- 诊断：BSD `stat -f "%SB" "%Sm"` 对比 run_log 的 birth vs mtime；若 mtime ≫ birth 即 orphan pgrp 续写。
- 派工：**先朱雀出方案 + 同步派青龙 fire-fight 调高 timeout**（双轨）；结构根治需改 `~/hermes-agent/cron/scheduler.py`（start_new_session + killpg）并给 NousResearch 提 PR。
- 完整诊断流程、修复双轨、env 陷阱（`FORWARD_DRAIN_ALL=1` 是 no-op）、派工分类详见 `references/cron-no_agent-subprocess-orphan-pgrp.md`。

## health check 把 fallback 不可用判为硬红线（exit 78 类）

cron 报 `last_error="Script exited with code 78"` (EX_CONFIG)，且 stderr 含 `[xxx_health_check] FAILED — N issue(s): - <某检查项>` —— **先怀疑红线过严而非该项本身**。判定准则：业务脚本内 grep `primary` / `fallback` / `HTTP API` 注释；若检查项对应能力是 fallback / 降级路径（如 CDP、浏览器、legacy、可选 external tool）而非主路径唯一依赖，把该项从 `errors+=` 降级为 `printf '%s\n' "WARN: ..." >&2` 软警告。保留 `HUBEN_SKIP_*` 类 env opt-out 兼容口。

- 派工：L2 → 青龙直派修复；典型 fix diff = 单文件 5-10 行（删除 `errors+=(...)`、加 `printf` + 注释）。小改动小风险。
- 跨 profile 副本同步：`~/.hermes/profiles/<x>/skills/...` 的 dev 副本常含同一脚本（如 `run_forward_zsjx.sh`），其路径/venv/模型可能与默认不同（`workspace/` vs `skills/`、`.venv/bin/python` vs `venvs/hermes-runtime/bin/python`、`openclaw-smallcode-qwen36-27b-mtp` vs `qwen27b`），**只动注释**，不动行为差异字段。
- 跨 profile patch 需 `cross_profile=true` 显式开启 soft guard 绕过；`profiles/**` 在 `.gitignore:44` gitignored，跨 profile 编辑不会被 git 跟踪。
- review_gate 处理：预存 uncommitted 改动在场时，用 `CODEX_REVIEW_PATHS="<本次改动文件>"` 精确 scope review + auto-commit，避免误把别人未提交修改一起 commit。
- **共因多 job 时合并派工**（`run_tushare_group.sh` 是 `f3287833` + `tushare-ths-member-weekly` 共用脚本，根因在 line 187 时只修一次即同时根治）。

## unified-upgrader registry.yaml `smoke_cmd` 字段被当 shell 命令执行（高频 bug class — 2026-06-20 新增）

症状：cron `last_error` 含 `Script exited with code 2` + stderr 多行 `/bin/sh: <word>: command not found`（典型：`plugin`、`active`、`paths`、`exist`），且 jobs.json `last_error` 含 `rc=127`。unified-upgrader 这类基于 registry.yaml 驱动 cli 的 cron 任务，wrapper 跑 `python3 skills/<x>/cli.py run --all` 时调用 `run_smoke()` → `run_cmd(smoke_cmd, timeout=30)` 把 `smoke_cmd` 字段当 shell 命令直接执行。

根因：registry.yaml 某个组件的 `smoke_cmd: "<english phrase>"` 字段值是**描述性英文短语**而不是合法 shell 命令。典型如：

```yaml
- name: understand-anything-candidate
  smoke_cmd: "plugin paths exist; active not switched"   # BUG：注释文字
```

`cli.py` `run_smoke()` 不区分"真命令" vs "描述文字" → `run_cmd("plugin paths exist; active not switched", timeout=30)` → shell 用 `;` 拆分为多个命令 `plugin` / `paths` / `active` / `exist` → 全部 rc=127。

**次生伤害**（2026-06-20 命中）：unified-upgrader cli 在 smoke 失败时把整个 batch rollback → 已成功更新的 npm 组件（smallcode v1.6.0 / codegraph 1.0.1 / opencode 1.17.8 / claude-code 2.1.183）被一并回滚 → 整个 cron job 报 rc=2。即使 `understand-anything-candidate` 是唯一 smoke 失败组件，rollback 范围会扩大。

诊断两步：
1. `last_error` 含 `rc=127` + 多个 `<word>: command not found` 模式 → 命中本陷阱
2. 找 `scripts/cron/<job>.sh` 调用 `python3 skills/<x>/cli.py`，跳到 `cli.py:run_smoke()` 的 `run_cmd(smoke_cmd)`，对照 `skills/<x>/registry.yaml` 每个组件的 `smoke_cmd` 字段；必须是合法 shell 命令（如 `<tool> --version`、`test -d <path>`），不能是英文短语 <!-- REPLACED by ~/.hermes/scripts/review_gate.sh -->

修复模式：
- 把 `smoke_cmd` 改成等价的可执行命令，例如：
  ```yaml
  smoke_cmd: 'test -d ~/.understand-anything/candidate/repo/.git && [ "$(git -C ~/.understand-anything/candidate/repo rev-parse HEAD)" = "$(git -C ~/.understand-anything/candidate/repo rev-parse origin/HEAD)" ]'
  ```
- 或最小合规：cli.py 已有短路 `if not smoke_cmd or smoke_cmd in ("n/a", ""): return True, "no smoke test defined"`，把无效描述改成 `"n/a"`（跳过 smoke test）也行
- 不要把"被影响的 4 个 npm 组件 rollback"算作根因；根因只在 `understand-anything-candidate.smoke_cmd`

预防：
- 新组件加 registry 时，smoke_cmd 必须能直接 `bash -c "<smoke_cmd>"` 跑通才提交
- 加 yaml lint 校验：`smoke_cmd: "<english phrase>"` 整行报错 "smoke_cmd must be a valid shell command or 'n/a'"
- 跨组件批量扫描命令：
  ```bash
  for f in skills/*/registry.yaml; do
    rg 'smoke_cmd:\s*"[^"]*[a-z]{4,}\s+[a-z]{4,}[^"]*"' "$f"
  done
  ```

实战（2026-06-20 12:00 巡检）：
- 命中 `unified-upgrader-weekly` rc=2 → 已派青龙修复（PID 56516，session proc_48f1338b2bad）
- 完整诊断 + 字节级取证 + 修复模板 + batch rollback 副作用分析详见 `references/cron-unified-upgrader-malformed-smoke-cmd.md`

## 静默空输出模式：exit_code=0, errors=[] 但没干活（高频盲点）

`last_status=ok`、`exit_code=0`、output 显示 `Status: silent (empty output)` 时，**不一定是正常状态**。脚本可能成功启动、健康检查通过、API 返回正常，但 `queued: 0, forwarded: 0` 持续多轮——**静默退化型故障**。

**诊断三步**：
1. 检查 output 文件大小（正常 ~KB 级，静默空 ~166 bytes 恒定）
2. 读 run_log 提取业务 JSON，对比 `queued`/`forwarded`/`total_posts_today` 时间序列
3. 关键是 `total_posts_today` 是否持续卡在同一个值（卡住 = 源端未被消费）

**根因三分类**：A = 源端真无新帖（正常静默）、B = 拉取环节静默失败（需修复）、C = 游标/状态文件异常前移。

无法区分 A/B 时 → L4 派朱雀研究（root cause 不明确 + 连续 N≥5 轮的概率递减）。

完整诊断链、JSON 字段解读、时间序列对比表、手动诊断命令、派工判定矩阵详见 `references/cron-silent-empty-output.md`。

### 子型 D：路径迁移静默退化（candidates=0, skipped=true）——2026-07-03 新增

`exit_code=0`、但管道脚本报告 `candidates=0`、所有 agent `skipped=true`、`raw_files=0`。
与 API 级空输出（子型 A/B/C）不同——根因是**文件系统级硬编码路径过期**。

**诊断三要素**：
1. 日志全局 `sessions dir not found: ~/.hermes/agents/{agent}/sessions`（无任何 agent 成功）
2. `ls ~/.hermes/agents/` → `No such file or directory`（旧路径整体消失）
3. 新 session 数据在 `~/.hermes/sessions/sessions.json` + `~/.hermes/profiles/<role>/sessions/` 正常运转

**与 API 级空输出的区别**：
| 维度 | API 级（子型 A/B/C） | 路径级（子型 D） |
|---|---|---|
| 日志模式 | `queued=0, forwarded=0, errors=[]` | `skipped=true, sessions dir not found, candidates=0` |
| elapsed | 秒回（~0s） | 秒回（~0s） |
| 复现性 | 100%（每轮命中） | 100%（目录不存在则永不复现其他结果） |
| 根因 | 上游 API/游标 | 硬编码路径过期 |
| 修复 | API 适配 / 游标修复 | 更新脚本中硬编码路径 |
| 派工 | L4 朱雀（A/B 难区分时） | L2 青龙直派（根因明确） |

完整诊断链、脚本分析、修复方案详见 `references/cron-silent-path-migration-degradation.md`。

## 已知预期 error

`8ab3eccd-36a3-4099-a0b6-f1c702e31039`（自动进化任务 dispatcher）在多 phase 都可能因阻断条件报 `last_status=error` + `Script exited with code 1` + `Outcome: BLOCKED`。**所有 BLOCKED 子型都是预期行为**——dispatcher 主动检测到阻断条件后写 wiki record + brief + exit 1，**非运行时错误**。

### 子型 A：`final_blocked`（baihu 输出无可执行证据）

- stderr 末 `status: final_blocked` + stdout 含 `BLOCKED`
- 错误含 `No commit reason: unrecognized baihu output, no execution evidence`
- 根因：dispatcher 检测白虎(baihu)执行结果后发现无 fresh traces / 无 commit / 无执行证据，判定"无变化日，无需执行"
- heal_state `consecutive_failures=0`（不是真正的连续失败）

### 子型 B：`prewarm_failed`（本地 27B 服务不可用）

- stderr 末 `status: prewarm_failed` + stdout 含 `BLOCKED`
- 错误含 `No commit reason: 27B pre-warm failed after 3 tries` / `No commit reason: 27B pre-warm failed after 3 tries, aborting`
- `status.json` `phase=prewarm_failed`（不是 `final_blocked`）
- 根因：dispatcher `prewarm_27b()` 对 `http://127.0.0.1:18085/health` curl 3 次重试均失败 → 本地 ollama qwen27b 服务不可用，dispatcher 主动 BLOCKED 在 baihu 启动前
- heal_state `consecutive_failures=1`（单次失败，非升级）
- **非代码 bug**：dispatcher 正确检测到服务层不可用并 graceful BLOCKED；修 dispatcher parse 逻辑无法根治（不在 parse 层）

### dedup 规则（通用）

两个子型都满足：

- `last_error` 含 `BLOCKED` + `Outcome: BLOCKED` + 对应子型关键词（`final_blocked` 或 `prewarm_failed`）→ 直接跳过
- **不派青龙、不派朱雀、不在异常表中列出**
- 仅在自愈状态汇总中一笔带过"预期 BLOCKED + 子型"
- 子型 B 需在汇总中标注"27B 服务不可用"——便于主公判断是否需重启 ollama / 调整 keep_alive

### 子型 C：`scheduler_sigterm`（调度器超时 SIGTERM — 2026-06-24 新增）

- `last_error` 含 `Script exited with code -15` + stderr 含 `status: baihu_spawned`（prewarm 成功 + baihu 已启动）
- **不**含 `BLOCKED` / `Outcome: BLOCKED`（区别于子型 A/B）
- 根因：dispatcher 成功 prewarm + spawn baihu，但 baihu 执行时间超过 `payload.timeoutSeconds`（默认 3600s），调度器 SIGTERM 杀掉父 launcher 进程
- 次生风险：baihu 子进程成为 orphan（SIGTERM 杀的是 launcher bash 进程，不是 `hermes --profile baihu` 子进程），需检查是否有 stale PID / orphan hermes 进程占用资源

**dedup 规则**：
- 单次 SIGTERM + `consecutive_failures < 2` → 不派工，等下次窗口（baihu 任务可能因当日工作量大 / LLM 响应慢导致超时，属瞬态）
- 同一 job 连续 ≥2 次 SIGTERM → 检查 `payload.timeoutSeconds` 是否需要调高，或 baihu profile 的 LLM 是否有卡住 / 死循环问题，考虑升级青龙调 timeout

**与子型 A/B 的判别要点**：

| 维度 | 子型 A (final_blocked) | 子型 B (prewarm_failed) | 子型 C (scheduler_sigterm) |
|---|---|---|---|
| exit code | 1 | 1 | **-15** |
| stderr 末 | `status: final_blocked` | `status: prewarm_failed` | `status: baihu_spawned`（无后续） |
| stdout | `BLOCKED` | `BLOCKED` | 无 `BLOCKED` |
| 根因 | baihu 无执行证据 | 27B 不可用 | 调度器超时杀进程 |
| 派工 | 不派 | cf≥2 升级朱雀 | 连续≥2 检查 timeout |

### 复合子型（同日 B+C）+ total_heals 饱和信号

同一 job 同一天可先后命中不同子型（典型：05:00 命中子型 B prewarm_failed + 08:22 命中子型 C scheduler_sigterm）。各子型**独立判定** dedup 规则，不互相升级。

**`total_heals ≥ 5` 饱和信号**（关键新增）：当 heal_state `total_heals >= 5` 且**全部 heal_attempt 的 error_type 均为 `unknown_failure` 或 `core_failure`（非代码定位型）**，说明：
- 自愈组件已尝试 5+ 次修复但无法定位可修复的代码 bug
- 根因是**基础设施瞬态**（Ollama 启动时序 / 调度器 timeout / LLM 响应延迟）
- 派青龙/朱雀**无效**——代码层已无新 fix 可做

**饱和后的行为**：
- **不派工、不在异常表列出**（与单次子型 B/C 的 dedup 一致）
- 报告中标注：`total_heals=5 根因是基础设施（Ollama/timeout），非代码 bug`
- **cf 仍正常递增/重置**——饱和信号只影响"是否派工"，不影响 cf 计数和朱雀升级阈值
- 当 cf 持续增长（≥3）**即使 total_heals 已饱和**，仍需升级主公确认是否调整 schedule / timeout / model 或暂停 job

### 子型 B 升级朱雀触发条件

- `consecutive_failures ≥ 2`（连续 2 天 `prewarm_failed`，cf=1 升级 cf=2）→ 升级朱雀查 ollama 服务 / keep_alive 配置 / 端口 18085 健康状态
- 同一 6h 周期内出现两次 `prewarm_failed`（罕见，说明 27B 频繁掉）→ 主公确认是否需把 cron 从 27B 切换到 cloud provider 兜底
- 子型 A 反复出现且不是"无变化日"语义 → 升级朱雀查 dispatcher parse 逻辑（极少数 case）

### 实战（2026-06-24 06:00 巡检）

- 命中 `8ab3eccd` 子型 B（**首次记录**，子型 A 2026-06-22 12:03 已记录）
- stderr 末 `status: prewarm_failed` + `27B pre-warm failed after 3 tries, aborting`
- `status.json phase=prewarm_failed`（关键判别字段），`baihu_exit=0`（dispatcher BLOCKED 在 baihu 启动前）
- heal_state `cf=1` + `suspended=false` + `last_heal_time=2026-06-11`（无近期尝试）
- next_run 2026-06-25 05:00，cf=2 升级阈值未到 → dedup 命中
- 同期 `97ed15dc` 命中 LLM 瞬时超时 retry P2（独立事件），`43695f51dda8` 命中 wrapper bridge script 字段 fix 已自愈 dedup

### 实战（2026-06-25 06:00 巡检）— 复合 B+C + total_heals 饱和

- 命中 `8ab3eccd` **复合子型**：昨日 05:01 子型 B（prewarm_failed）+ 08:22 子型 C（SIGTERM -15，baihu_spawned 后 62s 被杀）
- heal_state `total_heals=5`（历史 5 次修复尝试全部 unknown_failure/core_failure）+ `consecutive_failures=1`（单次）
- **判定**：饱和信号命中 + 各子型 cf 未达升级阈值 → 不派工，报告标注基础设施根因
- 旁证：Ollama 当前运行正常（`ollama list` qwen27b 存在），05:00 时 Ollama 可能未启动 / keep_alive 过期 → 瞬态

## 派青龙修 jobs.json 的跨 profile 陷阱（高频坑）

`cron/jobs.json` 属于 default profile。当 watcher 派青龙(qinglong)去编辑它时，青龙 profile 下的 `patch` 工具会触发 cross-profile soft guard 警告：`Cross-profile write blocked by soft guard: ... belongs to Hermes profile 'default'`。

**关键认知**：soft guard 警告**不一定代表编辑失败**——青龙报告 `DONE` + `⚠️ File-mutation verifier: 1 file(s) were NOT modified`，但文件可能**实际已被修改**（实测 2026-06-26 `157fb69cb39c` 修复时命中此坑：青龙报两个警告，但 `python3 -c "import json; ..."` 确认字段已改）。

**应对**：青龙派工返回后，watcher **必须独立验证** jobs.json 字段，不能只看青龙 self-report：
```bash
python3 -c "import json; d=json.load(open('cron/jobs.json')); [print(j['id'], repr(j['script'])) for j in d['jobs'] if j['id']=='<target-id>']"
```
- 验证通过 → dedup，等下次窗口
- 验证未通过 → 说明 soft guard 确实阻断了 → 考虑：(a) watcher 直接 patch（本 agent 在 default context 下可以），(b) 写 brief 到 `cron/output/cron-heal-watcher/brief_*.md` 让主公手动改

**预防**：派青龙修 jobs.json 时在 Brief 中加 `cross_profile=true`（但此 flag 对 `hermes --profile qinglong --cli` 子 agent 的 `patch` 工具不一定生效）。更可靠的做法是在 Brief 中要求青龙**输出修改前后的字段值**，watcher 独立比对。

## 必读证据

```bash
cat /Users/loyuruan/.hermes/cron/jobs.json          # ← live 状态，runner 每次 run 写回
ls -la /Users/loyuruan/.hermes/cron/output/<job-id>/
```

`state/cron_health.json`、`state/cron_heal_state.json` **已废弃**（2026-06-13 起）：watcher 重构为 agentTurn 后，旧的 programmatic heal 组件不再被任何 cron 调用，这两个文件自此永久停更。其 `stats`、`consecutive_failures`、`total_heals`、`expected_overdue` 等计数字段**全部不可信**——以 `jobs.json` 的 live 字段 + `git log` 的 fix commit 去重为准，不要读这两个文件做派工判断。

不要使用 `hermes cron runs`，当前 Hermes CLI 没有该子命令。

## 巡检项

### 1. 扫 `last_status="error"` 的 enabled job

```bash
rg '"last_status":\s*"error"' /Users/loyuruan/.hermes/cron/jobs.json
```

每个命中先做派工前去重检查，再决定是否派青龙。

### 2. 扫 `last_delivery_error` 非空

```bash
rg '"last_delivery_error":\s*"(?:[^"\\]|\\.)+"' /Users/loyuruan/.hermes/cron/jobs.json
```

投递层 best-effort 错误（微信 iLink rate limit、飞书 rate limit、30s 冷却等）不算真异常，不派工。只有认证、通道配置缺失或持续复现的投递问题才派青龙排查。

**飞书 `[99992402] field validation failed`**（2026-06-26 新增）：当 job 的 `deliver: "origin"` + `thread_id: "omt_..."` 投递错误卡片时，飞书 API 返回此错误。这是飞书 thread 对卡片消息的字段校验失败（thread 可能不支持卡片格式），非 cron 代码 bug。判定：`last_delivery_error` 含 `[99992402] field validation failed` + `last_status=error` 的**根因是 script 本身**（如 `script` 路径错误）时，修 script 字段即可，**不**派青龙修 delivery 配置。只有 `last_status=ok` 但 `last_delivery_error` 持续报 `[99992402]` 时才需调查 origin thread 配置。

### 3. 扫 enabled 但无 `last_run_at` 且无 output

如果 `next_run_at` 未到或 job 刚创建，这是正常排班（**Type C dedup：首次调度未到点**，不派工；典型如刚注册 6 天的 `unified-upgrader-weekly`，schedule `0 7 * * 6` 下次 = 注册后第一个周六 07:00，6h 巡检时 last_run_at=null 是正常的）。如果 `next_run_at` 已过期且无 output，说明 runner 可能未触发，需要派青龙排查。

**Type C 判别要点**：
- createdAtMs 与当前时间的差值 × schedule 频次 < 1 → 首次调度窗口未到（不派工）
- 旁证：jobs.json 字段完整（payload.kind=noAgentScript、script 存在）、脚本文件存在、heal_state 无对应条目（job 太新未被 heal 组件跟踪）
- 反例：job 注册已超过 2 个 schedule 周期但 last_run_at 仍 null → runner 漏触发，派青龙排查 runner

### 4. 报告自愈状态

报告已尝试的低风险 retry、连续失败次数、青龙修复状态、朱雀方案状态、review gate 结果和 commit hash。

### 5. 避免假阳性

对 crawl 类任务先按 schedule 判断是否应运行，跳过周末/未到触发窗口造成的假阳性。

### 6. 语义搜索排序陷阱：不要用 gbrain query 查"最近写入"（高频假阳性根源）

Rainevo 健康检查中，使用 `gbrain query --query "hermes-session crystallization" --limit N` 查最近写入日期是**错误做法**。语义搜索按相关性排序，不按日期排序，top-N 会被旧页面占据，新页面排到后面看不见。

**正确做法**：用 `gbrain list --type <type>` 按日期排序，第一行就是最新写入。

全量诊断 + 根因 + 纠正命令见 `references/rainevo-memory-provider-health-check.md` 的「⚠️ 重要：排序陷阱」。**这是设计级别的盲点**，任何 cron 检查涉及"时间序列指标"时都应注意——必须用按时间排序的查询，永远不要用语义搜索推断时态。

**实战（2026-07-03 巡检）**：命中 `d9ff8cf23b33` (rainevo-provider-full-check)——06:00 报 `latest=2026-06-24`。但 commit `77b8915e`（2026-06-29）已将检查 4 从 `gbrain query` 语义搜索**改为 `state.db` SQLite 直查**（`sessions WHERE ended_at IS NOT NULL ORDER BY ended_at DESC LIMIT 5`）。~12:00 watcher 误判为"需派青龙修语义搜索"，实际根因已不存在。

**~18:00 后续验证**：`bash rainevo-provider-full-check.sh` dry-run exit 0（静默成功）；state.db 最新 session 2026-07-03 00:28（06:00 时点前 5.5h，4 天阈值内应通过）；06:00 失败原因推测为 state.db SQLite 连接瞬态问题（WAL 未 checkpoint 或 python3 子进程静默失败导致 `latest_write` 保持空值走 `trend` 默认分支）。**判定**：瞬态故障，dry-run 通过，无需派工；next_run 2026-07-06（周一）。

**教训**：看到 `latest=2026-06-24` 错误消息时，**先读当前脚本确认检查逻辑是否仍是 gbrain query**——wrapper 可能已被重构（如 77b8915e 转换为 state.db），错误消息可能是 stale 上次运行残留而非当前代码路径的产物。`last_error` 是运行快照字符串，不会因代码更新自动清零（见 dedup 判定第 7 条）。

### state.db 空表（零表结构）——post-migration/rebuild 后的瞬时态（2026-07-03 新增）

commit `77b8915e` 将检查改为 `state.db` SQLite 直查后，脚本期望 `sessions` 表存在。但 **`state.db` 可能为空**（`Tables: []`），典型于 gbrain rebuild / 数据库迁移 / 清理后。此时 SQLite 查询 `SELECT FROM sessions` 直接报 `OperationalError: no such table`，Python 子进程静默失败，`latest_write` 保持空值走 `trend` 默认分支 → 报 `latest=YYYY-MM-DD`（stale 日期）。

**与已记录的 state.db 瞬态（WAL 未 checkpoint / 连接失败）的区别**：
| 维度 | SQLite 连接瞬态 | state.db 空表 |
|---|---|---|
| 诊断 | `sqlite3 state.db "SELECT count(*) FROM sessions"` 正常返回 | `sqlite3 state.db ".tables"` 返回空 |
| 根因 | WAL 未 flush / 文件锁 / python3 子进程静默失败 | rebuild/migration/清空后表结构未重建 |
| 修复 | 等下次窗口自愈 | 需确认 gbrain rebuild 是否完成 + sessions 表是否需手动重建 |
| 派工 | 不派工（瞬态） | 单次 + 修复 pipeline commit 已落地 → 不派工；连续 ≥2 → 升级青龙查 gbrain rebuild 流程 |

**诊断命令**：
```bash
sqlite3 ~/.hermes/skills/rainevo/memory/state.db ".tables"
# 空 → 空表；有 sessions → 正常
```

**判定**：单次空表 + 同日有 pipeline restore commit（如 `bbaeb57b`）→ dedup，等下次窗口验证重建。连续 ≥2 次空表 → gbrain rebuild 未正确恢复表结构，升级青龙排查。

**实战（2026-07-03 巡检）**：`d9ff8cf23b33` 06:00 报 `latest=2026-06-24`；`state.db .tables` 返回 `Tables: []`（空）；但 11:35 `c961b5e0`（apply reviewed changes）和 09:19 `bbaeb57b`（restore pipeline）> last_error 06:00 → pipeline 修复已落地，下次 run 应重建表。dedup，next_run 2026-07-06。

### 7. 识别 no_agent 相对路径陷阱

症状：`exit_code=2`，error log 显示路径中重复 `scripts/cron/no_agent/`（例：`can't open file '.../scripts/cron/no_agent/scripts/crawlers/xxx.py'`）。

根因：cron no_agent runner 的 cwd 在 `scripts/cron/no_agent/`，脚本中的 `python3 scripts/crawlers/xxx.py` 相对路径解析错位。

修复：`cd "$HERMES_HOME" && python3 ...`。

补跑验证：手动执行 wrapper → exit 0 + log 输出 `{"ok": true, ...}`。

详见 `references/cron-no_agent-relative-path-pitfall.md`（症状/根因/修法/诊断清单/预防规则/批量扫描脚本，完整版）。

## 派工前去重检查

对每个候选异常必查：

```bash
# 1. 查 fix commit（含所有分支）
git -C /Users/loyuruan/.hermes log --all --oneline -10 -- <wrapper-script-path>
# 2. 如果 wrapper 调用了共享脚本（如 run_tushare_group.sh），也要查共享脚本的 log
git -C /Users/loyuruan/.hermes log --all --oneline -10 -- <shared-script-path>
# 3. 关键：验证 fix commit 时间 > last_error 时间（fix 必须 post-failure 才算"已修"）
# 从 jobs.json 提取 last_error 时间（如 2026-06-13 14:01:48）
git -C /Users/loyuruan/.hermes log --all --oneline --since="<last_error_iso>" -- <wrapper-or-shared-script-path>
# 4. 看最新 output 内容
ls -t /Users/loyuruan/.hermes/cron/output/<job-id>/*.md | head -1 | xargs cat
# 5. 看 working tree 是否相关
git -C /Users/loyuruan/.hermes status --short
```

### 禁用/归档 job 的历史 `last_status=error` 自动 dedup（2026-06-28 新增）

当 `last_status=error` 的 job 被禁用或归档（`enabled: False` 或 `state: archived`），其 `last_error` 是**最后一次运行的快照**，不是当前可复现的故障。禁用/归档后调度器不再触发运行，`last_status` 永远不会被自动覆写。

**诊断三步**：

```bash
# 1. 确认 job 被禁用或归档
python3 -c "
import json
d = json.load(open('cron/jobs.json'))
for j in d['jobs']:
    if j['id'] == '<target-id>':
        print('enabled:', j.get('enabled'))
        print('state:', j.get('state'))
        print('paused_at:', j.get('paused_at'))
        print('paused_reason:', j.get('paused_reason'))
"
```

```bash
# 2. 确认 next_run_at 是否已过时且不会触发（paused 后 scheduler 不调度）
python3 -c "
import json
d = json.load(open('cron/jobs.json'))
for j in d['jobs']:
    if j['id'] == '<target-id>':
        print('next_run_at:', j.get('next_run_at'))
        print('last_run_at:', j.get('last_run_at'))
"
# 如果 enabled=False, next_run_at 显示过去时间 → 正常：paused job 的 next_run 是冻结快照
```

```bash
# 3. 确认 paused_reason 是用户主动操作（非系统自动暂停）
# "归档" / "主公确认" / "手动停用" / "替换为 X" → intential
# 空/undefined → 可能系统自动暂停，仍需评估
```

**判定**：
- `enabled: False` + `paused_reason` 明确说明归档/停用意图 → **自动 dedup，不派工，不在异常表中列出**
- `enabled: False` + `paused_reason` 为空或系统自动 → 仍需按标准 dedup 规则评估（可能是 suspend 后遗忘）
- `enabled: True` + `state: archived`（罕见，歧义状态）→ 升级朱雀确认 job 是否应停用

**与低频调度滞留期的协同**：归档 job 的 `last_status=error` **不**受低频滞留期影响——因为归档 job 永远不会再运行，`last_status` 永不会覆写。报告措辞应标注"归档 job，历史错误"，避免下轮 watcher 再分析。

**实战（2026-06-28 09:00 巡检）**：命中 `aa0a51e3-39e9-4772-9cdc-a6d77441a163`（金斧头离峰补预处理）——`enabled: False`、`state: archived`、`paused_reason: "归档：金斧头离峰补预处理已于2026-06-27由主公确认归档"、`paused_at: 2026-06-25T20:24`、last_error 为 2026-06-25 超时（14400s）。历史 error + 归档 + 无新派工需求 → 自动 dedup，不在异常表中列出。同类 job（如 enable=False 的测试/实验性 job）同理。若归档后同 fingerprint 再现（如误取消归档）→ 不适用本规则，按标准 dedup 评估。

### 低频调度 dedup：weekly/monthly job 的 `last_status` 跨多轮 watcher 周期滞留

当 job 调度频率为 weekly（如 `0 9 * * 6`）或更低时，失败后 `last_status=error` 会**持续多个 watcher 周期**直到下次 run 覆写。6h watcher 间隔下，一个周六失败的 weekly job 会在接下来 7 天内被 **28 个 watcher 周期**反复看到同一个 `last_status=error`，每次都可能触发冗余分析。

**dedup 增强**（在标准 dedup 四件套之上）：

1. `schedule.expr` 含 `* * 6`（仅周六）/ `* * 0`（仅周日）/ `1 * *`（仅每月 1 号）等低频模式 → 识别为低频 job
2. `next_run_at` 距当前 > 24h → 在报告中**显式标注滞留期**：`"此 error 将持续至 <next_run>（约 N 天），期间所有 watcher 周期均会看到同一 last_status=error"`
3. fix commit 已落地 + next_run > 24h → dedup 判定与高频 job 一致，但报告措辞必须包含滞留期说明，否则下轮 watcher 可能重复分析
4. **无 fix commit** + next_run > 24h → 仍可派工（青龙修复 + 等下次自然窗口验证），但在 Brief 中加 `"验证窗口为 <next_run>（N 天后），不要在 fix commit 后主动触发 dry-run"`

**与标准 dedup 的区别**：高频 job 的 dedup 靠 `next_run 未到`（通常 2-24h 内即可验证），低频 job 需要额外的**滞留期声明**防止下轮 watcher 重复劳动。

**实战（2026-06-28 06:00 巡检）**：命中 `wiki-daily-info-essay-retention-cleanup-saturday`（`0 9 * * 6`）——2026-06-27 09:00 失败，fix commit `38fdfd16`（09:40）post-failure，next_run=2026-07-04（7 天后）。判定：dedup + 滞留期声明（7 天），不派工。

### fix commit 时间必须 post-failure（dedup 的隐藏前提）

`--all` 会列出历史所有 `fix(self-heal)` commit，但**不能**只看 commit message 关键字就判定"已修"。必须验证 fix commit 时间 > `jobs.json` 中 `last_error` 时间，否则会把"过去某次同类问题的修复"误判为"本次失败已修复"。

- **OK**：fix commit 2026-06-18 11:31，failure 2026-06-18 11:01 → fix post-failure，dedup 命中
- **NOT OK**：fix commit 2026-06-15，failure 2026-06-18 → fix 是历史同类问题修复，**不一定**能根治本次新错误 → 不能 dedup，按实际错误重新评估

判定（按优先级）：

1. 共享脚本已 `fix(tushare)/fix(self-heal)` commit + commit 时间 > last_error + `suspended=false` + 未到下次窗口 → 写"等下次调度窗口验证"
2. wrapper 已 `fix(self-heal)` commit + 同上 → 等验证
3. 无针对性 commit + 单次失败 + 未到下次窗口 + 无高后果风险 → 等下次窗口（不派工）
4. 无针对性 commit + 涉及 provider/凭证/高后果 → 升级朱雀研究，不要盲修
5. 共享脚本只修了**根因类**（如 UTF-8 byte-drop）但未对应当前 job 错误（venv/超时/LLM 鉴权）→ 不算"已修"，按实际错误判定
6. fix commit 时间 < last_error 时间（历史同类修复）→ 不算"已修本次"，按实际错误重新评估，可能仍需派工
7. **jobs.json `last_status=error` 是历史持久化字符串（非实时状态）**：runner 只在每次 run 完成时覆写 `last_status` + `last_error`，不会因手动修配置/脚本而自动清零。典型如 `skill-index-weekly`（2026-06-23 修复 script path 后），`last_status` 仍显示 `error`、`last_error` 仍含旧路径——这是 pre-fix 运行的历史快照，不是当前可复现的 error。**判定**：确认根因已修 + dry-run exit 0 + next_run 未到 → dedup，等下次调度窗口验证 runner 写回 `last_status=ok` 自动覆写。

`cron/jobs.json` 被 delivery/runner 写入运行态时间导致 `M cron/jobs.json`，本身不算异常。

- `state/cron_heal_state.json` 自 2026-06-13 起废弃，**不**作为派工判断依据；但其 `consecutive_failures` / `suspended` 字段对 dedup 仍可作辅助确认（如看到 `suspended=true` 直接确认 wrapper 已停用）。
- **⚠️ `cron_heal_state.json` 双段结构 gotcha**：文件有两个顶级键 `crontab_jobs`（旧 OpenClaw 系统级 crontab，数据停在 2026-05-18）和 `jobs`（Hermes cron，相对较新）。`rg '"<job-id>":'` 会**先命中 `crontab_jobs` 段**（文件中在前），返回**完全过时的** `consecutive_failures=3, suspended=true`。必须向下滚动确认命中的是 `jobs` 段还是 `crontab_jobs` 段，或用 `rg -A30 '"<job-id>":'` 加大 context 区分。辅助确认**只用 `jobs` 段数据**，`crontab_jobs` 段的数据全部不可信。9 个 suspended crontab_jobs 条目全部是 2026-05 遗留（tushare-weekly、cleanup、crawl-02/03/04、daily-update），无需任何处理。

### 派工前检查并发 hermes 进程（2026-06-27 新增，高频避坑）

`hermes --profile qinglong --cli --yolo -z "<Brief>"` 可能 5 分钟以上零输出但进程存活（`ps` 可见、PID 存在）。典型原因：**主公或另一个 watcher/agent 已经 dispatch 了同一问题的调查**，并发会话占满 LLM 队列。

**强制检查步骤**（派工前必跑，在 git log 去重四件套之前）：

```bash
# 检查是否有 hermes 子进程在跑（尤其是同 profile 或同 topic）
ps aux | grep -E 'hermes.*qinglong|hermes.*zhuque|hermes.*baihu' | grep -v grep
```

**判定**：
- 发现**同 topic** 的 hermes 进程（如 zhuque 正在研究 refine 管道）→ **不重复派青龙**，在报告中标注"已有并发研究进程 PID=<pid>，等待其方案产出"
- 发现**无关 topic** 的 hermes 进程 → 可能是 LLM 队列竞争导致延迟，可降级为落 Brief + 报告路径
- 无 hermes 子进程 → 正常派工

**实战（2026-06-27 00:04 巡检）**：准备派青龙修 refine-crawl-01/02 从未运行问题，但 `ps` 发现 PID 73410 的 zhuque 进程正在运行更广泛的 refine 管道根因研究（含 refine-01/02 调度问题）。若重复派青龙，两个进程会争抢同一问题，浪费资源且可能互相干扰。正确做法：kill 掉自己的青龙派工（已超时 5min 无输出），在报告中注明已有并发研究，不重复派工。

### Fix 在 gitignored 共享模块里 = dedup 通过但有回归风险（2026-06-23 新增 sub-pattern）

**新场景**：job 上次 run 失败，**但** root cause 在某个 gitignored 的共享 Python 模块（典型：`/Users/loyuruan/.hermes/paths.py`），该模块已被手动修复，无 commit、无 `git log` 痕迹。下次 run 大概率能验证通过，但**长期脆弱**——文件被 git clean / backup restore / 其它脚本 `rm -f` 后会回归，且 watcher 全程看不到任何信号。

**与已有 sub-pattern 的区别**：
- Type A 自愈 commit：fix 在 tracked 文件 + commit 落地 → git log 可见
- Type B jobs.json 经验性修正：fix 在 jobs.json 本身 + jobs.json 在 .gitignore → **本模式同性质**（fix 在 gitignored 文件）
- **本 sub-pattern 新增**：fix 在 gitignored 的**共享 Python/shell 模块**而非 jobs.json

**诊断三步**：

```bash
# 1. 找根因文件（从 last_error 提到的 import 路径反查）
rg '<broken_module_path>' /Users/loyuruan/.hermes/cron/output/<job-id>/<latest>.md

# 2. 检查该路径是否 gitignored
git -C /Users/loyuruan/.hermes check-ignore <path-to-fixed-file>
# 退出 0 = 已 gitignore；退出 1 = tracked

# 3. 验证 fix 在场（按 mtime / 字节级）
stat -f "%Sm %N" <path-to-fixed-file>
# mtime 在 last_error 时间之后 = fix 落地
```

**判定 + 报告**：
- gitignored + mtime > last_error + 手动 dry-run exit 0 → dedup 命中，写"等待下次调度窗口验证"
- **必须**在报告"风险/未确认项"加一条："fix 在 gitignored 模块 `<path>`，未 commit；如需防回归建议主公确认是否把该路径加入 git tracked 或迁移到 tracked 模块"
- 不派工（fix 已在场），但要把这条作为"留给下轮 watcher 的 hook"

**为什么不在派工前去重里强调**：因为 `git log -- <fixed-file>` 看不到任何东西（被 gitignore 屏蔽），watcher 第一反应是"无 fix commit → 派青龙"；需要 git check-ignore 这一步把"无 commit 但有手动 fix"从"无 fix"中区分出来。

**实战（2026-06-23 12:00 巡检）**：命中 `e42b313e-4de9-4d19-b174-998ad474513b` rainevo-maintain——last_error 2026-06-23 10:07 `ModuleNotFoundError: skills.rainevo.core.paths`，根因在 `/Users/loyuruan/.hermes/paths.py` 第 3 行错 import；该文件 10:20 被手动改为 shim-only；`git check-ignore` 退出 0（gitignored）；`bash maintain.sh` 触发 stamp 跳过（exit 0，277s 前有最近成功 run）→ dedup 命中，next_run 12:07 验证。报告加风险条目。

全部 error job 命中 dedup（无派工动作）时，报告模板见 `references/dedup-no-dispatch-report-template.md`（异常表 + 逐 job post-failure 论证 + 最早验证窗口 + 升级朱雀触发条件）。

## 青龙修复 Brief

使用 `templates/qinglong-brief.md`。派工命令：

```bash
hermes --profile qinglong --cli --yolo -z "<Brief>"
```

Brief 必须包含问题对象、证据路径、错误摘要、任务边界、验收命令、review gate 要求和提交要求。要求青龙最小修复、fresh verification、执行 `~/.hermes/scripts/review_gate.sh`，gate 通过后 commit，message 使用 `fix(self-heal): ...`。

## 青龙失败后的朱雀研究 Brief

使用 `templates/zhuque-research-brief.md`。触发条件：

- 青龙返回 BLOCKED / DONE_WITH_CONCERNS / 失败。
- 青龙超时或没有回传可验证证据。
- review gate 失败且青龙未能修复。
- 青龙提交后同一 job 下轮仍因同类原因失败。

派工命令：

```bash
hermes --profile zhuque --cli --yolo -z "<Research Brief>"
```

朱雀只输出根因、修复方案、风险边界、待改文件/函数、验证设计和推荐执行 Brief，不执行落地。

## 朱雀方案后的青龙落地 Brief

把朱雀方案和原始证据合并成青龙 Brief，再派青龙：

```bash
hermes --profile qinglong --cli --yolo -z "<Brief with zhuque plan>"
```

要求青龙按方案落地，若方案不可执行，必须说明阻塞点并回传证据，不得擅自扩大范围。

## 输出规则

- 无异常时输出 **[SILENT]** 且仅此一行。
- 有异常时输出简短 Markdown：总体状态、异常表、证据、青龙修复状态、朱雀方案状态、review gate/commit 状态。
- 未能确认实际修复成功时，不要写"已修复"；写"已派青龙/等待青龙回传/已升级朱雀研究/等待方案落地/等待下轮验证/需确认"。

## LLM provider 级联失败：多模型流水线 cron 的独特行为

### 症状

cron 报 `exit_code=1`，最后一步 compile/map-reduce 失败，但**不是** no_agent 路径/编码/权限错误。详情日志末尾含：

```
xunfei/astron-code-latest failed: no choices in response: {"id":"cht...","choices":[{"index":0,"message":{"role":"assistant","content":"","}}]}
zai/glm-5-turbo failed: HTTP 401: {"error":{"code":"1000","message":"身份验证失败。"}}
[daily_info_compile] Final reduce failed: Final reduce LLM returned empty content
```

### 根因

LLM 任务编排 crontab（如 `daily_info_compile.py`）使用多模型负载调度。当**主模型返回空 content** 且 **降级目标 HTTP 401/403**，reduce 收到空输入 → 生成空 page → 审计拦截。

### 诊断链

```
日志尾部: "Final reduce failed: Final reduce LLM returned empty content"
          + 审计报告 blocking issues
          → 检查日志中是否有 "failed: no choices" 或 "HTTP Xxx"
```

**两步确认**：
1. 日志中有 LLM provider 显式失败（`no choices` / `HTTP 401` / `HTTP 429`）→ provider 级联
2. 日志中无 provider 失败，但 audit blocking issues → 原始数据污染，与 LLM 无关

### 处置

| 诊断 | 优先级 | 行动 |
|---|---|---|
| 主模型空 content + 降级模型 auth 失败 | P0 | 验证降级模型 credential（`HTTP 401`），确认是否有 provider 配置变更或 token 过期 |
| 主模型空 content + 降级模型正常 | P1 | 等下次窗口自愈，不派工 |
| 无 provider 失败 + audit blocking | P0 | 原始数据含被禁止的内容，需治理 raw 源或调整审计规则 |
| 单一 provider 抛 `TimeoutError` / `attempt N/4` | P2 | **不派工**——脚本内置 retry；下次窗口自愈即可 |

### LLM 瞬时超时 + 脚本内置 retry = 自愈常态（不要派工）

LLM 流水线脚本（如 `daily_info_daily_cron.py` 的 compile 步骤）常在调用 LLM 时使用**进程内 retry** 模式：捕获 `TimeoutError` / `ReadTimeout` → 等待 backoff → 重新调用 → 最多 4 次。日志特征：

```text
zai transient error (attempt 1/4): TimeoutError: The read operation timed out
zai transient error (attempt 2/4): TimeoutError: The read operation timed out
zai transient error (attempt 3/4): TimeoutError: The read operation timed out
[compile] final compile ok
```

**关键判定**：
- 日志含 `attempt N/M` 模式 + 单 provider 名（不是级联）→ 命中本模式
- **check 输出物是否已生成**：`ls <output_dir>/<expected-file>.md` 若存在且 mtime 在 last_error 之后 → 脚本在后续 retry 中成功了，crontab 报 error 只是"首次 attempt 失败 + crontab 写入错误快照"的时序产物
- `consecutive_failures=0`（heal_state 视角，**仅辅助**）也支持这是瞬时错误，不是结构性失败

**与硬级联失败的区别**：

| 维度 | 瞬时 timeout (attempt N/M) | 硬级联失败 |
|---|---|---|
| 日志模式 | 单一 provider 名 + 多次 retry 记录 | 多个 provider 名 + `HTTP 401/403` |
| 输出物 | **通常已生成**（mtime 早于 cron 失败时间） | 缺失 |
| 复现性 | 高度随机（依赖 provider 瞬时负载） | 稳定（credential 过期 / 配置变更） |
| 处置 | P2，不派工，等下次窗口 | P0，派青龙/朱雀 |

**实战（2026-06-23 12:00 巡检）**：命中 `68f17d30-5b09-471a-94bd-9087b67428e8` 每日信息汇总-08:45——last_error `zai transient error (attempt 1/4): TimeoutError`；但 `skills/rainevo/memory/macwiki/finance/每日信息汇总/2026-06-23.md` mtime 12:02（晚于 8:45 cron 失败），生成时间 11:55、compiled_at 12:02:35 → 脚本内置 retry 在后续 attempt 成功了；reports/`last_delivery_error=null`；consecutive_failures=0 → **不派工**；next_run_at 2026-06-24 08:45。

**实战（2026-07-03 ~12:00 巡检）**：同一 job `68f17d30` 再次命中 LLM 瞬态故障，但错误类型不同——`zai/glm-4.7 failed: local provider failed; falling back: RemoteDisconnected: Remote end closed connection without response`（TCP 断连，非超时）。compile step rc=0 成功；产出文件 `2026-07-02.md` 存在（184KB，mtime 21:21 > cron 失败时间 07:46）→ 脚本后续 attempt 成功。**判定与 `TimeoutError` 一致**：P2 不派工，等下次窗口。**注意**：`RemoteDisconnected` 是 TCP 层断连（provider 服务端主动断或网络瞬断），与 `TimeoutError`（读取超时）不同，但处置相同——两者都是 provider 瞬态故障，脚本内置 retry 通常可覆盖。诊断时 `last_error` 含 `RemoteDisconnected` + 产出文件存在 → 同模式。

**报告用词**：写"compile step LLM transient TimeoutError，retry 机制工作中" / "间歇性 LLM 瞬时超时，4 次重试后整体仍偶发失败；不属代码 bug" — 明确表达"已自愈"+"非代码可修"，避免主公误判为需要派工。

### 与常规 no_agent 失败的区别

| 维度 | no_agent 脚本 | LLM 流水线 |
|---|---|---|
| 错误类型 | 路径、编码、权限、mktemp | API auth、空响应、rate limit |
| 复现性 | 确定性（同代码同结果） | 非确定（依赖 provider 状态） |
| 修复 | 改 wrapper 脚本 | 查 credential / 等 provider 恢复 / 改审计规则 |

详见 `references/llm-provider-cascade.md`。

## AgentTurn stale stream kill → [Errno 32] Broken pipe（2026-06-30 实战：cron-heal-watcher）

cron-heal-watcher 自身报 `last_error: RuntimeError: [Errno 32] Broken pipe`，output 文件大小 6234 字节（= prompt 模板，无 agent 分析内容）。**这是 agentTurn job 失败的独特模式，与 no_agent 各类陷阱无关。**

**⚠️ 关键认知：这是一个移动靶心**——cron-heal-watcher 的 prompt 会随 MCP 工具/插件增加而持续膨胀。每次修好阈值后，context 大小会继续增长，可能再次逼近新阈值。**不能认为一次阈值调整就根治了**——需要每轮巡检注意 agent.log 中的 `context=~N tokens` 是否逼近当前阈值桶的上沿。

**先决认知：enabled_toolsets vs MCP 工具**（2026-07-01 实战发现）
- `enabled_toolsets` 只限制 Hermes **内置工具**（terminal/file/skills/delegation 等）
- **MCP 工具**由 cron scheduler 进程级加载（`discover_mcp_tools()`），与 per-job `enabled_toolsets` 无关
- 即使 `enabled_toolsets` 设到最简，MCP 工具（138+ 个定义）仍全量加载
- 这意味着 agentTurn cron job 的 prompt 大小主要由 MCP 工具定义决定，不受 per-job toolset 限制
- 诊断：`Job '<id>': N MCP tool(s) available` 日志行显示实际加载量

### 五次修正记录

| 轮次 | commit / 方法 | 时间 | context 当时值 | 改了什么 | 为什么不够 / 结论 |
|---|---|---|---|---|---|
| 1 | `141dda72b` | 06-30 13:12 | ~44k | 新增 40k→240s / 20k→210s 档位 | context 几小时后膨胀到 ~92k |
| 2 | `b8bdbdaa1` | 06-30 18:18 | ~92k | >80k→300s（原 >100k） | 40k→240s 档在 44k context 下实际未命中（旧 `.pyc` 缓存） |
| 3 | `d5c9d6aba` | 07-01 07:57 | ~44k | >40k→300s / >20k→270s / else→210s；所有分支都用 `max()` | `.pyc` 具有正确常量（210/270/300），但运行时仍显示 180s。**代码修正因 Python 缓存机制未生效** |
| 4 | `hermes config set` → config.yaml | 07-01 12:30+ | 无关 | 给 opencode-go/deepseek-v4-flash 配 `stale_timeout_seconds: 300` | 配置层持久化，绕过代码路径和 `.pyc` 缓存问题。**推荐为首选修复方案** |
| 5 | 精简 prompt + stale_timeout 300→600 + job timeout 900→1200 | 07-01 18:30+ | ~14.8k (enabled_toolsets 限制后) | prompt 3262→553 chars；stale_timeout 300→600s；job timeout 900→1200s | 300s stale_timeout 在 14.8k context 下仍不够（TTFB > 300s）；**精简 prompt 效果微弱，核心是 stale_timeout 翻倍。组合修复：Option A + 必要 timeout 补充** |

**关键转折（轮次 5 的发现）**：`enabled_toolsets: ["terminal","file","skills","delegation"]` 从 92k 降至 14.8k，但 138 MCP tools 仍被 cron scheduler 进程级加载（`discover_mcp_tools()` at line 1797 of `cron/scheduler.py` — 在所有 agentTurn job 创建前统一初始化）。MCP 工具定义占 prompt 主要部分，且无法 per-job 过滤。

**核心教训**：三个层级叠加问题：
1. **Hermes 内置工具** — `enabled_toolsets` 可控（已最简）
2. **MCP 服务器工具** — cron scheduler 进程级加载，无法 per-job 过滤（框架约束）
3. **LLM provider TTFB** — 即使 14.8k context，deepseek-v4-flash 首 chunk 仍需 >300s。**非 prompt 大小问题，是 provider 延迟瓶颈**

**核心教训**：不要依赖精确档位匹配——阈值缩放逻辑可能因 `.pyc` 缓存、代码路径差异等原因不生效。改为**配置层固定阈值**：在 config.yaml 中给具体模型设 `stale_timeout_seconds`。

```python
if _est_tokens > 80_000:    300.0    # 极端大 context
elif _est_tokens > 40_000:  300.0    # 大 context（~44k cron-heal-watcher 落此）
elif _est_tokens > 20_000:  270.0    # 中 context
else:                         210.0   # 小 context，也明显高于 base 180s
```

### `.pyc` 缓存陷阱（第 3→4 轮关键诊断发现）

当 `.py` 文件已更新正确的阈值逻辑但 agent.log 仍显示旧阈值时，**先查 `.pyc` 缓存**：

```bash
# 1. 比对 .pyc 与 .py 的时间戳（注意 macOS 文件系统 1 秒精度可能导致误判）
ls -la /path/to/hermes-agent/agent/__pycache__/chat_completion_helpers.cpython-311.pyc
ls -la /path/to/hermes-agent/agent/chat_completion_helpers.py
# 若 .py 更新时间 > .pyc，说明缓存已旧

# 2. 删除 .pyc 强制重新编译
rm -f /path/to/hermes-agent/agent/__pycache__/chat_completion_helpers*.pyc

# 3. 触发重新编译（import 一下即可）
python3 -c "import agent.chat_completion_helpers"
```

**关键诊断发现（2026-07-01 第 4 轮）**：即便 `.pyc` 与 `.py` 时间戳一致、且 `.pyc` 包含正确的编译后常量（如 `210.0`、`270.0`、`300.0`），运行时仍可能使用旧阈值。原因：
- `.pyc` 可能在 `.py` 修改前最后一次编译生成，时间戳恰好落在同一秒
- macOS APFS 的 `mtime` 精度问题导致 Python 的 `check_source` 机制误判为"缓存已是最新"
- `.pyc` 的 `mtime-based` 标志（`Flags: 0`）下，Python 只比较秒级时间戳，无法区分同秒内的先后顺序

**更可靠的判定方法**（不依赖时间戳比对）：
```python
# 直接反编译 .pyc 验证常量
import marshal, struct
with open('<pyc_path>', 'rb') as f:
    f.read(8)  # skip magic+flags (or magic+mtime+size)
    code = marshal.load(f)
def find_consts(code_obj):
    results = set()
    for const in code_obj.co_consts:
        if isinstance(const, float) and const in (180.0, 210.0, 240.0, 270.0, 300.0):
            results.add(const)
        if hasattr(const, 'co_code'):
            results.update(find_consts(const))
    return results
# 检查是否包含 210.0（新代码）而不含 240.0（旧代码）
```

**纯代码修正不可靠**：即使 `.pyc` 反编译确认常量正确，运行进程仍可能从内存中已有模块缓存加载旧值。**推荐方案**：改用 config.yaml `stale_timeout_seconds` 配置层设置，完全绕过代码路径（见下文「推荐修复方案：config.yaml stale_timeout_seconds」）。

**预防**：修改 `chat_completion_helpers.py` 的阈值逻辑后，**必须**主动删除对应的 `.pyc` 并重新编译，不能依赖 Python 自动检测。

### 推荐修复方案：config.yaml stale_timeout_seconds

**配置层覆盖是最可靠的修复方式**，完全绕过代码路径和 `.pyc` 缓存问题。这是当前（2026-07-01）为止的有效唯一方案。

**原理**：`agent/chat_completion_helpers.py` line 2507 调用 `get_provider_stale_timeout(agent.provider, agent.model)`，该函数从 config.yaml 读取 `providers.<provider>.models.<model>.stale_timeout_seconds`。若配置存在，`_stream_stale_timeout_base` 被设为该值，后续所有 `max(base, X)` 分支至少输出 base 值。

**修复命令**：
```bash
hermes config set providers.opencode-go.models.deepseek-v4-flash.stale_timeout_seconds 300
```

**验证**：
```bash
/Users/loyuruan/hermes-agent/venv/bin/python3 -c "
import sys; sys.path.insert(0, '/Users/loyuruan/hermes-agent')
from hermes_cli.timeouts import get_provider_stale_timeout
print(get_provider_stale_timeout('opencode-go', 'deepseek-v4-flash'))
"
# 应输出 300.0
```

**优势**：
- 持久化：随 config.yaml 存在，不受 git pull / update 覆盖
- 无需创建/删除 `.pyc`
- 可独立为每个 provider+model 设定不同阈值
- 不依赖 Python 模块缓存（但在 `load_config_readonly` 进程缓存中——见下文「⚠️ 致命陷阱」）

**⚠️ 致命陷阱：`load_config_readonly` 使用进程内缓存，配置变更需要重启 gateway 才能生效**

`hermes_cli/config.py` 的 `load_config_readonly()` 函数（line 5548）调用 `_load_config_impl(want_deepcopy=False)`，该函数**缓存已解析的 config dict 在进程内存中**。后续所有调用返回同一份缓存，不会重新读取磁盘上的 config.yaml。

Gateway 进程是 long-lived 的（通过 launchd `KeepAlive=true` 保活）。实测 gateway PID 76316 自 2026-06-28 18:08 以来连续运行超过 3 天未重启。因此：
- `.py` 文件更新 → ❌ 不生效（Python 模块缓存）
- `.pyc` 删除 → ❌ 不生效（进程不重新 import）
- `config.yaml` 写入 `stale_timeout_seconds` → ❌ **不生效**（`load_config_readonly` 进程缓存未刷新）

**三步验证**：
```bash
# 1. 确认 stale_timeout_seconds 已写入 config.yaml
grep stale_timeout_seconds ~/.hermes/config.yaml

# 2. 验证 get_provider_stale_timeout 返回正确值
/Users/loyuruan/hermes-agent/venv/bin/python3 -c "
import sys; sys.path.insert(0, '/Users/loyuruan/hermes-agent')
from hermes_cli.timeouts import get_provider_stale_timeout
print(get_provider_stale_timeout('opencode-go', 'deepseek-v4-flash'))
"

# 3. 检查 gateway 进程是否正在使用老配置
ps -o pid,lstart,etime -p $(pgrep -f 'hermes.*gateway run') 2>/dev/null
# 如果 uptime > 5min 且 config.yaml 的 mtime > gateway start time → 需要重启
```

**重启 gateway 使配置生效**（必须执行！）：
```bash
launchctl kickstart -k gui/501/ai.hermes.gateway
# 或
hermes gateway restart
```

重启后再次运行 step 2 确认返回值正确。然后等下次 cron 调度窗口或手动触发 `hermes cron run <job-id>` 验证。

**适用场景**：所有 agentTurn cron job 的 stale stream Broken pipe 优先用此方案。仅当问题属于代码逻辑 bug（非超时配置）时才改 `chat_completion_helpers.py`。

### 根因

Hermes Agent 内置 stale stream 检测器在 180s 未收到 LLM provider 的 chunk 时主动 kill TCP 连接，流读取线程随之报 Broken pipe。cron-heal-watcher 的 prompt 含 138 个 MCP tool（~44,724 tokens），opencode-go (deepseek-v4-flash) 首 chunk TTFB 有时 > 180s → 阈值缺口。

代码缩放逻辑缺口：
```
>100k → 300s
>50k  → 240s    ← 原阈值
other → 180s    ← 44,724 落此，不够
```

### 诊断特征

- `last_error` 含 `[Errno 32] Broken pipe`，output 文件≈6234 字节
- **agent.log 搜索** `Stream stale for 180s (threshold 180s)` + `context=~44,724 tokens` + `stale_stream_kill`
- 同时间段其他 agentTurn job 正常运行 → 不是全局 provider 故障
- 与 no_agent 陷阱的关键差异：无 `Script not found` / 无 `Script exited with code -9` / 无路径重复

### 修复

**两步修正（同一天，同一根因）：**

#### Step 1（commit `141dda72b`）— 降低阈值档位 + 新增中间档

改动 `agent/chat_completion_helpers.py` ~line 2525-2530，原 100k/50k/other 三档改为四档：

```python
# 修改前（缺口：~44k 落在 180s）:
if _est_tokens > 100_000:    300.0
elif _est_tokens > 50_000:   240.0
else:                         180.0       ← 44,724 落在这里

# 修改后:
if _est_tokens > 100_000:    300.0
elif _est_tokens > 40_000:   240.0       ← 44,724 落在这里 ✓
elif _est_tokens > 20_000:   210.0       ← 新中间档
else:                         180.0
```

#### Step 2（commit `b8bdbdaa1`）— 发现 prompt 已膨胀，继续降低 300s 档

同一文件、同一函数——仅数小时后 context 已从 44k 膨胀至 **~92k tokens**（MCP 工具增长），240s 仍不够：

```python
# 修改前（92k 落在 240s 档，不够）:
if _est_tokens > 100_000:    300.0    ← 92k 没达到
elif _est_tokens > 40_000:   240.0    ← 92k 落这里，不够

# 修改后:
if _est_tokens > 80_000:     300.0    ← 92k 落在这里 ✓
elif _est_tokens > 40_000:   240.0
elif _est_tokens > 20_000:   210.0
else:                         180.0
```

**教训：阈值档位应预留余量**。80k 阈值对 92k context 已无余量，下次膨胀到 100k+ 需再次调整。考虑进一步降为 60k→300s 或改用线性公式。

#### 可选环境变量方案

也可设 `HERMES_STREAM_STALE_TIMEOUT=240` 环境变量临时提 base（line 2511 已支持）
- 完整诊断/修复/验证细节见 `references/cron-agentturn-stale-stream-broken-pipe.md`

### 与 LLM provider 级联失败的区别

| 维度 | Stale stream kill | LLM provider 级联 |
|---|---|---|
| 日志 | `Stream stale for 180s` + `stale_stream_kill` | `HTTP 401/403` + `no choices` |
| 错误 | `[Errno 32] Broken pipe` | 空 content / auth 失败 |
| 复现性 | 大 context (40k+) 稳定复现 | 依赖 provider 瞬时负载 |
| 修复 | 改 stale timeout 阈值 | 查 credential / 等 provider 恢复 |

## 数据源时效性问题：合理使用 live 和 stale 数据

### 两个数据源

| 来源 | 更新时间 | 语义 | 适用场景 |
|---|---|---|---|
| `cron/jobs.json`、`hermes cron list` | cron runner 每次 run 后写回 | **live** — 当前状态 | 错误列表、next_run_at 排班、去重判断 |
| `cron/runtime.json`、`state/cron_heal_state.json`、`state/cron_health.json` | 上游 heal 组件记录 | **已废弃**（2026-06-13 起，见上方「必读证据」） | 仅历史考古，不做派工判断 |

### 典型陷阱

`cron_heal_state.json.stats.last_scan_time` 停在 `2026-06-13`（watcher 重构为 agentTurn 当日）→ heal 状态机已永久停更。其 `consecutive_failures`、`total_heals`、`suspended`、`expected_overdue` 全部不可信。**去重判断改用 `git log --all --oneline -- <wrapper>` 的 fix commit + `jobs.json` 的 `last_run_at`/`last_status` live 字段。**

### 作业指引

```bash
# ✅ live 状态（去重判断的唯一可信源）
hermes cron list
cat /Users/loyuruan/.hermes/cron/jobs.json
# └─ last_status / last_error / last_run_at / next_run_at — runner 写回，实时

# ❌ 已废弃 — 不要用于派工判断
cat /Users/loyuruan/.hermes/state/cron_heal_state.json
cat /Users/loyuruan/.hermes/state/cron_health.json
```

## Watcher 在 cron 上下文的行为约定

> 完整派工模式（terminal(background=true) + notify_on_complete + 启动验证 + 报告用语 + 实战）详见 `references/cron-heal-dispatch-pattern.md`。

cron 触发的 watcher 默认**不**直接 `hermes --profile <p> --cli --yolo -z <brief>` 派青龙，走"落 Brief + 报告"路径：

1. 把派工 Brief 写成 `~/.hermes/cron/output/cron-heal-watcher/brief_<job-id>_<topic>.md`（参考 `templates/qinglong-brief.md`）
2. 报告里写"待主公确认的派工建议"，指明 brief 路径
3. **不**直接 `terminal(background=true, ...)` 触发青龙——避免：
   - 同一 job 在下个 6h watcher 周期被重复派工（`cron_heal_state.json` 的 `consecutive_failures` 滞后于真实 commit，可能没更新）
   - notify 不可靠（参考 `hermes-routing-brain` Pitfall 46）导致主公看不到结果
   - watcher 自身 900s timeout 撞上青龙长任务
4. 角色描述说"派青龙"在 cron 上下文的具体实现 = 落 Brief + 报告，由主公或下一周期 watcher 走 `terminal background=true` 实际派

**例外**：watcher 在主公主动对话（main session）中被触发时，按角色描述直接 `hermes --profile qinglong --cli --yolo -z <brief>` 派工。

### cron prompt 强制派工时的 terminal(background=true) 模式

当 cron prompt 直接命令"首次修复派青龙(qinglong)执行"（**当前 prompt 的实际行为**，2026-06-18 起），即默认走派工路径而非落 Brief + 报告。派工时必须遵守以下运行时约束：

1. **绝对不要用 shell 级 background wrapper**（`nohup` / `disown` / `setsid` / 末尾 `&`）。Hermes runtime 会拒绝：`Foreground command uses shell-level background wrappers...`。改用 `terminal(background=true)`。
2. **`terminal(background=true)` 必须配 `notify_on_complete=true`**（bounded task 默认如此）。否则进程在 silent 模式下运行，watcher 收不到退出通知。
3. **派工命令是 `hermes --profile qinglong --cli --yolo -z "<Brief>"`**。Brief 必须用 `templates/qinglong-brief.md` 模板。
4. **去重先行**：派工前先按"派工前去重检查"四件套（git log + jobs.json + output md + git status）跑过，确认无 `fix(self-heal)` commit 才派。重复派工会让 watcher 在下个 6h 周期判定"已在自愈轮"误判待验证。
5. **观察派工后状态**：派完先 `sleep 2-3` 用 `ps -o pid,etime,command` 验证 hermes 子进程已启动，再写报告。若派工命令秒退（log 空 / PID 不在），降级为落 Brief + 报告。

**实战（2026-06-18 00:08 cron 巡检）**：
- 发现 `huben-forward-final` (rc=-9 SIGKILL，4 次连续失败) 和 `tushare-ths-member-weekly` (utf-8 decode byte 0xbc)
- 两个 job 的 `git log <wrapper>` 均无 `fix(self-heal)` commit → 满足派工条件
- 直接 `terminal(background=true, notify_on_complete=true)` 派工两个 hermes qinglong 会话
- `ps` 验证两个 hermes 子进程在跑，session_id `proc_68ec4cc21bbd` 和 `proc_1b84a2b3d8be`
- 报告写"已派青龙 / 等待青龙回传 / 等待下轮验证"，**不写**"已修复"

**与 Brief + 报告路径的取舍**：
- prompt 说"派青龙" → terminal(background=true) 直派
- prompt 说"落 Brief" / watcher 在 main session → 落 brief_*.md + 报告
- 关键看 prompt 是 cron 直接命令还是 main session 角色描述

## Python cleanup 脚本路径加倍陷阱（compiled_root / dirname 重复）

症状：`exit_code=1`，FATAL 日志含 `daily info directory not found: .../finance/每日信息汇总/每日信息汇总`（路径末尾重复一个目录名）。脚本本身 `COMPILED_ROOT` 定义正确（`.../finance/每日信息汇总`），但 Python 内联代码做了 `daily_dir = compiled_root / "每日信息汇总"`，Path 拼接后多了一层同名目录。

**诊断两步**：
1. `last_error` 含 `[FATAL] ... directory not found` + 路径末尾**重复**最后一级目录名 → 命中
2. 对比脚本中 `COMPILED_ROOT` 定义值与 Python `daily_dir = compiled_root / "xxx"` 的 `xxx`：若 `xxx` 等于 `COMPILED_ROOT` 的最后一级 → 路径加倍

**修复**：`daily_dir = compiled_root`（去掉 `/ "dirname"` 拼接，`COMPILED_ROOT` 本身就是目标目录）。

**验证**：`bash <wrapper> --dry-run` exit 0 + `compiled_root=...` / `daily_dir=...` 一致。

**实战（2026-06-28 10:04 巡检）**：命中 `wiki-daily-info-essay-retention-cleanup-saturday`（`0 9 * * 6`）——2026-06-27 09:00 失败，`daily_dir = compiled_root / "每日信息汇总"` 导致路径 `.../每日信息汇总/每日信息汇总`；fix commit `38fdfd16`（09:40）改为 `daily_dir = compiled_root`；手动 dry-run exit 0；next_run=2026-07-04（7 天低频滞留期）→ dedup。

**预防**：Python 内联清理脚本用 `Path(sys.argv[3])` 接收根目录时，`daily_dir` 直接等于 `compiled_root`，不要做 `/ "子目录名"` 拼接——除非确认子目录确实存在于根目录下（用 `ls` 先验证）。

## 外部爬虫/browser 依赖瞬态失败（exit_code=3, no_usable_data）——不派工

cron 报 `exit_code=3`，output JSON 含 `"ok": false, "no_usable_data": true, "causes": [{"source": "xiaohongshu", "stage": "search", "kind": "browser_bridge"}]`。这是外部数据源（小红书/雪球/微博等）的 browser bridge 或 API 瞬态失败，**非脚本 bug**。

**诊断特征**：
- `exit_code=3`（业务层定义，非 shell 标准）
- JSON output 含 `no_usable_data: true` + `causes` 数组指向具体外部 source
- `kind` 为 `browser_bridge` / `api_error` / `timeout` → 外部依赖

**处置**：
- **不派工**——外部数据源不可控，脚本内置 retry 不一定能覆盖
- 等下次调度窗口自愈（外部源通常几小时内恢复）
- `consecutive_failures` 连续 ≥3 且全部为同一外部 source → 考虑派青龙检查该 source 的 browser bridge 配置或降级为跳过该 source

**与 LLM 瞬时超时的区别**：LLM 超时是 provider 侧（retry 脚本可控），browser bridge 失败是外部网站侧（retry 无效）。

**实战（2026-06-28 10:04 巡检）**：命中 `retail-sentiment-a-share-1700`（A 股散户情绪爬虫-晚间，`0 17 * * *`）——2026-06-28 17:05 exit 3，xiaohongshu `browser_bridge` 搜索失败 → 不派工，等下次 17:00 窗口。

## 爬虫共享脚本执行权限丢失（`+x` 丢失）——跨调度通路不一致

cron job 显示 `HERMES_CRON_FAILED ... script is not executable: run_all.sh`，但其他爬虫 job 运行正常，且 retry 后自动成功。**只命中系统 crontab 通路**（直接 exec `run_all.sh`），不命中 no-agent 通路（通过 `zsh -lc` 读取文件内容）。

- 诊断：`ls -l <sh-path>` 显示 `-rw-r--r--`（无 x）→ 修复不 git commit（路径在 `.gitignore`）
- 自愈模式：1-2 调度周期内自动 `chmod +x` → `last_status` 变 `"ok"` → 不派工
- **`run_all_cron_launcher.sh` auto-repair 的 `set -euo pipefail` 交互 bug（2026-06-24 新增）**：launcher 的 auto-repair 块（lines 155-171）在检测到 `! -x "$SCRIPT"` 后会 `chmod +x "$SCRIPT" || true` 并尝试飞书告警，但 `set -euo pipefail` 导致脚本在 `HERMES_CRON_WARN` 之后、`HERMES_CRON_HEALED` 之前**提前退出**（exit 1），即使 `|| true` 已加在 chmod 和 curl 行。表现为日志只显示 WARN 不显示 HEALED、`duration_seconds=0`。但 `chmod +x` 通常已生效（下一次调度正常）。**判定**：`ls -la` 确认文件已恢复 `-rwx` → 不派工，等下轮验证；`ls -la` 仍无 x → 派青龙手动 `chmod +x`。
- 完整诊断流程、机制分析、mermaid 自愈时间线详见 `references/cron-crawl-script-permission-loss.md`。

## 编码错误字节级诊断（bash 3.2 + 中文标点）

看到 cron wrapper output md 报 `'utf-8' codec can't decode byte 0xbc/0xef/0xe6 ... invalid start byte` 时，**先查 macOS bash 版本**（`bash --version`），3.2.x 命中 0xEF 吞掉模式。诊断流程、字节级取证、修复模式与案例研究见 `references/cron-encoding-utf8-byte-drops.md`。**修复必须 dry-run 验证**——加花括号不一定根治，用 `python3 -c "open(log,'rb').read().decode('utf-8')"` 显式解码一次确认无 traceback。**共因多 job 时合并派工**（`run_tushare_group.sh` 是 `f3287833` + `tushare-ths-member-weekly` 共用脚本，根因在 line 187 时只修一次即同时根治）。
