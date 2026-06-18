# SIGKILL 阻断 Commit 写入完整恢复 Recipe（2026-06-18 实战）

> 来源：I-003 dispatcher A-3 fix-up 4 派工完整链路 + I-005 SIGKILL 家族研究 SIGKILL 阻断
> 适用：所有 SIGKILL 家族阻断 commit 写入场景（dispatcher / wiki / wrapper / 元规则变更）
> 对应：hermes-cron-ops SKILL.md Pitfall 24

## 1. 现象指纹（4 项并存才算命中）

```bash
# 1. 进程 exit=-9 (137 = 128+9)
$ tail -1 /tmp/<task>_out.log
DONE exit=137

# 2. wrapper 写了 "DONE" 但 commit 未落（hermes chat 在 commit 步骤被杀）
# 3. git status 显示 M <brief 范围内文件> —— diff 落了，commit 没写
$ git status --short
 M scripts/cron/no_agent/auto_evolution_dispatcher.sh

# 4. git log 无新 commit
$ git log --oneline -3
3086539b ...（仍停在最后一次成功 commit）
```

**重要**：SIGKILL 阻断 commit **≠** 失败。diff 经常已落 working tree，仅 commit 步骤被 OS 杀。**必看 `git status` 确认 M 状态**。

## 2. 4 派工实战链路（I-003 dispatcher A-3 fix-up 完整时间线）

| # | 时间 | 派工 | 结果 | 落地 |
|---|---|---|---|---|
| 1 | 09:42 | 青龙 fix-up chat（改 dispatcher 源码） | exit=-9 SIGKILL | diff 落 working tree，commit 未写 |
| 2 | 09:46 | 青龙 commit-only 极小 brief（不动源码） | exit=-9 (137) | commit 未落 |
| 3 | 10:25 | 青蛇 commit（27B 未启） | 预期 SIGKILL（27B 不可达） | 未执行 |
| 4 | 10:39 | **白虎**双任务（SIGKILL 排查 + commit 收口） | exit=-9 SIGKILL，但 **commit 在 SIGKILL 前完成** | commit `86dd19b9` 落地 ✅ |

**关键洞察**：第 4 派工白虎进程也被 SIGKILL（与 SIGKILL 家族同源——launchd / 27B 不可达），但 **commit 在 SIGKILL 前已写入**（白虎的"动作短+早写入"刚好在 SIGKILL 前完成）。这是 commit 收口与 SIGKILL 竞速的实战胜利。

## 3. 4 步收口 SOP（SIGKILL 阻断 commit 后必跑）

### 步 1：看 `git status` 确认 M 状态
```bash
cd ~/.hermes && git status --short
# 期望: M <brief 范围内文件> —— 证明 diff 已落，仅 commit 未执行
```

### 步 2：独立验证 diff 是否正确（按 brief 核对）
```bash
git diff <file>           # 实际改动
git diff --stat <file>    # +N -M 是否符合 brief 预期
# 必要时手动跑 fresh verification（注入 fake rc 模拟）
bash -n <file>            # syntax check
```

### 步 3：派最简角色 commit（极小 brief，<30s 完成，按升级路径选）

**升级路径**（按 SIGKILL 阻断程度）：

| 优先级 | 角色 | 触发条件 | 备注 |
|---|---|---|---|
| 首选 | **青蛇** (qingshe) | 27B 健康 | 极简 repo-contained 任务，<30s |
| 次选 | **青龙** (qinglong) | 27B 不可达 | glm-5.2 + deepseek fallback |
| **三选** | **白虎** (baihu) | **青龙 SIGKILL 阻断 ≥2 次 + 主公明确授权** | deepseek-v4-pro/opencode-go 远程 API，**不依赖 27B** |
| 避免 | **朱雀** (zhuque) | — | 调研角色，commit 收口不在其边界 |

**升级触发条件**（满足任一即应换白虎）：
- 青龙补 commit SIGKILL 2 次
- 青龙+青蛇 双 SIGKILL
- 27B 不可达且青龙 fallback 也 SIGKILL
- 主公明示"派白虎收口"

### 步 4：大象不直接 commit
- 违反 SOUL 红线 7"不写代码、不改配置、不跑业务脚本、不复核、不 commit"
- **不**用"大象直接 commit"作为收口路径

## 4. `git commit -F msg_file` 抗 SIGKILL 模式

**核心**：msg 文件预先 atomically 写好，commit 步骤本身极小，大幅降低 SIGKILL 阻断概率。

```bash
# 1. 写 message 到文件（避免 heredoc 长字符串 + 减少 inline 风险）
cat > /tmp/I003_fixup_commit_msg.txt <<'MSG_EOF'
fix(cron): dispatcher A-3 set -e wait bug fix-up (I-003 follow-up)

I-003 commit 15c998aa 引入 A-3 函数，set -e 期间 wait 拿非零 rc
触发 set -e 提前 exit，导致 hermes 启动失败时 dispatcher 整个退出
1，wiki/raw_log/brief 全不写——比修复前更糟。

本 fix-up 在 wait 前后各加 1 行 set +e / set -e，wait 拿的 rc
不再触发 set -e 退出。diff +2 行无其他改动。
MSG_EOF

# 2. stage + commit 用 -F（不是 -m）
git add scripts/cron/no_agent/auto_evolution_dispatcher.sh
git commit -F /tmp/I003_fixup_commit_msg.txt

# 3. 验证
git log --oneline -3
```

**msg 文件路径惯例**：`/tmp/<incident>_commit_msg.txt`（incident 编号，避免冲突）。

**不写 `-m "long string"`**：inline 长字符串增加 heredoc 解析 + set -e 风险。

## 5. 27B 重启 Recipe（派青蛇前必跑，主公授权后）

```bash
# 1. bootstrap plist
launchctl bootstrap gui/501 /Users/loyuruan/.hermes/config/launch_agents/com.hermes.localmodel.llama-27b.plist

# 2. kickstart 强制启动（plist RunAtLoad=false，需 kickstart）
launchctl kickstart -k gui/501/com.hermes.localmodel.llama-27b

# 3. 等待 17GB MTP 模型加载（60-120s），轮询 health
for i in $(seq 1 10); do
    sleep 15
    h=$(curl -sf --max-time 3 http://127.0.0.1:18085/health 2>/dev/null)
    if [ -n "$h" ]; then
        echo "✅ 27B 健康 at ~$((i*15 + 60))s"
        break
    fi
done

# 4. 验证进程 + RSS（预期 20-21GB）
ps -o pid,rss,command -p $(pgrep -f "llama-server.*18085" | head -1)
```

**主公授权边界**（精确）：
- ✅ 启动 27B（launchctl bootstrap + kickstart）
- ❌ 改 plist 参数（如 `--sleep-idle-seconds 300` → `0` 是 I-003 方案 B 单独授权项）
- ❌ 重启 27B 时同时改其他服务

## 6. 派工极小 Brief 模板（SIGKILL 阻断收口专用）

```markdown
## 任务：dispatcher <X> commit 收口（极小，<30s 完成）

### git status 当前
`M <file>`（已实测）

### diff 预期
<+N -M 摘要>

### 执行步骤（按顺序）
1. `bash -n <file>`（syntax check）
2. `git diff --stat <file>`（确认 +N -M）
3. `git diff <file>`（核对 hunk 与预期一致）
4. `CODEX_REVIEW_PATHS=<file> bash scripts/review_gate.sh`（必跑 PASS）
5. `git add <file>` + `git commit -F /tmp/<msg>.txt`
6. `git log --oneline -3` 验证

### 必跑场景 2 dry-run（回归）
`PATH=/nonexistent bash <file>; echo exit=$?`
- 期望：exit=0 + 写产物（raw_log / wiki）

### 边界
- ❌ 禁止再改源码（diff 已落 100% 正确）
- ❌ 禁止 `git commit --amend`（保留前 commit 审计轨迹）
- ❌ 禁止 stage 其他文件
- ❌ 禁止动 jobs.json / launchd plist / SDK / 27B 启动参数

### 27B 状态
<已健康 PID XXX / 未启>
```

## 7. 白虎 commit 边界澄清（2026-06-18 主公明确）

**白虎可执行 commit 的条件**（全部满足）：
- ✅ 主公明确授权"派白虎收口"或"让白虎补 commit"
- ✅ diff 已 100% 验证正确（大象 2 件套验收通过：path 抽查 + git log 对账）
- ✅ brief 极小（<30s 完成）
- ✅ 仅做 `git add` + `git commit` + `git log` 验证（不改源码）

**白虎不可执行**：
- ❌ 改源码（这是青龙/青蛇的边界）
- ❌ 改 commit message 历史（amend 改 15c998aa 等前 commit）
- ❌ 改 27B / SDK / launchd plist（高后果项）

**与白虎 SOUL 既有边界的关系**：
- SOUL "可自行修复"（find bug + fix it）→ 仍是白虎本职
- **新边界** "可做 commit 收口"（commit 已有 diff）→ 是 SOUL 的扩展，由主公明确授权激活
- "仅排查/审查" → 不准确（与"可自行修复"矛盾）→ 实际行为是"排查 + 修复 + 收口"全链

## 8. 与已有 Pitfall 的对比

- Pitfall 2a = "不要在 < 10 min 内派同 job 多次补跑"（**节奏**层）
- Pitfall 14 = "SIGKILL 三件套 A1/A2/A3"（**SIGKILL 修法**层）
- Pitfall 18 = "jettison vs bug 鉴别"（**根因**层）
- Pitfall 20 = "手动 cronjob run 不更新 jobs.json"（**元数据**层）
- Pitfall 23 = "bash set -e + wait 触发非预期 exit"（**bash 语义**层）
- **Pitfall 24 = "SIGKILL 阻断 commit 写入收口 SOP + 27B 依赖门禁"**（**commit 收口 + LLM 健康**层）

## 9. 实战案例完整时间线（2026-06-18）

| 时间 | 事件 |
|---|---|
| 09:32 | commit `15c998aa` 落地（I-003 dispatcher 改造），大象 2 件套验收发现 A-3 set -e wait bug |
| 09:42 | 派青龙 chat fix-up（修 A-3 bug）→ exit=-9 SIGKILL（diff 落 working tree） |
| 09:46 | 派青龙 chat commit-only（极小 brief）→ exit=-9 (137) SIGKILL |
| 10:23 | 主公授权重启 27B（launchctl bootstrap + kickstart） |
| 10:25 | 27B 健康（113s 加载完），派青蛇 chat commit → 青蛇 SIGKILL 阻断 |
| 10:35 | 主公"让白虎排查问题然后补 commit" |
| 10:38 | 派白虎 chat 双任务（SIGKILL 排查 + commit 收口）→ exit=-9 SIGKILL |
| 10:39 | **commit `86dd19b9` 已落地**（白虎在 SIGKILL 前完成 commit 写入） |
| 10:45 | 大象 A-3 fix-up 单元测试 PASS（wrapper_rc=0 + QINGSHE_EXIT=127） |
| 10:50 | crystallize 7 atoms 写入 Rainevo memory |
| 11:00 | 全部任务收口（4 commit + 持仓操作 + crystallize） |

## 10. 反例信号（命中其一就是踩坑）

- SIGKILL 阻断后立即派同 profile 重做 → 几乎必再 SIGKILL
- 大象直接 commit → 违反 SOUL 红线 7
- 派朱雀做 commit 收口 → 超出角色边界
- 派青蛇时 27B 未启 → 青蛇 SIGKILL 概率 100%
- brief 写"重做整个修改"而非"commit 收口" → 浪费一轮派工
- 看到 exit=137 直接放弃 → 错！看 git status M 状态
- `git commit -m "long inline string"` → 增加 SIGKILL 阻断风险
- 改 27B plist 时未单独授权 → 违反精确授权边界
