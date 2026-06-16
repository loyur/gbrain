---
name: routing-dispatch-preflight
description: Pre-flight checks before every dispatch — verifies brief file exists, env will survive the terminal() boundary, hermes CLI flag is -z not -q, and the right profile is targeted. Load when about to dispatch any sub-agent.
---

# Dispatch Pre-flight Checklist (2026-06-14)

> **Why this exists:** The session burned ~5 turns on the same recurring failure modes — `FileNotFoundError: '/tmp/brief_xxx.md'`, `HERMES_BRIEF_B64 not set` (env lost across `terminal()` boundary), `invalid choice: '...'` (used `-q` instead of `-z`), and "派错了角色但跑通了"（主公不接受"派错 + 跑通"）。Consolidate the fixes here.

## Run this 8-line check before every `terminal(background=true, ...)` dispatch

```bash
# 1. Brief file exists, non-empty, chmod 600
ls -la /tmp/brief_<profile>_<task>.md
# 预期: -rw------- ... non-zero bytes
# 错: FileNotFoundError → write_file + chmod 600 先

# 2. Dispatcher script present
ls -la /tmp/hermes_dispatch.py
# 预期: -rwx------ ... ; 错: write 一次

# 3. hermes CLI flag (used to be -q bug)
hermes --help 2>&1 | grep -E '^\s+-\w' | head -10
# 预期: -z <TEXT>   -y/--yolo   --profile <NAME>
# 错: -q 不存在；老用法 `hermes -q "..."` 全错

# 4. Profile currently alive (lsof on its .env)
lsof /Users/loyuruan/.hermes/profiles/<p>/.env 2>&1 | wc -l
# 预期: 0 (没进程持有；新派工是 fresh Python 进程)
# 错: 非0 → 该 profile 已有任务在跑

# 5. Profile config sanity (主模型/fallback 是否是预期值)
grep -E '^  default:|^fallback_model' /Users/loyuruan/.hermes/profiles/<p>/config.yaml
# 预期: 与 brief 任务边界一致
# 错: 不一致 → 大象"复验 profile config" pitfall (见 routing-brain §Pitfall 28)

# 6. 目标文件 git tracking 验证（**主公指令含"改好补 review gate"时必查**，2026-06-15 实战新增）
for f in <目标文件 1> <目标文件 2>; do
  echo "=== $f ==="
  git -C /Users/loyuruan/.hermes check-ignore -v "$f" 2>&1
done
# 输出 ".gitignore:..." → 被 gitignore（profiles/ / MacClaw / prompts/ 等）→ 无 review_gate
# 无输出 + exit 0 → tracked → 可走 review_gate+commit
# 输出 "fatal: not a git repository" → 不在 ~/.hermes/ 内 → 手动 commit 或跳过
# v2 (2026-06-15): 从 hermes-agent 改为 ~/.hermes（hermes-agent 已删除）；加入 fatal 兜底

# 7. hermes CLI 可用性验证（**当 dispatch 依赖 hermes --profile <p> 时必查**，2026-06-15 实战新增）
CLI_PATH=$(command -v hermes 2>/dev/null || echo "")
if [[ -z "$CLI_PATH" ]]; then
  echo "❌ hermes CLI not found — profile dispatch blocked"
  echo "   Fallback: skip profile dispatch, do work directly in current session"
elif [[ -L "$CLI_PATH" ]] && [[ ! -e "$(readlink "$CLI_PATH")" ]]; then
  echo "❌ hermes CLI is a broken symlink: $CLI_PATH -> $(readlink "$CLI_PATH")"
  echo "   Fallback: skip profile dispatch, do work directly in current session"
fi
# 预期: 无输出 = hermes CLI 正常；❌ = dispatch 前必须 fallback
# 实战: 2026-06-15 删了 hermes-agent 后 ~/.local/bin/hermes 指向已删除的 venv,
#       所有 hermes --profile baihu ... 调用全断，直接接手 review 代替

# 8. Provider key_env 与 .env 变量名对齐（**当 dispatch 依赖 provider API key 时必查**，2026-06-16 实战新增）
PROFILE_CONFIG="/Users/loyuruan/.hermes/profiles/zhuque/config.yaml"
# 用目标 profile 路径替换 <p>
KEY_ENV=$(grep -A5 "provider:" "$PROFILE_CONFIG" 2>/dev/null | grep key_env | awk '{print $2}' || echo "")
if [[ -n "$KEY_ENV" ]]; then
  source "/Users/loyuruan/.hermes/profiles/<p>/.env" 2>/dev/null
  if [[ -z "${!KEY_ENV:-}" ]]; then
    echo "❌ $KEY_ENV not set after sourcing .env — check variable name in .env"
    echo "   .env contains: $(grep -o '^[A-Z_]*_API_KEY' /Users/loyuruan/.hermes/profiles/<p>/.env 2>/dev/null | tr '\n' ' ')"
    echo "   Fix: export $KEY_ENV=\"\${CORRECT_VAR_NAME}\" before hermes call"
    echo "   Or add $KEY_ENV=... to the profile's .env"
  else
    echo "✅ $KEY_ENV=set (len: ${#!KEY_ENV})"
  fi
fi
# 预期: ✅ GLM_API_KEY=set (len: 32+) 或映射修法提示；❌ 没有 $KEY_ENV → 加一行 env 映射再派工
# 实战: 2026-06-16 派朱崔研究 Haystack — zai provider 写 key_env=GLM_API_KEY，但 .env 里是 ZHIPU_API_KEY
#       3 次失败后才找到根因：provider config 和 .env 变量名不一致。跨 profile 派工前必须检查。
```

## The 3-arg dispatcher invocation (copy-paste safe)

```bash
cd /Users/loyuruan && HERMES_PROFILE=<p> HERMES_BRIEF_FILE=/tmp/brief_<p>_<task>.md \
    python3 /tmp/hermes_dispatch.py
```

**两个永远不要做的事**：

| ❌ 错 | ✅ 对 | 为什么 |
|---|---|---|
| `hermes -q "..."` | `hermes -z "..."` | `-q` 不存在；`-z` 是 prompt 注入 |
| 跨 `terminal()` 传 `HERMES_BRIEF_B64=$X` | 写文件 + `HERMES_BRIEF_FILE=...` | 每个 `terminal(background=true)` 是独立 shell 进程，env 不跨进程 |
| `hermes -z "$(cat /tmp/brief.md)"` 21 处 `$(...)` | 走 dispatcher 脚本读文件 | bash 解析会炸 |

## Role boundary self-check (派工前 30 秒核对)

| 任务描述里的动词 | 正确角色 | 常见错派 |
|---|---|---|
| 修 bug / 改 config / 暂停 cron / 删 / 改 jobs.json | 青龙（高难）/ 青蛇（中低） | ❌ 白虎 |
| review / 排查 / 审计 | 白虎 | ❌ 青龙/青蛇 |
| 研究 / 方案 / 取舍 / 调研 | 朱雀 | ❌ 青蛇（朱雀是研究通道） |
| 同一任务失败 ≥2 次 | 朱雀（错误兜底，主公 2026-06-14 提升朱雀权限） | ❌ 死磕同执行者 |

**判定法**（主公原话）：任务的 description 是否有"修复 X / 改 X / 暂停 Y / 删 Z"等**显式动词**？→ 转青龙/青蛇执行。白虎只在"排查/审查过程中发现问题"时顺手修，不是"派白虎去修业务"。

## Brief 文件命名规范（避免混淆）

```
/tmp/brief_<profile>_<task>.md
```

- `<profile>`: baihu / qinglong / qingshe / xuanwu / zhuque / default
- `<task>`: kebab-case，描述任务（如 `qinglong-glm5`、`wiki-step5-delete`、`review-opencode`）

**chmod 600 是铁规**（brief 含 secret / API key / 模型切换细节）。

## 踩坑案例（2026-06-14 一次会话踩 4 次）

| 案例 | 症状 | 根因 | 修法 |
|---|---|---|---|
| `FileNotFoundError: /tmp/brief_qingshe_resume_zsxq.md` | dispatcher exit 1 | brief 文件**没**写就派工 | 派工前 `ls -la` |
| `HERMES_BRIEF_B64 or HERMES_BRIEF_FILE must be set` | dispatcher exit 2 | foreground `BRIEF_B64=X` → background `HERMES_BRIEF_B64=$BRIEF_B64` 跨进程失效 | 改用 `HERMES_BRIEF_FILE=path` 模式 |
| `hermes -q: invalid choice` | "白虎调用失败"误判为模型问题 | `-q` 不存在；正确是 `-z` | `hermes --profile <p> -z "OK"` |
| 主公：白虎是排查审查才派的。你没有遵守角色路由规则 | 派白虎改 qingshe 配置文件 | 派工前没核对角色矩阵 | 30 秒 self-check 包含显式动词转青龙/青蛇 |
| Provider zai no API key found（2026-06-16 Haystack 研究） | 派朱崔后台进程连续 3 次失败 | .env 用 ZHIPU_API_KEY，但 zai 读 GLM_API_KEY（config.yaml key_env 字段），变量名不匹配 | 加预检 #8 检查 key_env vs .env 对齐；派工脚本里 export GLM_API_KEY 映射 |
## Pitfall 30 — 大象派工前没核对角色边界，事后主公 push back

**症状：** 大象派 X profile 跑任务，跑通了但主公问"为什么派 X"。

**为什么大象容易错派：**

- "白虎排查 + 白虎顺手修"和"白虎独立修业务"是**两条路**，看 final 输出区分不出
- 青蛇默认承接"中低 + 三件套"，但"修复 X"如果**含 SQL / 权限 / 删除**就**不是**青蛇
- 朱雀是研究通道，但"白虎 OAuth 失败让朱雀兜底"是**升级**而非默认

**30 秒 self-check（dispatch 前必跑）：**

1. **任务 description 抽取动词**：修 / 改 / 删 / 暂停 / 配置 / 写入 → 修类 → 青龙或青蛇（按难度）
2. **查 task 是否排查/审查类**：review / 排查 / 审计 / 验证 → 白虎
3. **查 task 是否研究/方案类**：研究 / 调研 / 取舍 / 评估 → 朱雀
4. **查失败次数**：同任务同 profile 连续失败 2 次 → 朱雀错误兜底
5. **角色矩阵对齐**（见 hermes-routing-brain 路由决策表）

**反模式**（主公已 push back 多次）：

- "任务跑通了" ≠ "派对了"——主公**不接受**"派错 + 跑通"
- "白虎能改" ≠ "白虎应该改"——白虎改是"review 过程中顺手修"，不是"派修复任务"
- 派工 brief 里不显式说明"为什么选 X"——主公不知道派工逻辑

**修法**：派工 brief 顶部加 1 行 `## 派工理由 + 1 行角色判定证据`（如 `任务含显式"修改"动词 → 青蛇/青龙；中低 ≤3 文件 → 青蛇`）。

## §8 Dispatch 失败 → 30 秒诊断（2026-06-15 新增，2026-06-16 补 env var 不匹配）

派工后 30 秒内必看 Background process 报告的 `exit_code` + 末尾错误行。**按错误模式走不同分支**，不死磕同 profile。

| 错误模式 | 含义 | 修法 |
|---|---|---|
| `Unknown provider '<x>'` | profile config.yaml 配的 provider 启动时不可用；**fallback 链路没跑到** | **跨 profile 切换**：选 default+fallback 都可用的 profile 直派。详见 `hermes-routing-brain` §Pitfall 45 |
| `401 Unauthorized` / `403 Forbidden` / `quota exhausted` | API key 临时失效 / quota 满 | 同上，或**大象自己接手**（用 `default` profile 跑 `python3 -m skills.rainevo.cli ...` 直接写，不经 LLM 的任务最稳） |
| `Model not found` / `404` | 模型名称/版本在当前 provider 不存在 | 查 `~/.hermes/profiles/<p>/config.yaml` 的 `default:` 字段，**不**靠 fallback；改 brief 显式指定可用模型 |
| `FileNotFoundError: /tmp/brief_*.md` | brief 文件没写就派工 | `ls -la /tmp/brief_*.md` 验证；写文件 + chmod 600 后重派 |
| `HERMES_BRIEF_B64 or HERMES_BRIEF_FILE must be set` | env 跨 `terminal()` 进程失效 | 改用 `HERMES_BRIEF_FILE=path` 模式（详见 §"3-arg dispatcher invocation"） |
| `hermes -q: invalid choice` | `-q` 不存在，**正确是 `-z`** | 改用 `hermes --profile <p> --cli --yolo -z <brief>` |
| `Provider <x>... but no API key was found` | `.env` 变量名（如 `ZHIPU_API_KEY`）和 provider `key_env`（如 `GLM_API_KEY`）不一致 | `cat ~/.hermes/config.yaml` 看目标 provider 的 `key_env`；source .env 后 `export KEY=` 映射；或统一变量名 |
| dispatcher exit 0 但**未产新 commit** | brief 范围错 / task 完成判定和实际错 / 任务未动 | 必跑 hermes-routing-brain fresh verification 4 件套（Pitfall 41）—— 不信 takeaway 一行字 |
| dispatcher 报告 `verdict: fail` 但 exit 0 | codex review_gate 误判 | 大象人工复核 review_gate 输出，**不**依赖 exit code（详见 dispatch-pitfalls-2026-06-14.md §Pitfall 6） |
| review_gate `codex 401` 而任务 commit 干净 | codex 后端基础设施问题，**不**是任务错 | 用 Codex 内部 diff review + fresh verification 收口；不额外跑外部 reviewer。详见 `hermes-routing-brain` §Pitfall 43 |

**关键判断**：`Unknown provider` / `401` / `quota` / `404` 类是**基础设施**，**跨 profile 切换**或**大象接手**，**不**重派同 profile。其它（brief / 模型名 / shell 用法）是**派工 bug**，修 brief 重派。

**修法发源**：2026-06-15 daily_info revert 任务派玄武 → 玄武旧 provider 401 → 跨 profile 改派青龙（`zai/glm-5.2`）→ 跑通。跨 profile 切换的判定标准是"目标 profile 自身 default+fallback 都不可用"——只要**任一**可用就直接派。
