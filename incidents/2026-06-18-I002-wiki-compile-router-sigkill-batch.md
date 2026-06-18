# Incident I-002 — Wiki 增量路由编译窗口 SIGKILL 集群批量修

> **状态**：open
> **创建时间**：2026-06-18 ~09:00
> **严重度**：P1（6 个 wiki 编译窗口受影响，但失败可补跑，不阻塞主公日常）
> **触发指令**：主公 2026-06-18 看到 05:20 cron exit -9 通知后明示"直接立项修叭"
> **关联 reference**：`hermes-cron-ops/references/wiki-compile-router-cron-cluster-sigkill-2026-06-18.md`（I-001 同模式）

---

## 1. 一句话结论

**05:20 cron 连续 2 次 SIGKILL（5:24 rc=1 + 7:58 rc=-9），0 真实产出，立项批量修 6 wrapper 集群。**

---

## 2. 事实链

### 2.1 时间线

| 时刻 | 事件 | 证据 |
|---|---|---|
| 05:20:00 | 05:20 cron 触发（`schedule: 20 5 * * *`） | `jobs.json` |
| 05:24:09 | 05:20 cron 跑完，**rc=1** / duration=213s / run_log 0 字节 / output=(empty) | `cron/output/821e3498-.../2026-06-18_05-24-09.md` |
| ~05:24-07:56 | 大象首勘（pitfall 19 模式识别）→ 决策补跑 | (本次 session 不再重复勘察) |
| 07:56:35 | 派补跑（`cronjob run`） | `jobs.json` last_run_at 第一次 |
| 07:56:55 | wrapper mktemp 末尾 `XXXXXX` 合法模板（实测 `2IY57U` 真随机串） | wrapper line 13 |
| 07:58:06 | 补跑 SIGKILL，**rc=-9** / run_log 0 字节 | `cron/output/821e3498-.../2026-06-18_07-58-06.md` |
| 08:00 | 大象 08:00 收口汇报：2 次 SIGKILL + 决策"等 09:20 自然触发作第 3 次观察" | (主公 08:00 飞书推送) |
| 09:00~ | 主公 09:00~ 看到 05:20 cron 失败通知 → 明示"直接立项修" | (本次主公指令) |

### 2.2 真伪产出权威指针

| 检查项 | 结果 | 判定 |
|---|---|---|
| `finance/compiled/` mtime | 最早 6/18 01:23（01:20 cron 跑）+ 6/17 22:24 | **05:20 cron 0 新增** |
| `state/compile_plans/*.json` (7:56 补跑 5 个) | `ok=None + plan_summary={}` | **plan 写但内容空** = SIGKILL 在 plan_summary 计算时截断 |
| `wiki_compile_router_cron.log` (2.3MB 累积) | 7:57 子任务 `returncode: -9` + 后续 "scored 2259 groups" 戛然而止 | 评分中段被杀 |
| 09:20 cron 状态 | `last_run_at=None` (next_run_at 09:20:00 还没触发) | **自然观察机会** |

### 2.3 SIGKILL 分诊（pitfall 8b）

| 家族 | 判定 | 证据 |
|---|---|---|
| 家族 A：0 字节 + 启动期 | ✗ | wrapper 用了合法 mktemp（line 13 `XXXXXX` 末尾无后缀），实测生成 `2IY57U` 真随机串 |
| 家族 B：非零字节 + 运行中段 | **✓** | 7:58 补跑 run_log 非 0 字节（214 字节含 11 行 status=failed 摘要）；wiki_compile_router_cron.log 7:57 评分中段 `returncode: -9` |
| 家族 C：mktemp File exists 字面路径 | ✗ | mktemp 模板合法 + 残留文件 ls 出来空（本次未产生字面 `XXXXXX.sh` 残留） |

### 2.4 jettison vs bug 鉴别（pitfall 18）

| 检查项 | 结果 | 判定 |
|---|---|---|
| `log show --predicate 'eventMessage CONTAINS "jetsam" OR ... Ignoring jetsam'` (5:15-8:05) | **空** | 非 launchd jettison 风暴 |
| `kern.memorystatus_vm_pressure_level` | 1（正常） | 非运行期 OOM（post-mortem） |
| `finance/compiled/` mtime 早于 cron 触发 | ✓ 0 新增 | 0 真实产出 |
| forward.log / 业务日志戛然而止在 sleep/IO | N/A (wiki_compile_router 是 CPU 评分 + 多次 LLM 调用) | **H1 待评估** |

### 2.5 根因排序（待朱雀确认）

| 候选 | 概率 | 证据 | 备注 |
|---|---|---|---|
| **R1 macOS 进程管理 SIGKILL**（非 jettison） | ~50% | launchd log show 空 + 评分中段 + rc=-9 | runningboard 杀 LLM 子进程，但 log show 范围漏掉 |
| **R2 Python 子进程 memory 峰值** | ~30% | 2259 groups + 高 parallel/tier 计算 | post-mortem pressure_level=1 不能完全排除运行期峰值（pitfall 13） |
| **R3 launchd 机会性 SIGKILL** | ~10% | runningboardd 持续 Ignoring jetsam update | 弱信号 |
| **R4 脚本 bug / 死锁** | ~5% | wiki_compile_router.py 697 行 + 并发 + subprocess | 弱 |
| **R5 mktemp 陷阱** | ~0% | 模板合法 + 残留空 | 排除 |

---

## 3. 已排除假设

- ✗ **mktemp 字面路径坑**（pitfall 8a）：wrapper line 13 模板 `XXXXXX` 末尾无后缀，合法 mktemp；残留文件 ls 空。
- ✗ **launchd jettison 风暴**（pitfall 18）：5:15-8:05 `log show jetsam` 空，无 `service inactive: <hermes service>` 连发，区别于 23:09 huben-forward-final。
- ✗ **post-mortem OOM**（pitfall 13 提醒）：pressure_level=1 但仅作辅助；H2 仍待朱雀验证运行期内存峰值。
- ✗ **silent 误报**（pitfall 12）：output .md 明确 "Script exited with code 1/-9"，非 silent 误报。

---

## 4. 待评估假设

- **H1**: 家族 B SIGKILL 来自 macOS 进程管理（runningboard / 子进程配额 / 调度器），launchd log show 范围未覆盖。验证方法：朱雀出方案时跑 `log show --predicate 'process == "runningboardd"' --last 4h` + `dtrace` 锁定 sender。
- **H2**: Python 子进程在评分 2259 groups + LLM 并行调用阶段 memory 峰值超阈值。验证方法：朱雀在 wiki_compile_router.py 三处关键点加 `ru_maxrss` 打印（pitfall 14 A2 模板），下次 SIGKILL 时定位被杀阶段。
- **H3**: wiki_compile_router.py 697 行中潜在 bug（subprocess 死锁 / 资源耗尽）。验证方法：朱雀读 `wiki_compile_router.py` + `skills/rainevo/wiki_manager/compile.py` 主循环 + 异常处理。

---

## 5. 派工 Brief 草稿（朱雀）

### 5.1 任务

出**6 wrapper 批量修方案**——A1 SIGKILL 自动重试模板（pitfall 14 模板），覆盖：
- `4f870ad3-cf6e-427f-b49b-37b17f24196a.sh` (01:20)
- `821e3498-85a2-40e3-b145-5a3b8e78c292.sh` (05:20)
- `715139d4-f863-432c-9686-c764148425ed.sh` (09:20)
- `bed995a5-962f-4a80-933e-7ba9b466f7e9.sh` (13:20)
- `f0533c96-c285-4a78-a46f-5e5700b93e64.sh` (17:20)
- `9a016110-cf1b-43c9-acd4-00afaff68588.sh` (21:20)
- `wiki-route-22-20-final.sh` (22:20, 全等级路由)

### 5.2 目标 profile

`zhuque` (config.yaml 验证: model.default=glm-5.2 / provider=zai / fallback=openai-codex gpt-5.5 / disabled_toolsets 验证)

### 5.3 入口命令

```bash
cat > /tmp/zhuque_I002_brief.md <<'BRIEF_EOF'
... (朱雀 brief 内容) ...
BRIEF_EOF
hermes --profile zhuque chat -q "$(cat /tmp/zhuque_I002_brief.md)" --yolo --cli -Q > /tmp/zhuque_I002_out.log 2>&1
echo "DONE exit=$?" >> /tmp/zhuque_I002_out.log
```

### 5.4 9:20 cron 不取消

`last_run_at=None` → `next_run_at=2026-06-18T09:20:00+08:00` → 让自然触发作第 3 次观察（pitfall 19 铁律）。朱雀出方案时**先读 `cron/output/715139d4-.../2026-06-18_09-*.md`** 验证 9:20 跑结果。

---

## 6. 大象自检

- ✗ 不写代码（write_file / patch 不动业务代码）
- ✗ 不跑业务脚本（不跑 `wiki_compile_router.py` 也不补跑 05:20）
- ✗ 不 commit
- ✗ 不预设根因（H1/H2/H3 待朱雀验证）
- ✓ 事实链已采集（5 个数据源对账）
- ✓ 5 段式立项文档已落
- ✓ 朱雀 profile config 已校验
- ✓ 派工 brief 草稿已就绪
- ✓ 主公 2026-06-15 选 A 默认落地（朱雀方案 → 大象派青龙执行）

---

## 7. 下一步选项

**主公已明示"直接立项修"**——按主公 2026-06-15 选 A 默认落地：

1. **大象派朱雀**（已就绪，brief 在 §5.3）→ 朱雀出 4 项输出（根因 + A/B/C 方案 + 验证设计 + 派青龙清单）→ PLAN_READY
2. **大象派青龙**（按朱雀方案）→ 6 wrapper 批量改 + review_gate + commit
3. **大象 2 件套验收** → 立项文档 status=open（观察期内不改）
4. **Crystallize 收口**（pitfall 53）→ domain=infra → 5 条结论含根因 + 治理 + 推广

---

## 8. 关键不变量

- 立项文档 status=open（观察期内不改）
- 大象不 commit 业务改动（gates.md 第 96 行）
- 9:20 cron 不取消（让自然跑）
- 修法只动 wrapper，不动 wiki_compile_router.py
- 不写 wrapper while 循环（防叠跑）
- A1 重试最多 1 次（pitfall 14 铁律）
- commit 段硬约束：每个 wrapper 独立 commit（不推荐，6 个 cron 集群用 1 个 commit 更合理；朱雀出方案时确认）
- 观察期 1 周（5 个交易日 cron 执行）→ ≥3 次 SIGKILL 0 误伤才标志"批量修成功"
