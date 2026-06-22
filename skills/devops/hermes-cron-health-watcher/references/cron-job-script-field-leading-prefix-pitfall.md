# cron job `script` 字段前导 `scripts/` 陷阱

> 与 `cron-no_agent-relative-path-pitfall.md`（wrapper cd 陷阱）**同症状、不同根因**。
> 症状都是路径里多一层 `scripts/`，但本陷阱发生在 **job 配置层**（jobs.json 的 `script` 字段），cd 陷阱发生在 **wrapper 脚本层**（wrapper 内 `python3` 相对路径错位）。两者修复位置和预防点完全不同。

## 症状

cron job `last_error` 含：

```
Script not found: /Users/loyuran/.hermes/scripts/scripts/<subpath>/<script>
```

路径中出现**双层** `scripts/scripts/`，没有 `cron/no_agent/`。

与 cd 陷阱的关键区别：

| 维度 | cd 陷阱（wrapper 层） | 本陷阱（job 配置层） |
|---|---|---|
| 错误位置 | `wrapper.sh` 内 `python3 scripts/...` 相对路径 | jobs.json `script` 字段值 |
| 错误路径特征 | `scripts/cron/no_agent/scripts/...` | `scripts/scripts/<subpath>/...` |
| 修复位置 | wrapper 脚本（加 `cd "$HERMES_HOME"`） | jobs.json + 创建该 job 的 plan 模板 |
| 预防点 | wrapper 模板第一行 `cd "$HERMES_HOME"` | cron 创建 brief / 配置模板中 `script:` 字段 |

## 根因

Hermes cron scheduler 在解析 job `script` 字段时（参考 `hermes-agent/cron/scheduler.py` 第 919-940 行）：

```python
scripts_dir = _get_hermes_home() / "scripts"
...
raw = Path(script_path).expanduser()
if raw.is_absolute():
    path = raw.resolve()
else:
    path = (scripts_dir / raw).resolve()  # ← 这里拼接
```

scheduler 已经把 `HERMES_HOME/scripts/` 作为前缀。如果 job 的 `script` 字段再带 `scripts/` 前缀（`scripts/rainevo_reading/foo.sh`），就变成 `HERMES_HOME/scripts/scripts/rainevo_reading/foo.sh` —— 双 `scripts/`，文件不存在 → `Script not found`。

## 触发场景

通常由以下任一流程创建 cron job 时错误写入了带 `scripts/` 前缀的 `script` 字段：

1. **朱雀/青龙派工的执行 brief** 中 plan 写 `script: scripts/foo/bar.sh`，执行者未核对直接用；
2. **`profiles/<x>/reports/<plan>.md`** 计划文档示例中错写 `script: scripts/...`，被后续 job 创建 agent 当模板抄；
3. **人工 / 脚本** 通过 `cronjob create` / `hermes cron add` 直接调用时传错。

## 修复

### 立即修复（运行时态）

```bash
# 1. 找到对应 job id
python3 -c "
import json
with open('/Users/loyuran/.hermes/cron/jobs.json') as f:
    data = json.load(f)
for j in data['jobs']:
    s = j.get('script', '')
    if s.startswith('scripts/'):
        print(j['id'], '->', s)
"

# 2. 修正 script 字段：去掉前导 'scripts/'
# 例如把 'scripts/rainevo_reading/finance_daily_brief.sh' 改成 'rainevo_reading/finance_daily_brief.sh'
# 注意：jobs.json 是 runtime 状态，不是 git tracked；修改后让 runner 在下次写回时保留新值
```

### 根治（创建链路层）

修正创建该 job 的 plan / 模板 / brief，把 `script: scripts/...` 全部改成 `script: ...`（无前导）。否则下个用同一模板创建的 job 还会中招。

如果 jobs.json 是通过 `cronjob` 工具创建，需要检查 `tools/cronjob_tools.py` / `hermes_cli/cron.py` 的参数处理，确认是否会自动去掉前导。

## 诊断清单

- [ ] `last_error` 含 `Script not found: .../scripts/scripts/...`（**双** `scripts/`，无 `cron/no_agent/`）
- [ ] jobs.json 中对应 job 的 `script` 字段以 `scripts/` 开头
- [ ] `ls ~/.hermes/scripts/<subpath>/<script>` 文件确实存在（确认是配置错位，不是文件丢失）
- [ ] 手动模拟 scheduler 拼接：`echo ~/.hermes/scripts/$script_field` 应能看到双层 `scripts/`
- [ ] 检查创建该 job 的 plan 文档 / brief 模板中 `script:` 字段是否带前导

## 预防规则

1. **cron 创建 brief / 模板中 `script:` 一律用相对 `HERMES_HOME/scripts/` 的路径**（**不含** `scripts/` 前缀）
   - ✅ `script: raineescript`
   - ❌ `script: scripts/rainevo_reading/finance_daily_brief.sh`
2. **创建 cron job 后立即做静态校验**：
   ```bash
   python3 -c "
   import json, os
   with open(os.path.expanduser('~/.hermes/cron/jobs.json')) as f:
       data = json.load(f)
   for j in data['jobs']:
       s = j.get('script', '')
       if s.startswith('scripts/'):
           print(f\"⚠️ {j['id']} script={s} 应去掉前导 scripts/\")
   "
   ```
3. **跨 profile 副本同步**：若某 plan 文档在 `profiles/<x>/reports/<plan>.md` 写错，同步检查其他 profile 的同名 plan（`profiles/<y>/reports/<plan>.md`）。

## dedup sub-pattern：jobs.json 经验性修正

如果 `last_error` 报 `scripts/scripts/` 路径，但**当前** jobs.json 的 `script` 字段已经不带前导 `scripts/`（即 `(scripts_dir / script).resolve()` 路径上文件已存在），说明 jobs.json 在失败后被手动修正。

- watcher 处置：**不派青龙**（无代码 bug），**等下次调度窗口验证**
- 若同 fingerprint 复发（jobs.json 又变回带前导，或新 job 用同一错误模板创建）→ 升级青龙修创建链路 + plan 模板
- 报告里写"经验性修正已自愈，等下次窗口验证"，明确证据来源

### 经验性修正 dedup 的强度分级

仅靠「当前 jobs.json 看起来对」做 dedup 是**经验推断**（弱），有 curator 备份佐证是**正向证据**（强）。watcher 应按以下强度分级报告：

| 强度 | 证据 | 报告用语 |
|---|---|---|
| **弱（经验推断）** | 只看当前 jobs.json + 路径文件存在 | "经验性修正 dedup，等下次窗口" |
| **中（同结构兄弟 job 成功）** | 弱 + 同 schema 兄弟 job 成功执行 | "旁证兄弟 job 成功 dedup，等下次窗口" |
| **强（curator 备份正向佐证）** | 中 + `skills/.curator_backups/<ts>/cron-jobs.json` 显示**创建时**字段错位 | "curator 备份正向佐证 + 兄弟 job 旁证，等下次窗口（4 轮稳定）" |
| **闭环** | 强 + 实际下次窗口跑成功 | "fingerprint 闭环，可派青龙修 plan 模板" |

**强级别 dedup 应作为「派青龙修 plan 模板」的触发信号**（预防性，不等复发）。

## 实战案例

### 2026-06-19 12:00 巡检 — `0bea68e1a538` rainevo-finance-daily-brief

- **last_error**: `Script not found: /Users/loyuran/.hermes/scripts/scripts/rainevo_reading/finance_daily_brief.sh`
- **当前 jobs.json `script`**: `rainevo_reading/finance_daily_brief.sh`（无前导）→ 路径解析为 `~/.hermes/scripts/rainevo_reading/finance_daily_brief.sh`（**文件存在**）
- **结论**: jobs.json 经验性修正已自愈
- **next_run_at**: 2026-06-22 08:00（3d 后验证）
- **遗留风险**: `profiles/zhuque/reports/rainevo-reading-system-plan-2026-06-18.md` plan 模板仍错写 `script: scripts/rainevo_reading/finance_daily_brief.sh`——若后续 job 创建 agent 再抄此模板会复发；下轮 6/22 仍 fail 需升级青龙修创建链路。
- **关联 skill**: `skills/devops/hermes-cron-ops/SKILL.md` 已记录此 fingerprint。

### 2026-06-19 18:00 巡检 — 跨周期 dedup 验证（与上条同 fingerprint）

- **last_run_at**: `2026-06-19T08:00:56`（同日 8:00 触发，仍报双 `scripts/` 错误）
- **last_error**: 与 12:00 一致（`Script not found: .../scripts/scripts/rainevo_reading/finance_daily_brief.sh`）—— 说明该错误是**手动修正 jobs.json 之前**（08:00 当时）发生的
- **当前 jobs.json `script`**: 仍是 `rainevo_reading/finance_daily_brief.sh`（无前导）→ 路径解析正常
- **dedup 命中（继续等验证）**：
  - 同 fingerprint 第 2 次连续命中（12:00 → 18:00，6h 间隔）
  - 但 last_error 时间戳（08:00:56）< jobs.json 手动修正时间戳（08:01 - 12:00 之间），且未到 schedule 窗口（`0 8 * * 1-5` 下次 = 2026-06-22 08:00 周一）
  - **不属于「同 fingerprint 复发」升级条件**（升级条件：post-fix 仍报同一错误 / 新 job 用同一模板创建）
  - 维持「等下次调度窗口验证」，不重复派工
- **跨周期判别模板**：连续 N 次看到同一 last_error 时，三步比对：
  1. `last_error` 时间戳是不是 < 当前 jobs.json `script` 字段首次出现正确值的时间戳？
  2. 当前 jobs.json `script` 字段是否已无前导 `scripts/` 且 `(HERMES_HOME/scripts/$script).resolve()` 路径上文件存在？
  3. 是否已过下次 schedule 窗口（`next_run_at` 已过期）？
  - 三条都是「pre-fix error / post-fix jobs.json / 未到下次窗口」→ 纯 dedup
  - 任一条是「post-fix error / 新 job 用同一模板 / 已过窗口仍 fail」→ 升级青龙
- **行动**：不派工；下个 6h 巡检（2026-06-20 00:00）继续观察 next_run_at 是否按 6/22 08:00 触发；若 6/22 08:00 跑成功 → 本 fingerprint 闭环；若仍 fail → 升级青龙修 plan 模板（`profiles/zhuque/reports/rainevo-reading-system-plan-2026-06-18.md`）。

### 2026-06-20 00:00 巡检 — 第 3 轮 dedup 命中（闭环等待中）

- **last_run_at**: 仍是 `2026-06-19T08:00:56`（jobs.json 自 18:00 后无新 run，last_error 时间戳未刷新）
- **last_error**: 与 12:00 / 18:00 一致（双 `scripts/` 路径）
- **当前 jobs.json `script`**: 仍是 `rainevo_reading/finance_daily_brief.sh`（无前导）→ 路径解析正常
- **dedup 命中（第 3 个 6h 周期继续等验证）**：
  - 三步比对全部「pre-fix error / post-fix jobs.json / 未到下次窗口」→ 纯 dedup
  - 同 fingerprint 连续 3 轮（12:00 / 18:00 / 00:00）稳定命中 dedup，证明 jobs.json 经验性修正真实可靠
  - 关键观察：jobs.json 整个 6/19 没有触发新 run（schedule `0 8 * * 1-5` 下次 = 6/22 08:00），所以 last_error 一直是 6/19 08:00 的 pre-fix 数据，但 last_status 字段未被 jobs.json 写回覆盖 → 持续显示 `error` 但无新事实
- **旁证 `c6ae4bc14bc2` (rainevo-finance-change-push)**：同结构（`script: raineevo_reading/finance_change_push.py`，无前导），last_status=ok，2 天内 16 次成功执行；说明当前 jobs.json 路径解析机制无 bug，问题确实在已修正的 0bea68e1a538 个案
- **遗留风险仍在**：`profiles/zhuque/reports/rainevo-reading-system-plan-2026-06-18.md` plan 模板仍错写 `script: scripts/rainevo_reading/finance_daily_brief.sh` —— 本轮 3 轮稳定 dedup 降低了短期复发风险，但只要 plan 模板不修，长期仍会因新 job 复用模板而复发
- **行动**：仍不派工；下个 6h 巡检（2026-06-20 06:00）继续观察；若 6/22 08:00 跑成功 → 本 fingerprint 闭环，**主动派青龙修 plan 模板**（预防性，不等复发）作为闭环动作；若 6/22 08:00 仍 fail → 升级青龙同步修 jobs.json script 字段 + plan 模板
- **本轮同时验证的其他 dedup 模式**（3 个异常 job 各自命中不同类型，全部"等下次窗口"无派工）：
  - **Type A（self-heal commit + post-failure）**：`tushare-ths-member-weekly` (id=`tushare-ths-member-weekly`) —— fix commit `210d0dec` (2026-06-18) post-failure (last_error 2026-06-13)，consecutive_failures=0，next_run_at=2026-06-20 14:00（~14h 后），等今日 14:00 验证
  - **Type B（本指纹，jobs.json 经验性修正）**：`0bea68e1a538` —— 本节描述
  - **Type C（首次调度未到点）**：`unified-upgrader-weekly` —— last_run_at=null，next_run_at=2026-06-20 07:00（~7h 后），schedule `0 7 * * 6` 首次触发，等自然窗口
- **三型同时命中 = 巡检的常态**：本轮 3 个 error/warning job 各自命中不同 dedup 类型，全部"等下次窗口"无派工。这是 watcher 重构后 6h 周期应有的"低噪声常态"，报告里需明确写"等待下轮验证"而非模糊"已派工"

### 2026-06-20 06:00 巡检 — 第 4 轮 dedup + curator 备份正向取证（闭环证据闭环）

- **last_run_at**: 仍是 `2026-06-19T08:00:56`（jobs.json 整个 6/19 + 6/20 凌晨无新 run，schedule 下次 = 6/22 08:00）
- **last_error**: 与前 3 轮一致（双 `scripts/` 路径），仍为 pre-fix 旧数据
- **当前 jobs.json `script`**: 仍是 `rainevo_reading/finance_daily_brief.sh`（无前导）→ 路径解析正常
- **dedup 命中（第 4 个 6h 周期继续等验证）**：
  - 三步比对仍全部「pre-fix error / post-fix jobs.json / 未到下次窗口」→ 纯 dedup
  - 同 fingerprint 连续 4 轮（12:00 / 18:00 / 00:00 / 06:00）稳定命中 dedup
- **新增正向取证（关键）**：`skills/.curator_backups/2026-06-18T13-19-53Z/cron-jobs.json`（创建时刻的 jobs.json 备份）确认：
  ```
  BACKUP script: 'scripts/rainevo_reading/finance_daily_brief.sh'  ← 创建时带前导
  CURR  script: 'rainevo_reading/finance_daily_brief.sh'         ← 当前无前导
  ```
  这给「post-fix dedup」判别加上**闭环证据**：以前是经验推断（"看当前值是好的，猜之前是坏的"），现在是正向佐证（"看备份值确实是坏的，当前值确实是修过的"）。
- **3 个旁证叠加**（任何 1 个就足以 dedup，3 个叠加是 overkill）：
  1. **curator 备份证明创建时字段错位**（最硬证据）
  2. **同结构兄弟 job `c6ae4bc14bc2`（rainevo-finance-change-push）当日 06:00 已成功执行**（旁证路径解析机制 OK）
  3. **脚本本身手动 `bash` 执行 exit 0 + 输出正常 markdown 简报**（旁证业务可用性 OK）
- **本轮同时验证的其他 dedup 模式**（4 个 error/warning job 各自命中不同类型，全部"等下次窗口"无派工）：
  - **Type A（self-heal commit + post-failure）**：`tushare-ths-member-weekly` —— fix commit `210d0dec` (2026-06-18) post-failure (last_error 2026-06-13)，consecutive_failures=0，next_run_at=2026-06-20 14:00（~8h 后），等今日 14:00 验证
  - **Type B（本指纹，jobs.json 经验性修正 + curator 备份正向佐证）**：`0bea68e1a538` —— 本节描述
  - **Type C（首次调度未到点）**：本轮 2 个：
    - `unified-upgrader-weekly` —— last_run_at=null，next_run_at=2026-06-20 07:00（~1h 后），schedule `0 7 * * 6` 首次触发，等自然窗口
    - `codex-health-check-daily` —— last_run_at=null，next_run_at=2026-06-21 02:00（~20h 后），`87a40002 (2026-06-19 F3)` 新建任务未到首调窗口
- **闭环触发条件不变**：6/22 08:00 跑成功 → 主动派青龙修 `profiles/zhuque/reports/rainevo-reading-system-plan-2026-06-18.md` plan 模板（预防性不等复发）；若 6/22 仍 fail → 升级青龙同步修 jobs.json script 字段 + plan 模板 + 比对 plan 模板与当前实际值
- **dedup 取证模板（推荐下次 watcher 周期复用）**：
  ```bash
  # 1. 查目标 job 的当前值
  python3 -c "import json; d=json.load(open('/Users/loyuran/.hermes/cron/jobs.json')); \
    [print(j['id'], repr(j.get('script'))) for j in d['jobs'] if j.get('script','').startswith('scripts/') or j['id'] in ('0bea68e1a538',)]"
  # 2. 查最新 curator 备份的对应值
  latest=$(ls -dt /Users/loyuran/.hermes/skills/.curator_backups/*/cron-jobs.json | head -1)
  python3 -c "import json; d=json.load(open('$latest')); \
    [print('BACKUP', j['id'], repr(j.get('script'))) for j in d['jobs'] if j.get('script','').startswith('scripts/') or j['id'] in ('0bea68e1a538',)]"
  # 3. 若 BACKUP 带前导 + CURR 无前导 → 「post-fix dedup」闭环证据成立
  ```
  把这段加进 watcher 启动时的取证 prompt，可让后续 6h 巡检直接拿到 curator 备份的「创建时原值」做对比，减少「经验推断」的不确定性。

### 2026-06-22 12:00 巡检 — `43695f51dda8` skill-index-weekly（飞书 origin 创建，直接修复非 dedup）

- **last_error**: `Script not found: /Users/loyuruan/.hermes/scripts/scripts/skill_index_cron.sh`
- **jobs.json `script`**: `scripts/skill_index_cron.sh`（**带前导**）→ 修正为 `skill_index_cron.sh`
- **创建方式**: 飞书 origin（`origin.platform=feishu`），非朱雀 plan 模板 → **触发场景 3**（人工/脚本通过 cron 创建时传错）
- **与 0bea68e1a538 系列的区别**：
  - 0bea68e1a538 是朱雀 plan 模板创建 → 修 plan 模板可预防
  - 本例是飞书 origin 直接创建 → 无中间 plan 模板，修复只需改 jobs.json，无根治链路（下次通过飞书创建同类 job 时仍可能复发）
  - 本例 **不命中 dedup**（当前 jobs.json 仍带前导 + 有 fix commit `794c4918` post-failure）→ 正常派青龙修复
- **fix commit**: `794c4918` — `fix(self-heal): 43695f51dda8 skill-index-weekly script path duplicate`
- **next_run_at**: 2026-06-29T09:00（周一，7d 后验证）
- **预防启示**: 飞书 origin 创建的 cron job 的 `script` 字段由创建时的 prompt/指令决定；需确保飞书端创建 cron 的指令模板（如有）中 `script:` 不带前导 `scripts/`