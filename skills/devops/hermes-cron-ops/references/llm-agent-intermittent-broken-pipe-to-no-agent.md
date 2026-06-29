# LLM-driven cron job 间歇性 Broken pipe → no_agent 脚本转换

## 问题模式

LLM-driven cron job（`no_agent: false`）间歇性报 `RuntimeError: [Errno 32] Broken pipe`，但大部分运行正常（例如 5 次运行中 4 次成功）。

## 诊断

- **输出文件特征**：cron output 的 `.md` 文件含 Prompt 全文但没有 Response 段，末尾只有 `## Error\n\nRuntimeError: [Errno 32] Broken pipe`
- **运行历史分析**：
  ```bash
  ls -lt ~/.hermes/cron/output/<job_id>/   # 看最近 N 次运行
  ```
  如果大部分成功、偶发 Broken pipe → agent 进程管道瞬态问题
- **排除**：
  - 不是 DeepSeek 流式超时（Pitfall 32，特征不同：流式超时发生在 LLM streaming 环节，响应日志截断但不报 RuntimeError）
  - 不是 provider rate limit（HTTP 429，特征不同：报错含 HTTP 状态码）
  - 不是 agent 启动失败（特征不同：agent 能加载 prompt，但在 response 管道写入时管道断）

## 根因

Hermes cron agent runner 与 LLM agent 进程之间通过 pipe 通信。当 agent 进程写 response 到 stdout 时，cron runner 端的 reader 已关闭 pipe。触发时机与系统负载 / 并发 cron job 数量 / agent 响应长度有关，是**瞬态竞争条件**。

## 修复：转换为 no_agent 脚本

这是最干净的修复方案——消除管道通信环节，shell 脚本直接运行时 stdout 原样投递。

### 步骤

1. **创建 no_agent 脚本**（覆盖原 agent prompt 的检查项）：
   ```bash
   # ~/.hermes/scripts/cron/no_agent/<job-name>.sh
   #!/usr/bin/env bash
   set -euo pipefail
   # ... 直接运行检查命令，echo 结果到 stdout
   ```

2. **更新 cron job**：
   ```
   cronjob action=update job_id=<id> no_agent=true script=cron/no_agent/<name>.sh
   ```

3. **验证脚本**：
   ```bash
   bash -n ~/.hermes/scripts/cron/no_agent/<name>.sh   # 语法检查
   bash ~/.hermes/scripts/cron/no_agent/<name>.sh        # 运行验证
   ```

4. **review gate + commit**：
   ```bash
   cd ~/.hermes && bash scripts/review_gate.sh
   git add scripts/cron/no_agent/<name>.sh
   git commit -m "fix(self-heal): <job-id> convert to no_agent script"
   ```

5. **配置确认**：
   - `cronjob action=list` 确认该 job `no_agent: true`, `script` 路径正确
   - 下次自然调度窗口自动用新脚本运行

### 验证 no_agent 转换是否生效

转换后如果 `cronjob(action='run')` 测试仍报 Broken pipe，**检查 output 文件格式**来区分是转换前旧运行还是转换后新模式：

| output 文件特征 | 模式 | 结论 |
|---|---|---|
| 含 `## Prompt` / `## Error` 段 | LLM-driven | 转换未生效或测试跑的是旧模式 |
| 仅有原始文本（无结构化段） | no_agent | 转换已生效 |

示例：output 文件内容开头为 `# Cron Job: ... (FAILED)` + `## Prompt` + `## Error` → 这是 LLM-driven 模式的标准输出格式，说明该次运行未使用 no_agent 脚本。转换后 no_agent 脚本的 stdout 是原始文本，不会有这些标记段。

**常见误判**：cron 配置已正确显示 `no_agent: true` + `script: cron/no_agent/<name>.sh`，但 output 文件仍是 LLM-driven 格式 → 说明该次运行发生在转换**之前**（如转换过程中的测试 run 先于 cron 配置更新执行），不是新模式的问题。等下个自然调度窗口收集首次 no_agent 运行的 output 再验证。

## 与其他 Broken pipe 模式的区别

| 模式 | 特征 | 修法 |
|---|---|---|
| **DeepSeek 流式超时**（Pitfall 32） | LLM streaming 中出现 Broken pipe，日志含 DeepSeek 调用栈 | 降级 provider / 加 retry |
| **HTTP 429 rate limit** | LLM provider 返回 429，agent 重试后流式中断 | 等 provider 恢复 / 改 credential |
| **本模式：agent 管道竞争** | agent 加载 prompt 成功，response 写入 stdout 时 pipe 断 | **转 no_agent 脚本** |

## 适用条件

适合转 no_agent 的检查类 cron job：
- 操作简单（3-5 行 shell 命令即可完成检查，如 gbrain list、grep 日志、ls 目录）
- 输出格式固定（表格或固定结构 markdown）
- 不需要 LLM 分析或自然语言摘要
- 已有大量同类型 no_agent 脚本在系统中稳定运行（60+ job）

## 不适用条件

需要 LLM 判断/总结/分析的 cron job（如 plan-b agent 自动决策、cron-heal-watcher 深度巡检），仍应保持 LLM-driven 模式，考虑加宽 timeout 或增加重试。
