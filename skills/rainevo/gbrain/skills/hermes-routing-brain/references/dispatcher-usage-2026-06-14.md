# Dispatcher 模式派工稳定性记录（2026-06-14）

## 背景

Pitfall 15（base64 编码防 shell 转义）已稳定使用一段时间，但 2026-06-14 在
派玄武做 AI Wiki 重组任务时（brief 8241 字节，含 21 处 `$(...)` / 反引号命令示例）
**两次连续失败**，暴露 base64 方案的一个**隐蔽坑**：

| 失败 # | 原因 |
|---|---|
| 1 | `HERMES_BRIEF_B64="$BRIEF_B64"` 在 foreground terminal 里设了，**但** `terminal(background=true)` 启动新 shell 进程时，env 变量不继承 |
| 2 | brief 含 21 处 `$(...)`，`$(cat /tmp/brief.md)` 在双引号里会执行命令替换，bash 解析炸 |

## 解决

写一个 Python dispatcher 脚本 `/tmp/hermes_dispatch.py`：

- 接收 `HERMES_PROFILE` / `HERMES_BRIEF_FILE` / `HERMES_BRIEF_B64` env var
- **优先**用 `HERMES_BRIEF_FILE` 路径读文件（brief 内容完全不进 shell 解析）
- fallback 用 `HERMES_BRIEF_B64`（仅当 dispatcher 在同一 shell 进程时有效）
- spawn `hermes --profile <p> --cli --yolo -z <brief>`，tail 最后 200 行

## 实测派工记录（2026-06-14 当天）

| Profile | 任务 | Brief 字节 | 派工结果 |
|---|---|---|---|
| qinglong | GLM-5.1 API key 轮换 | 2294 | ✅ PASS（commit 89c41a0） |
| baihu | 同上重派（绕开 Gemini 429） | 2474 | ✅ PASS |
| xuanwu | AI Wiki 8 类固定 + finance 重编译 | 5653 | ⚠️ DONE_PARTIAL（决策点 11769 skip） |
| zhuque | worker model 设计方案 | 4422 | ⚠️ PARTIAL（结论+Crystallize 待补） |
| zhuque | localmodel skill 拆分方案 | 8396 | ✅ PASS（命名 C + 清理 C 增强版） |
| xuanwu | finance state 清 + 重编译 | 4848 | ⚠️ DONE_PARTIAL（卡点 → 决策 α） |
| xuanwu | α 路径续跑（不 --plan-only） | 3864 | 后台跑中 |
| zhuque | 跨 profile 写遗留项裁决 | 3621 | ✅ PASS（裁决 ii） |
| qingshe | skill 拆分实施 Phase 0+1 | ~5500 | 后台跑中 |

**总计 9 次派工，0 次因 dispatcher 失败**；brief 含命令示例 / 反引号 / 长中文 / Python
代码块全部安全通过。

## 派工命令标准模板

```bash
# 1. 写 brief（write_file 工具）
write_file(path=/tmp/brief_<profile>_<task>.md, content=...)
chmod 600 /tmp/brief_<profile>_<task>.md

# 2. 后台派工
terminal(command="cd /Users/loyuruan && HERMES_PROFILE=<profile> \
                    HERMES_BRIEF_FILE=/tmp/brief_<profile>_<task>.md \
                    python3 /tmp/hermes_dispatch.py",
         background=true, notify_on_complete=true, timeout=<s>)
```

## 配套依赖

- dispatcher 脚本本身：`templates/hermes_dispatch.py`（永久落盘 + chmod 700）
- brief 文件位置：建议 `/tmp/brief_<profile>_<task>.md`（chmod 600）
- 派工命令通过 `hermes --profile <p> --cli --yolo -z <brief>` 模式，**不**用 `delegate_task`（避免 600s 父超时）

## 与其他 Pitfall 的协同

- **Pitfall 5（重派 = 换载体）**：dispatcher 模式是 brief 派工的默认载体，重派时只需换 brief 内容，**不**必换 dispatcher
- **Pitfall 12（cron 修复派工默认 background terminal）**：dispatcher 是该模式的细化实现，专门解决 brief shell 转义
- **Pitfall 14（汇报偏好硬规则）**：dispatcher 自动 tail 最后 200 行（而非全量），主公看到的就是精华
- **Pitfall 15（base64 防转义）**：保留为 fallback；当 dispatcher 不可用时（极小概率），仍可临时用 base64 方案

## 后续优化方向

- dispatcher 可加 `--tail N` / `--keep-output <path>` 参数
- 可加 `delegate_task` 模式（短任务）作为 sibling 模式
- 可加 success/failure 自动 crystallize hook
