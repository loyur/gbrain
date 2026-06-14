# Dispatch Failure Log — 2026-06-14

4 次派工失败（同一会话），根因 + 修法：

## 1. `FileNotFoundError: /tmp/brief_qingshe_resume_zsxq.md` (exit 1)

```
[IMPORTANT: Background process proc_f40055c7f749 completed (exit code 1).
FileNotFoundError: [Errno 2] No such file or directory: '/tmp/brief_qingshe_resume_zsxq.md'
```

**根因：** 大象想派工但 brief 文件**没**用 `write_file` 工具先写出来就直接 dispatch。dispatcher 报 exit 1。

**修法（已固化为 pre-flight §Run this 5-line check 第 1 条）：**
```bash
ls -la /tmp/brief_<profile>_<task>.md
# 错: FileNotFoundError → write_file + chmod 600 先
```

## 2. `HERMES_BRIEF_B64 or HERMES_BRIEF_FILE must be set` (exit 2)

```
[IMPORTANT: Background process proc_9896bed3e8a5 completed (exit code 2).
HERMES_BRIEF_B64 or HERMES_BRIEF_FILE must be set
```

**根因：** 在 foreground `terminal()` 里 `BRIEF_B64=$(base64 ...)` 局部变量，**下一个** `terminal(background=true)` 是新 shell 进程，env 跨进程不传播。dispatcher 收到空 `HERMES_BRIEF_B64`，exit 2。

**修法（已固化为 pre-flight §The 3-arg dispatcher invocation）：**
```bash
# 不靠 env 跨进程；走文件路径
cd /Users/loyuruan && HERMES_PROFILE=<p> HERMES_BRIEF_FILE=/tmp/brief.md \
    python3 /tmp/hermes_dispatch.py
```

## 3. `hermes -q: invalid choice` (exit 1)

```
[IMPORTANT: Background process proc_d9d62d43b6e4 completed (exit code 1).
hermes -z: agent failed: 'final_response'
# 但主公问"白虎模型调用不正常吗？"前的测试用 -q
$ hermes --profile baihu --cli --yolo -q "OK"
invalid choice: 'Reply with exactly: OK'
```

**根因：** `hermes -q` 不存在。`hermes` CLI 子命令用 `-q`，但 `--profile` 顶层用 `-z`。`-q` 报 `invalid choice`，**不**是模型问题。

**修法：** 测试连通性也用 `-z`：
```bash
hermes --profile <p> --cli --yolo -z "Reply with exactly: OK"
# 成功返回 OK 即通
```

## 4. 派错角色 + 跑通了

主公原话（多次 push back）：
- "应该青龙或青蛇啊，白虎是排查审查才派的。你没有遵守角色路由规则"
- "白虎是排查、审查发现问题后继续修复，而不是有任务就派白虎去修复"
- "研究任务应该是朱雀"

**根因：** 派工 brief 顶部**没**显式说明"为什么选 X 角色 + 1 行判定证据"。大象按"任务跑通就行"标准派，忽略了派工逻辑。

**修法（已固化为 pre-flight §Role boundary self-check）：**
- 任务 description 抽动词 → 修类 → 青龙/青蛇
- 任务为 review/排查类 → 白虎
- 任务为研究/方案类 → 朱雀
- 同任务同 profile 连续失败 2 次 → 朱雀错误兜底
- 派工 brief 顶部加 `## 派工理由` 段

## 不重做的反模式（修法已固化到 pre-flight skill，**不要**反复重做）

| 反模式 | 当前状态 |
|---|---|
| 派工前不 `ls -la` brief | pre-flight §Run this 5-line check 强制 |
| foreground → background 跨进程传 env | pre-flight §The 3-arg dispatcher 强制 HERMES_BRIEF_FILE 模式 |
| 测连通性用 `hermes -q` | pre-flight §hermes CLI flag 强制 `-z` |
| 派工 brief 无角色判定证据 | pre-flight §Role boundary self-check 30 秒 self-check |

**memory 里**已经记了"同类工具错 ≥3 次停重试"——这 4 次失败**不**到 3 次/同一工具/同一 session，但**都**已通过 skill 固化。
