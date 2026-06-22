# agentTurn Cron Dispatch Failure: 空 HERMES_CRON_JOB 诊断

> 2026-06-18 21:30 CST 实战：`a8fc70e87d0d`（评分效果验证-闭环）调度到 default profile 而非目标 qingshe profile。

## 场景

cron job 配置：
- job_id: `a8fc70e87d0d`
- name: 评分效果验证-闭环
- agentId: `qingshe`（目标 profile；**2026-06-21 合并后改为 `baihu`**）
- schedule: `30 21 * * 1-5`（工作日 21:30 CST）
- payload.kind: `agentTurn`
- last_run_at: `2026-06-17T21:30:47`（周三）
- next_run_at: `2026-06-19T21:30`（周五）—— 跳过周四

实际结果：2026-06-18 21:30（周四）session 启动但所有 CRON env 变量为空，落在 default profile。

## 诊断过程

### 步骤 1：检查环境变量

所有 HERMES_CRON_* 环境变量为空。这是异常信号——即使没有 job ID env，其他 CRON 变量也应被设置以指示 cron 上下文。

### 步骤 2：jobs.json 调度匹配

当前时间 `2026-06-18 21:30 CST`（周四，工作日），匹配 job `a8fc70e87d0d`（评分效果验证-闭环）：
- schedule: `30 21 * * 1-5`
- agentId: `qingshe`（非 main）
- payload.kind: `agentTurn`
- last_status: "ok"（周三执行正常）
- next_run_at: `2026-06-19T21:30`—— 跳过周四

### 步骤 3：output 目录验证

`cron/output/a8fc70e87d0d/` 最新文件为 `2026-06-17_21-30-47.md`（周三），无周四文件。

### 步骤 4：根因定位

scheduler 固定加载 default `config.yaml`（scheduler.py L1582-L1588），不读取 `agentId` 字段。`agentTurn` job 无论设什么 `agentId` 都始终在 main profile 运行。本 case 中 dispatch 失败后 session 启动但无 job context。

## 根因

Hermes cron scheduler 的 `run_job()` 固定加载 main/default config。`job.get("agentId")` 在整个 scheduler LLM agent 路径中从未用于 profile 切换。详见 `hermes-multi-role-system/SKILL.md` §"⚠️ Cron agentId 路由陷阱"。

## 处理建议

| 方案 | 适合 | 操作 |
|------|------|------|
| A. 转 no_agent | 纯脚本 job（无 LLM 推理） | `payload.kind: "noAgentScript"` |
| B. 手动补跑 | 恢复型，主公立即需要结果 | `hermes --profile <target> chat -q "$(cat /tmp/brief.md)"` |
| C. 接受跳过 | 非关键任务 | 等下次 schedule 自然触发 |

> **2026-06-21 角色合并更新**：原 `qingshe` profile 已物理合并进 `baihu`（详见 `hermes-routing-brain/SKILL.md` 头部说明）。本 case 实际目标 profile 已是 `baihu`，手动补跑命令：
> ```bash
> hermes --profile baihu chat -q "$(cat /tmp/brief.md)" --yolo
> ```

## 复发记录

| 日期 | 现象 | 备注 |
|------|------|------|
| 2026-06-18（周四） | 首次记录，next_run_at 跳到 06-19 | 本文件原始案例 |
| 2026-06-22（周一） | 复发，next_run_at 跳到 06-23；output dir 最后一次更新仍是 06-19 | 大象按 SKILL.md 协议输出 5/5 指纹诊断 + 三方案建议；未擅自触发 baihu 补跑（避免与 22:00 任务撞车） |

**结论**：本 bug 持续 4 天无自愈迹象；根治需方案 A（转 no_agent）或 scheduler 代码层修复（`scheduler.py` L1588 后加 profile config 深合并）。临时靠方案 B 手动补跑不可持续。

## 大象侧标准处置（cron 醒来但无 job context 时）

按 `SKILL.md` §"Cron 会话诊断"协议：

1. **不返回 `[SILENT]`**（不是"无任务"，是有任务但路由失败）
2. 输出 5/5 指纹诊断表（env / 时间 / agentId / kind / output 目录）
3. 列三方案（A/B/C）+ 推荐路径
4. 不擅自派 baihu——避免与即将触发的下一个 cron 撞车；补跑权交主公

参考输出格式：

```
📋 **Cron 21:30 调度异常诊断（YYYY-MM-DD 周X）**

## 命中指纹（5/5 全确认）
| 检查项 | 实测值 | 状态 |
|---|---|---|
| HERMES_CRON_JOB env | 空 | ✅ 异常 |
| 当前时间 vs cron expr | ... | ✅ 匹配 |
| agentId | <非 main> | ✅ 路由目标错位 |
| payload.kind | agentTurn | ✅ 命中 |
| output/<id>/ 今日新文件 | 无（最近 ...） | ✅ 缺漏 |
| next_run_at | <跳过今天> | ✅ 排班跳过 |

## 任务实质 / 今日影响 / 建议处置（方案 1/2/3）
```
