---
name: hermes-cron-health-watcher
description: 当需要在玄武(xuanwu)角色下执行 Hermes cron 健康巡检和自愈派工时使用。覆盖读取 jobs.json/heal_state、识别需修复项、按 SILENT/异常规则输出报告、避免重复派工已修复问题。修复链路固定为青龙执行；青龙失败后朱雀研究方案；再交青龙按方案落地。
---

# Hermes Cron Health Watcher

## 角色边界

你是玄武(xuanwu)，只做健康巡检、证据汇总、低风险重试结果核验和派工。不要直接修改代码、配置、权限、凭证、provider、SQL、迁移；不要删除/清理、重启服务、实盘交易或对外发送消息。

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
- 完整诊断流程、修复模板、跨 profile 同步陷阱、review_gate scope 命令、worked example 详见 `references/cron-fallback-vs-mainpath-health-check.md`。

## no_agent mktemp 陷阱：macOS 下 X 必须在模板末尾（高频 bug class）

no_agent wrapper 报 exit 127、stderr 含 `mktemp: mkstemp failed ... File exists` 且后续行引用空文件名 → **macOS mktemp 模板陷阱命中**。macOS (BSD) `mktemp` 要求 X 字符在模板**最末尾**；模板 `...XXXXXX.sh` 中 `.sh` 后缀阻止了随机化，每次运行创建字面 `...XXXXXX.sh`（同一文件名）。若某次被 kill 后残留文件没被 `trap cleanup` 删除，下次 mktemp 撞到同名文件 → 返回空 → 级联崩溃。

- 诊断：残留文件 `ls -la /tmp/hermes-cron-<job>.*.sh` 的 X 字面可见。
- 修复：删 `.sh` 后缀，模板改为 `...XXXXXX`，执行时用 `/bin/bash "$cmd_file"` 即可，bash 不依赖文件名后缀。
- 需要后缀时的几种绕路方案详见 `references/cron-macos-mktemp-pitfall.md`。

## 必读证据

```bash
cat /Users/loyuruan/.hermes/cron/jobs.json
ls -la /Users/loyuruan/.hermes/cron/output/<job-id>/
cat /Users/loyuruan/.hermes/state/cron_health.json
cat /Users/loyuruan/.hermes/state/cron_heal_state.json
```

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

### 3. 扫 enabled 但无 `last_run_at` 且无 output

如果 `next_run_at` 未到或 job 刚创建，这是正常排班。如果 `next_run_at` 已过期且无 output，说明 runner 可能未触发，需要派青龙排查。

### 4. 报告自愈状态

报告已尝试的低风险 retry、连续失败次数、青龙修复状态、朱雀方案状态、review gate 结果和 commit hash。

### 5. 避免假阳性

### 6. 识别 no_agent 相对路径陷阱

症状：`exit_code=2`，error log 显示路径中重复 `scripts/cron/no_agent/`（例：`can't open file '.../scripts/cron/no_agent/scripts/crawlers/xxx.py'`）。

根因：cron no_agent runner 的 cwd 在 `scripts/cron/no_agent/`，脚本中的 `python3 scripts/crawlers/xxx.py` 相对路径解析错位。

修复：`cd "$HERMES_HOME" && python3 ...`。

补跑验证：手动执行 wrapper → exit 0 + log 输出 `{"ok": true, ...}`。

详见 `references/no-agent-path-pitfall.md`。

对 crawl 类任务先按 schedule 判断是否应运行，跳过周末/未到触发窗口造成的假阳性。

## 派工前去重检查

对每个候选异常必查：

```bash
# 1. 用 --all 才能看到其它分支上的 fix(self-heal) commit
git -C /Users/loyuruan/.hermes log --all --oneline -10 -- <wrapper-script-path>
# 2. 如果 wrapper 调用了共享脚本（如 run_tushare_group.sh），也要查共享脚本的 log
git -C /Users/loyuruan/.hermes log --all --oneline -10 -- <shared-script-path>
rg -A20 '"<job-id>":' /Users/loyuruan/.hermes/state/cron_heal_state.json
ls -t /Users/loyuruan/.hermes/cron/output/<job-id>/*.md | head -1 | xargs cat
git -C /Users/loyuruan/.hermes status --short
```

判定（按优先级）：

1. 共享脚本已 `fix(tushare)/fix(self-heal)` commit + `jobs.consecutive_failures=0` + 未到下次窗口 → 写"等下次调度窗口验证"
2. wrapper 已 `fix(self-heal)` commit + 同上 → 等验证
3. 无针对性 commit + 单次失败 + 未到下次窗口 + 无高后果风险 → 等下次窗口（不派工）
4. 无针对性 commit + 涉及 provider/凭证/高后果 → 升级朱雀研究，不要盲修
5. 共享脚本只修了**根因类**（如 UTF-8 byte-drop）但未对应当前 job 错误（venv/超时/LLM 鉴权）→ 不算"已修"，按实际错误判定

`cron/jobs.json` 被 delivery/runner 写入运行态时间导致 `M cron/jobs.json`，本身不算异常。

## 青龙修复 Brief

使用 `templates/qinglong-brief.md`。派工命令：

```bash
hermes --profile qinglong --cli --yolo -z "<Brief>"
```

Brief 必须包含问题对象、证据路径、错误摘要、任务边界、验收命令、review gate 要求和提交要求。要求青龙最小修复、fresh verification、执行 `scripts/review_gate.sh`，gate 通过后 commit，message 使用 `fix(self-heal): ...`。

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

## 编码错误字节级诊断（bash 3.2 + 中文标点）

看到 cron wrapper output md 报 `'utf-8' codec can't decode byte 0xbc/0xef/0xe6 ... invalid start byte` 时，**先查 macOS bash 版本**（`bash --version`），3.2.x 命中 0xEF 吞掉模式。诊断流程、字节级取证、修复模式与案例研究见 `references/cron-encoding-utf8-byte-drops.md`。**修复必须 dry-run 验证**——加花括号不一定根治，用 `python3 -c "open(log,'rb').read().decode('utf-8')"` 显式解码一次确认无 traceback。**共因多 job 时合并派工**（`run_tushare_group.sh` 是 `f3287833` + `tushare-ths-member-weekly` 共用脚本，根因在 line 187 时只修一次即同时根治）。

## LLM provider 级联失败：多模型流水线 cron 的独特行为

### 症状

cron 报 `exit_code=1`，最后一步 compile/map-reduce 失败，但**不是** no_agent 路径/编码/权限错误。详情日志末尾含：

```
xunfei/astron-code-latest failed: no choices in response: {"id":"cht...","choices":[{"index":0,"message":{"role":"assistant","content":"","}}]}
zai/glm-4.7 failed: HTTP 401: {"error":{"code":"1000","message":"身份验证失败。"}}
[daily_info_compile] Final reduce failed: Final reduce LLM returned empty content
```

### 根因

LLM 任务编排 crontab 的 `daily_info_compile.py` 使用多模型负载调度：
1. 分片编译阶段：大多数 shard 用 xunfei/astron-code-latest，少量高难度 shard 走 deepseek
2. 最终 reduce 阶段：默认走 `zai/glm-4.7`，降级到 deepseek

当 **主模型（xunfei）返回空 content** 且 **降级目标（zai/glm）HTTP 401**，reduce 收到空输入 → 生成空 page → 审计拦截（`AUDIT_BLOCKED`）。

### 诊断链

```
日志尾部: "Final reduce failed: Final reduce LLM returned empty content"
          + 审计报告 blocking issues（FORBIDDEN_SECTION / NO_CONTENT_AFTER_END_MARKER）
          → 二次检查日志中是否有 "failed: no choices" 或 "HTTP Xxx"
```

**两步确认**：
1. 日志中有 LLM provider 显式失败（`no choices` / `HTTP 401` / `HTTP 429`）→ provider 级联
2. 日志中无 provider 失败，但 audit blocking issues → 原始数据污染（小作文段子内容），与 LLM 无关

### 处置

| 诊断 | 优先级 | 行动 |
|---|---|---|
| 主模型空 content + 降级模型 auth 失败 | P0 | 验证降级模型 credential（zai/glm `HTTP 401`），确认是否有 provider 配置变更或 token 过期。若 credential 有效+主模型恢复即可自动修复 |
| 主模型空 content + 降级模型正常 | P1 | 查主模型近期是否灰度问题，等下次窗口自愈，不派工 |
| 无 provider 失败 + audit blocking | P0 | 原始数据含被禁止的内容（小作文段子章节），需治理 raw 源或调整审计规则，不能只重试 |

### 与常规 no_agent 失败的区别

| 维度 | no_agent 脚本 | LLM 流水线 |
|---|---|---|
| 错误类型 | 路径、编码、权限、mktemp | API auth、空响应、rate limit |
| 复现性 | 确定性（同代码同结果） | 非确定（依赖 provider 状态） |
| 修复 | 改 wrapper 脚本 | 查 credential / 等 provider 恢复 / 改审计规则 |
| 重试价值 | 高（修复代码后一次通过） | 低（provider 不恢复则重试仍失败） |

详见 `references/cron-llm-provider-cascade-failure.md`。

## 数据源时效性问题：合理使用 live 和 stale 数据

### 两个数据源

| 来源 | 更新时间 | 语义 | 适用场景 |
|---|---|---|---|
| `hermes cron list` | cron runner 每次 run 后写回 | **live** — 当前状态 | 错误列表、next_run_at 排班 |
| `cron/runtime.json`、`state/cron_heal_state.json` | 上游 heal 组件记录 | **可能 stale** — 最后更新可能数天前 | 自愈历史、consecutive_failures 趋势 |

### 典型陷阱

`cron_heal_state.json.stats.last_scan_time` 显示 `2026-05-15` 但当前日期是 `2026-06-16` → **heal 状态机已停更 > 30 天**。此时 `consecutive_failures`、`total_heals`、`suspended` 全部不可信。唯一可靠的 live 数据源是 `hermes cron list` 输出。

### 作业指引

```bash
# ✅ live 状态
hermes cron list
# └─ last_status / last_error / last_run_at — runner 写回，实时

# ⚠️ 可能 stale — 仅作参考
cat /Users/loyuruan/.hermes/state/cron_heal_state.json
# └─ 检查 stats.last_scan_time；若 > 7 天前，忽略 heal_state 的计数字段
```

## Watcher 在 cron 上下文的行为约定

cron 触发的 watcher 默认**不**直接 `hermes --profile <p> --cli --yolo -z <brief>` 派青龙，走"落 Brief + 报告"路径：

1. 把派工 Brief 写成 `~/.hermes/cron/output/cron-heal-watcher/brief_<job-id>_<topic>.md`（参考 `templates/qinglong-brief.md`）
2. 报告里写"待主公确认的派工建议"，指明 brief 路径
3. **不**直接 `terminal(background=true, ...)` 触发青龙——避免：
   - 同一 job 在下个 6h watcher 周期被重复派工（`cron_heal_state.json` 的 `consecutive_failures` 滞后于真实 commit，可能没更新）
   - notify 不可靠（参考 `hermes-routing-brain` Pitfall 46）导致主公看不到结果
   - watcher 自身 900s timeout 撞上青龙长任务
4. 角色描述说"派青龙"在 cron 上下文的具体实现 = 落 Brief + 报告，由主公或下一周期 watcher 走 `terminal background=true` 实际派

**例外**：watcher 在主公主动对话（main session）中被触发时，按角色描述直接 `hermes --profile qinglong --cli --yolo -z <brief>` 派工。

## 编码错误字节级诊断（bash 3.2 + 中文标点）

看到 cron wrapper output md 报 `'utf-8' codec can't decode byte 0xbc/0xef/0xe6 ... invalid start byte` 时，**先查 macOS bash 版本**（`bash --version`），3.2.x 命中 0xEF 吞掉模式。诊断流程、字节级取证、修复模式与案例研究见 `references/cron-encoding-utf8-byte-drops.md`。**修复必须 dry-run 验证**——加花括号不一定根治，用 `python3 -c "open(log,'rb').read().decode('utf-8')"` 显式解码一次确认无 traceback。**共因多 job 时合并派工**（`run_tushare_group.sh` 是 `f3287833` + `tushare-ths-member-weekly` 共用脚本，根因在 line 187 时只修一次即同时根治）。
