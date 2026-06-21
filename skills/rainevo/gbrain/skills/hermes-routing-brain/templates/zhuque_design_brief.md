# 朱雀设计方案 Brief 模板

> 派工给朱雀 (zhuque) profile 做**统一设计方案 / 代码重构设计 / 多优化项合并落地**时使用。不同于 `zhuque_research_brief.md`（SIGKILL/根因调查专用），本模板用于已明确范围、需朱雀出具体实现方案的设计型任务。
>
> Brief 写到 `/tmp/zhuque_design_<scope>_brief.md`，启动命令：
>
> ```bash
> hermes --profile zhuque chat -q "$(cat /tmp/zhuque_design_<scope>_brief.md)" --yolo
> ```
>
> 配合 `terminal(background=true) + notify_on_complete=true` 跑。

---

## 何时用此模板 vs 根因研究模板

| 维度 | 设计方案（本模板） | 根因研究（原始模板） |
|------|--------------------|---------------------|
| 触发场景 | 主公明确要落地多项优化/重构/新能力 | 任务失败/报错/行为异常需复盘 |
| 已知信息 | 范围、目标代码、每项要改什么明确 | 现象已知，根因未知 |
| 输出核心 | 代码 diff + 合并策略 + 执行 brief | 根因定位 + 修复方案 |
| 证据类型 | 目标文件全量代码 + 需求说明 | 日志/crash trace/launchd 命令/jobs.json |
| 终态标记 | `DESIGN_READY` | `ROOT_CAUSE_FOUND` / `INCONCLUSIVE` |

---

## Brief 骨架

```markdown
# 朱雀设计方案 Brief — <scope> <topic> 统一设计方案（YYYY-MM-DD HH:MM）

## 目标
<一句话：为 <scope> 的 <N> 项优化输出统一实现方案，含设计、代码 diff、合并策略和派青龙执行 brief>

## 背景
- <当前模块概述：文件名、行数、功能定位>
- <当前运行状态：已激活/已配置、已验证>
- <谁确认的：主公确认全部落地>

## 方案清单（逐项）

**#N <标题>（<优先级>）**
- 现状：<当前代码行为描述>
- 改进方向：<期望行为>
- 关键代码段：<当前代码中需修改的片段>

...（重复 2-N 项）

## 关键证据

1. **目标文件**：`<绝对路径>`（行数+字节数）
2. **配套文件列表**：<所有可能需改动的文件>
3. **当前运行配置**：<相关配置段，如 memory.provider>

## 要求（5 段必填输出）

1. **统一设计方案** — 每项的设计思路、关键代码段、是否可独立落地
2. **合并建议** — 哪些项可合并实现（减少代码冲突）、落地顺序建议
3. **风险边界** — 不改范围外文件
4. **验证设计** — fresh verification 命令 + 期望输出
5. **派青龙执行 brief**（9 字段含 scope/risk_tier/allowed_files/forbidden_files/implementation/verification/source_gate/no_commit_reason/final_output + 完整代码 diff 或 patch）

## 边界（朱雀硬约束）
- 不改 provider/key/权限/config.yaml/`.env`/cron
- 不改其他 profile 配置
- 不要执行任何 fix — 只输出方案、代码 diff/patch 和派青龙 brief
- 不要 commit / 不要外部副作用
- 派给青龙的 brief 必须可直接 `hermes --profile qinglong chat -q "$(cat ...)" --yolo` 用

## 输出格式
- stdout 终态：`DESIGN_READY`
- 回包含：每项设计 + 代码 diff + 整体合并建议 + 派青龙 9 字段执行 brief
```

---

## 启动命令核对清单

- [ ] brief 已 write_file 到 `/tmp/zhuque_design_<scope>_brief.md`
- [ ] brief 内**不含 `***` placeholder**（markdown 渲染会把 `***` 当粗斜体开始截断命令）
- [ ] 派工命令用文件 + `cat`（**不用** heredoc 嵌 `$(...)`）：
  ```bash
  hermes --profile zhuque chat -q "$(cat /tmp/zhuque_design_<scope>_brief.md)" --yolo
  ```
- [ ] `terminal(background=true) + notify_on_complete=true`
- [ ] 所有目标文件已 read_file 获完整代码，在 brief 的"关键证据"段提及

---

## 填写示例

### Rainevo Provider 8 项优化（典型设计任务）

**目标**：为 `plugins/rainevo/__init__.py`（545 行）的 8 项代码优化输出统一实现方案

**方案清单（摘录）**：
```
#1 sync_turn 保序修复（P0）
- 现状：_sync_thread.join(timeout=5.0) — 超时后放弃等待，新线程覆盖写入
- 改进方向：pending_queue + 单 worker 或 exclusive lock + 完整等待

#4 prefetch 智能限流（P1）
- 现状：每轮都触发 prefetch 查询
- 改进方向：5min dedup cache + 空结果指数退避
```

**关键证据**：
1. `/Users/loyuruan/.hermes/plugins/rainevo/__init__.py`（545 行，19KB）
2. `/Users/loyuruan/.hermes/plugins/rainevo/cli.py`（110 行）

**输出**：
- stdout: `DESIGN_READY`
- 每项独立 diff + 整体合并策略 + 9 字段执行 brief
