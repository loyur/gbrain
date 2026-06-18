# Incident I-005 — huben-forward-regular 反复 SIGKILL（exit 137 / 0 字节 run_log）

> **状态**：立项 + 派朱雀已发（2026-06-18 13:09，朱雀 PID 4004），朱雀 PLAN_READY 待 20-40 min 后回填本 reference。
> **任务对象**：`/Users/loyuruan/.hermes/scripts/cron/no_agent/huben-forward-regular.sh`
> **同业务治理扩散目标**：`huben-forward-final.sh`（6-17 23:00 治理范式）→ `huben-forward-regular.sh`（本次治理扩散）
> **本 reference 包含**：evidence pack + 立项五段式 + 派工 brief + 派工链占位 + 治理扩散清单

## 一句话结论

**huben-forward-regular wrapper 缺 SIGKILL 防护 + 124→0 normalization**（对比同日的 `huben-forward-final.sh` 6-17 23:00 治理范式 commit `79c7a78f`，regular 没跟着重做），导致 macOS 偶发 launchd/RunningBoard 内存压力触发的 SIGKILL（exit 137）直接被报为 cron 失败。

**核心认知**（pitfall 27 新增原则）：
- **同业务类型 wrapper 治理必须同步扩散**——A 修了 B 没修 = 治理无效
- **多 cron 任务同 2h 段同时 0 字节 = launchd 内存压力系统性 SIGKILL 整族**——不是单点 bug

## Evidence Pack

### cron 失败模式（6-18 11:00 + 13:00）

| 现象 | 证据 | 时间 |
|---|---|---|
| 13:00 失败 exit 137 | `cron/jobs.json` `last_status=error / last_error="Script exited with code 137"` | 2026-06-18 13:00:44 |
| run_log 225 字节 1 行 | `~/.hermes/logs/cron/no_agent/huben-forward-regular_20260618_130044.log` = `Killed: 9`（line 94, PID 32751, `forward_zsjx_to_huben.py`） | 13:00:44 |
| 11:00 失败 0 字节 | `~/.hermes/logs/cron/no_agent/huben-forward-regular_20260618_110043.log` = 0 字节（家族 A 启动期 SIGKILL） | 11:00:43 |
| 09:00 成功 | `huben-forward-regular_20260618_090054.log` = 2530 字节，forward.log 09:02:42 `total_today=28` | 09:00:54 ~ 09:02:42 |
| 17 日全天成功 | 8 次轮次 log 大小 8000-17000 字节，elapsed 700-770s | 6-17 全天 |
| 16 日部分失败 | 17:00 / 15:00 失败 log 39 字节；17:55-17:59 三次重跑成功 | 6-16 |
| schedule | `0 7-21/2 * * *` Asia/Shanghai（每天 7/9/11/13/15/17/19/21 整点，8 次） | jobs.json |
| next_run | 2026-06-18 15:00:00+08:00 | jobs.json |
| syspolicyd RSS | 4,652,432 KB ≈ 4.4 GB（不极端，5GB+ 治理未触发） | 13:03 实测 |
| mem_pressure | level 1（normal） | 13:03 实测 |
| load avg | { 6.65 6.10 5.99 }（高） | 13:03 实测 |

### 同 2h 段 0 字节家族（4 cron SIGKILL 整族）

| cron 任务 | run_log | 大小 | 启动时间 |
|---|---|---|---|
| **huben-forward-regular** | `huben-forward-regular_20260618_110043.log` | **0 B** | 11:00:43 |
| 68f17d30-... | `68f17d30-..._20260618_125743.log` | 0 B | 12:57:43 |
| e42b313e-... | `e42b313e-..._20260618_120750.log` | 0 B | 12:07:50 |
| retail-sentiment-a-share-1210 | `retail-sentiment-a-share-1210_20260618_121602.log` | 0 B | 12:16:02 |

→ **不是单脚本 bug，是 launchd 内存压力系统性 SIGKILL**（pitfall 27 新增原则）

### wrapper 防护差异（关键根因线索）

| 防护 | `huben-forward-final.sh`（已治理） | `huben-forward-regular.sh`（裸奔） |
|---|---|---|
| `set -m` + 进程组 kill | ✅ | ❌ |
| SIGKILL 重试块（rc -9 / 137 → sleep 30 → 再跑 1 次） | ✅（line 86-104） | ❌ |
| gtimeout 124→0 normalization | ✅（drain-all 设计 partial=success） | ❌ |
| mem_pressure level≥4 skip | ✅ | ✅（line 33-39） |
| mem_pressure level≥3 cap LIMIT=80 | ✅ | ✅（line 33-39） |
| forward.log tail 5 行诊断 | ✅（SIGKILL 时捕获 forward.log 末尾） | ❌ |
| `HUBEN_SKIP_CDP_CHECK=1` | ✅ | ✅ |

**对比注释证据**（`huben-forward-final.sh` line 14-15）：
> "Fresh-verified 2026-06-18: run_log uses a fresh timestamp per invocation, so `>` and `tee -a` are equivalent for a non-pre-existing file — both leave 0 bytes if SIGKILLed before write flushes. The 06-17 23:00 0-byte root cause was jetsam SIGKILL during startup under memory pressure, NOT `>` truncation."

**派工 brief 修法方向**（pitfall 27 治理扩散要求）：
- 必查 grep 4 件套：`rc.*-9\|rc.*137\|124.*0\|mem_pressure\|forward.log tail`
- 4 件套任意 = 0 = vulnerable
- `huben-forward-regular.sh` 当前 vulnerable 项：SIGKILL retry / 124→0 / forward.log diag

## 立项五段式

**严重度**：P1（影响虎贲常规轮发帖，每天 8 次 × 7 天 = 56 次机会；6-18 11:00 + 13:00 已连续失败 2 次）

### 1. 一句话结论

见顶部

### 2. 事实链（已 verified）

见上方 evidence pack

### 3. 已排除假设

| 假设 | 反驳 |
|---|---|
| H1：业务脚本逻辑 bug | 09:00 25 条全部成功 + 17 日 8 轮全部成功 + 同日同脚本跑通 |
| H2：syspolicyd 17GB+ 内存泄漏 | 当前 4.4GB（< 5GB 阈值） |
| H3：CDP 9223/9230 缺失 | final 已退役 CDP（`HUBEN_SKIP_CDP_CHECK=1`），regular 同样跳过 |
| H4：rate_limiter 阻塞 | 09:00 25 条都用 30s 间隔正常完成 |
| H5：data 库 / SF realtime_quote 失败 | 9/17 日 0 失败，无依赖问题 |

### 4. 待评估假设（朱雀排序 + 验证）

| 假设 | 优先级 | 验证方法 |
|---|---|---|
| **H6**：wrapper 缺 SIGKILL 重试 + 124→0 normalization | **P0** | 对比 final vs regular wrapper；按 final 范式补 3 件套后 24h 验证 |
| **H7**：launchd/RunningBoard 11-13 点内存压力 SIGKILL 整族 | **P0** | 时段 4 个 cron 0 字节家族；`log show` RunningBoard `[com.apple.runningboard:process]` 在 11:00/13:00 是否有 `Jetsam` 事件 |
| H8：forward_zsjx_to_huben.py startup 阶段高内存（import 阶段） | P1 | 用 `/usr/bin/time -l` 包一次执行，看 peak RSS；line 94 是脚本启动 python 的位置 |
| H9：wrapper mktemp + `>$run_log` 早期 flush 失败 → 0 字节 | P1 | final 6-17 23:00 注释反驳（"both leave 0 bytes if SIGKILLed before write flushes"）；regular 是否完全等价？ |
| H10：huben_health_check 阻塞 → run_log 没机会写 | P2 | 13:00 stderr `[huben_health_check] OK` 已显示成功 — 排除 |

### 5. 派工 Brief 草稿（朱雀）

详见 `/tmp/zhuque_brief_I005_huben_forward_regular.md`（8 段 brief + 末行 `PLAN_READY`）

**任务定位**：朱雀只研究不执行——出根因 + A/B/C 方案 + 验证设计 + 派青龙清单

**4 项交付**：
1. **根因**（H6/H7 哪个是主因 / H8/H9 是不是次因）
2. **A/B/C 方案**（最小补丁 / 中度加固 / 深度治理）
3. **验证设计**（24h 观察 + 单元测试 + 复现路径）
4. **派青龙清单**（目标 profile / 改动路径 / 允许改 / 禁止改 / 验收 / 收口）

**不变量（5 项）**：
- 朱雀不改文件 / 不 commit / 不派执行
- 方案可执行 / 可回滚 / 可验证
- 转发幂等不变（已 mark 的不重发）
- 不假设 100% 修复 SIGKILL（macOS 内存压力是基础设施层）
- 不改 `jobs.json` runtime 字段 / 不改 `jobs.config.json` schedule 字段

### 6. 大象自检

- ✅ 已收集 evidence pack（jobs.json schedule / wrapper 全文 / 失败日志 / system 状态 / 同族 0 字节 / 11-13 点多 cron SIGKILL 家族）
- ✅ 排查 wrapper 防护差异（final 有 SIGKILL 重试，regular 无）
- ✅ 不执行业务 / 不 commit / 不预设根因 / 不给主公 A/B/C 决策前先派朱雀
- ✅ 立项编号 I-005（I-001~I-004 已占用）
- ✅ 派工前 profile config 校验（zhuque = glm-5.2 zai + openai-codex/gpt-5.5 fallback，可用）
- ✅ 输出位置：`~/.hermes/incidents/2026-06-18-I005-*.zhuque-plan.md`

### 7. 下一步

**默认按主公 2026-06-15 选 A 落地**：朱雀方案回来后默认派青龙执行方案 A，**不**再问主公（除非方案歧义 / 元规则变更 / 与已 commit 规则冲突）。

## 派工链占位（等朱雀方案回填）

| 步 | 角色 | 任务 | 状态 | 产出 |
|---|---|---|---|---|
| 1. 立项 | 大象 | 事实勘察（不修不 commit） | ✅ 完成（13:08） | `incidents/2026-06-18-I005-huben-forward-regular-sigkill.md`（5 段式） |
| 2. 方案 | 朱雀 | 根因 + 治理 A/B/C + 验证 + 派青龙清单 | 🟡 running（13:09 起，PID 4004）| `incidents/...zhuque-plan.md`（末行 `PLAN_READY`）—— **待** |
| 3. 执行 | 青龙 | 按清单落地 + review_gate + commit | ⏳ pending | N 个 commit（按方案拆 commit） |
| 4. 验收 | 大象 | git log 对账 + grep 验证 + 识别超规改动 + Crystallize | ⏳ pending | 立项文档 status=closed |

## 同业务类型 wrapper 治理扩散清单

按 pitfall 27 强制要求，I-005 修法落地时**必须**同步检查同业务类型 wrapper：

| wrapper | 业务脚本 | A1 SIGKILL retry | 124→0 normalize | mem_pressure | forward.log diag | 状态 |
|---|---|---|---|---|---|---|
| `huben-forward-final.sh` | `run_forward_zsjx.sh` | ✅ line 86-104 | ✅ line 113-115 | ✅ line 33-39 | ✅ line 90-93 | **已治理**（commit `79c7a78f`） |
| `huben-forward-regular.sh` | `run_forward_zsjx.sh` | ❌ | ❌ | ✅ line 33-39 | ❌ | **vulnerable**（I-005 目标） |

**派工 brief 必须**含"同业务类型 wrapper 列表 + 4 件套 grep 状态"，避免青龙只改 1 个 wrapper。

## 实战教训

1. **路径拼写错陷阱**（大象 self-correction）：write_file 用 `/Users/loyuran/.hermes/...`（少一个 u）第一次没落盘成功——HOME=/Users/loyuruan，realpath ~/.hermes = /Users/loyuruan/.hermes。**修法**：写文件用 `~/.hermes/...` 或 `os.path.expanduser('~/.hermes/...')`，**不**用 hard-code `/Users/loyuran/...`。
2. **wrapper 治理扩散同步检查**（pitfall 27 新增原则）：同业务类型 wrapper 必须同步治理，**不**是按 wrapper 一个个做。
3. **多 cron 0 字节家族 = 系统性 SIGKILL 整族**（pitfall 27 新增原则）：11-13 点 4 cron 任务同时 0 字节 = launchd 内存压力，**不**是单点 bug。

## 完整 reference 链接

- 大象立项文档：`~/.hermes/incidents/2026-06-18-I005-huben-forward-regular-sigkill.md`
- 朱雀 brief 文件：`/tmp/zhuque_brief_I005_huben_forward_regular.md`
- 朱雀方案（**待**）：`~/.hermes/incidents/2026-06-18-I005-huben-forward-regular-sigkill.zhuque-plan.md`
- 朱雀输出日志：`/tmp/zhuque_I005_out.log`（PID 4004 输出）
- 派工链范本：`hermes-cron-ops/references/incidents-2026-06-17-I001-pattern-selector-sigkill.md`
- 治理范式：commit `79c7a78f`（`huben-forward-final.sh` 6-17 23:00 治理）
- 18:00 治理范式参考：`hermes-cron-ops/SKILL.md` pitfall 14（A1/A2/A3 三件套）+ pitfall 18（jettison 鉴别）
