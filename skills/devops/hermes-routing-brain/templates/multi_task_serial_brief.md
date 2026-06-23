# 多任务串行 Brief 模板

> 适用场景：派**同一个 profile** 串行执行 N 个相关任务（N=2-5）。每任务独立 review_gate + commit，失败不阻塞后续。
> 首次落地：2026-06-23 段子群多主题情报 → 玄武 3 项 wiki 深度编译。

## 与其他 brief 模板的边界

| 模板 | 任务数 | profile | 适用场景 |
|---|---|---|---|
| `brief.md` (9 字段) | 1 | 任一 | 执行类任务，scope 清晰 |
| `fix_brief.md` | 1 | 青蛇/青龙/玄武 | bug / cron 错误修复 |
| `zhuque_research_brief.md` | 1 | 朱雀 | 根因研究 / 方案设计 |
| `multi_task_serial_brief.md`（本模板）| 2-5 | 玄武/青龙 | 同 profile 关联主题串行 |
| 多次单派 | ≥4 step | 朱雀+青龙 | L4 复杂任务走 `dispatch-task-decomposition-2026-06-22.md` |

**为什么 N=2-5**：主公偏好"避免一次性派 N≥5"（`rules/routing.md`）。N=2-5 是合适范围，>5 拆多次单派。

## Brief 骨架

```markdown
# <标题> Brief — <N> 项串行 follow-up

> 派工人：大象 | 日期：YYYY-MM-DD | 角色：<profile>
> 依据：<主公裁决 / 计划文档 / 业务需求>

## 输入

- 原始资料 raw：`<绝对路径>`
- 已有 compiled：`<绝对路径>`（如有）
- 关键参考：<SKILL.md / 计划文档路径>

## <N> 项任务（严格串行，不并发；每项独立 review_gate + commit；不允许跳项或合并）

### 任务 1：<短主题>（~<min>min）

- **标的清单 / 输入素材**：...
- **输出路径**：`<绝对路径>`
- **内容要求**：
  - <要点 1>
  - <要点 2>
- **commit 信息**：`type(scope): <msg>`

### 任务 2：<短主题>（~<min>min）
...

### 任务 N：...

## 执行规则

1. **串行**：任务 1 → review_gate → commit → 任务 2 → ... 不允许交叉或并发
2. **每项独立 commit**：commit hash 写回"输入"对应表格（追加，不覆盖）
3. **fresh verification**：每项写完后立刻 grep 关键章节存在再 commit
4. **失败不阻塞**：单任务失败不阻塞后续；失败任务报大象重派
5. **<任务特定规则，如 fxbaogao 失败 N 次停>**
6. **超 <N>min 无 trace**：暂停，报大象

## 边界（红线）

- ❌ <禁止项 1>
- ❌ <禁止项 2>
- ✅ <允许项 1>

## 回报格式（每项完成时 1 行）

```
[任务 N: <主题>] ✓ commit=<hash> path=<路径> 耗时=<min>min
```

最终汇总（末尾）：

```
=== <标题> 汇总 ===
任务1: <hash>  任务2: <hash>  ...  任务 N: <hash>
总耗时: <min>min  全部✓ / 部分✗
```

## 完成路径

直接回执到大象当前会话（默认 origin）。无需额外推飞书。

开始执行。
```

## 派工命令

```bash
# 1. 写 brief 到 /tmp
cat > /tmp/<profile>_brief_<date>.md <<'BRIEF'
<上面骨架填充>
BRIEF

# 2. 后台 + notify_on_complete（单条 brief 派 N 个串行任务，适合 60-180min 总耗时）
terminal(background=true, notify_on_complete=true):
  cd ~ && hermes --profile <profile> chat -q "$(cat /tmp/<profile>_brief_<date>.md)" \
    2>&1 | tee /tmp/<profile>_execution.log
```

## 必带元素自检

派工前确认 brief 包含：

- [ ] 输入路径（raw + compiled 都有）
- [ ] 每任务：标的 / 输出路径 / 内容要求 / commit 信息
- [ ] 串行约束（不允许并发/跳项/合并）
- [ ] 每任务独立 commit（与"单独 commit 4 件套"对齐）
- [ ] 边界红线（allowed / forbidden 逐项）
- [ ] 失败不阻塞 + 失败报大象
- [ ] 超时阈值 + 报大象
- [ ] 回报格式（每项 1 行 + 汇总）
- [ ] 完成路径（默认 origin，不推飞书）
- [ ] 任务特定规则（fxbaogao 重试上限 / API 限流处理等）

## 第一次落地案例

**段子群每日总结 2026-06-23**（`/tmp/xuanwu_brief_duanzi_2026-06-23.md`）：

- 3 项串行：液冷 Q3 拐点 / 钠电 1-100 爆发 / 磷矿战略资源化
- 每项 30-60min，总耗时 90-180min 合理
- profile：xuanwu；载体：terminal(background=true, notify_on_complete=true)
- 输出归入 `compiled/<industry>/`（6-22 计划 Q2 裁决，不走隔离区）

详见 `references/user-raw-intel-ingestion-2026-06-23.md`。
