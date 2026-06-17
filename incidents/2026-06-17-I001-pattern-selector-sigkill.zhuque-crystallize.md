---
incident_id: 2026-06-17-I001
crystallize_author: 朱雀(zhuque, glm-5.2)
crystallize_created_at: 2026-06-17T20:05+08:00
crystallize_status: READY_FOR_DAXIANG_DISPATCH
target_executor: 青龙(qinglong) — 由大象(main)派工
based_on_commits: [55b4f8ae, 97c6f78d, 7e3d7857]
---

# 形态选股 cron SIGKILL — 朱雀 Crystallize 方案

> 本文档是朱雀（研究/方案角色）的产出，**不含任何已执行的改动**。所有 diff 方向供青龙落地，每项均含验证标准与回滚路径。
> 依据：立项登记 + 朱雀方案 + 3 个已落地 commit（55b4f8ae / 97c6f78d / 7e3d7857）+ hermes-cron-ops SKILL.md 现状勘察。

---

## 0. 结论速览（TL;DR）

1. **大部分知识已在事件响应中实时沉淀**：SKILL.md §8a（mktemp 根因 + I001 变体）、§8b（exit -9 家族 A/B 分裂 + R1/R2/R3 根因排序）、§12（silent 误报排查流程）、§13（post-mortem 快照认知陷阱）、§14（SIGKILL 三件套 A1/A2/A3 完整模板）—— 五个章节在实战中已写入，质量高，不需重写。

2. **但有 3 个收尾缺口必须补**（否则知识库有误导性）：
   - **缺口 1（CRITICAL）**：SKILL.md §8b / §13 / §14 三处引用 `references/incidents-2026-06-17-I001-pattern-selector-sigkill.md`，**该文件不存在**（悬空引用 ×3）。
   - **缺口 2（CRITICAL）**：SKILL.md §7「mktemp 修复现状不完整」写"未修：~30 个"，**实际全仓 41 个已修完**（commit 97c6f78d）——过时知识会误导排查方向。
   - **缺口 3（HIGH）**：SKILL.md §8a 根治行写"立项派朱雀出方案 + 青龙执行"，**已落地**——状态未更新。

3. **2 个建议补**（提升完整性，非阻塞）：
   - §12 silent 误报：应补注 commit 55b4f8ae 已对全仓 45 个 wrapper 加了 success-path echo（wrapper 层缓解），与 §12 推荐的 runner 层修复是不同层。
   - 立项文档收口：当前停在"open"，需补执行回执 + 观察期 + 关闭条件。

4. **3 个可选不做**（低 ROI / 已覆盖）：
   - 立项标准模板（item e）：nice-to-have，incidents/ 目录已有 I-001 可作非正式参照。
   - psycopg v2/v3 兼容性 reference（item g）：仅在第二期 B-perf 落地时才需要，当前未触发。
   - routing-brain 加 I-001 案例（item h）：routing-brain 已有完整治理模型 + 47 个 Pitfall，I-001 是验证而非新知。

5. **本期 Crystallize = 补 3 个必须缺口 + 2 个建议补 + 立项文档收口**。不含任何代码逻辑改动，全是文档/状态更新，风险极低。

---

## 1. 已落地改动全景（3 commit 精确清单）

### commit 55b4f8ae — wrapper success 路径 echo 状态（silent 误报消除）

| 维度 | 内容 |
|---|---|
| 改动 | 全仓 45 个 `scripts/cron/no_agent/*.sh` 的 success 路径（`rc==0`）加 `echo status=ok` + output_tail 块（每文件 +13 行） |
| 解决 | no_agent 任务成功时 stdout 非空 → cron runner 标 `status=ok` 而非 `silent (empty output)` |
| 关联 SKILL | §12 silent 误报（wrapper 层缓解，非 runner 层根治） |
| 影响范围 | 45 个 wrapper（全仓 no_agent） |

### commit 97c6f78d — B-mktemp 批量根治

| 维度 | 内容 |
|---|---|
| 改动 | 41 个 wrapper mktemp 模板 `.XXXXXX.sh` → `.XXXXXX`（X 放末尾、去后缀） |
| 附带 | `skills/devops/hermes-cron-health-watcher/SKILL.md` heal_state 废弃标注（`state/cron_health.json` + `cron_heal_state.json` 自 2026-06-13 起停更，不可信） |
| 附带 | session-archive schedule 修复（jobs.json, gitignored） |
| 解决 | 切断"SIGKILL → 字面残留 → 下次 File exists → 0 字节"级联（R3） |
| 关联 SKILL | §7（过时）、§8a 根治行（过时） |
| 影响范围 | 41 wrapper + 1 skill |

### commit 7e3d7857 — 形态选股韧性（A1/A2/A3）

| 维度 | 内容 |
|---|---|
| A1 | `9552b781...sh` wrapper 加 SIGKILL 重试块（`rc==-9` → sleep 30 → 重试 1 次），+10 行 |
| A2 | `pattern_selector.py` 三处 `[STAGE] rss=... elapsed=...` 分阶段日志，+12 行 |
| A3 | `pattern_selector.py` SIGTERM handler（对 SIGKILL 无效，仅留痕） |
| 解决 | 偶发 SIGKILL 自愈 + 下次失败能定位阶段 |
| 关联 SKILL | §14 SIGKILL 三件套（已完整记录模板） |
| 影响范围 | 1 wrapper + 1 python（仅形态选股） |

### 验收状态（大象 19:46）

- bash `bash -n` 语法全过（41+45+2 文件）
- `grep -lE 'mktemp.*\.XXXXXX\.sh' scripts/cron/no_agent/*.sh` 干净（无旧模板残留）
- review_gate PASS

---

## 2. 知识沉淀清单（逐项 a-h 评估）

### a) mktemp 模板坑 → **必须补（§7 + §8a 状态更新）**

| 维度 | 评估 |
|---|---|
| 当前 SKILL 位置 | §8a（根因 + I001 变体）、§7（修复现状） |
| 已沉淀质量 | §8a 根因 + fingerprint + 应急 + I001 变体补充：**高质量，不需重写** |
| 缺口 1 | §7 写"未修：`huben-forward-final.sh` + 其他 ~30 个"——**已过时**（全仓 41 个 + 2 个 huben = 全修完） |
| 缺口 2 | §8a 根治行（line 159）写"立项派朱雀出方案 + 青龙执行"——**已落地**（commit 97c6f78d） |
| 决策 | **必须补**：§7 改为"全仓已根治"+ commit ref；§8a 根治行改为"已根治 commit 97c6f78d" |
| 风险 | 不改 = 下次排查时大象按 §7 "未修" 判断 → 误以为还有 mktemp 隐患 → 浪费排查时间 |

### b) silent 误报坑 → **建议补（§12 加 wrapper 层缓解注记）**

| 维度 | 评估 |
|---|---|
| 当前 SKILL 位置 | §12（问题描述 + 排查流程 + 修复建议） |
| 已沉淀质量 | §12 排查流程（查产出文件 → last_delivery_error → stderr → raw 数据）：**高质量** |
| 55b4f8ae 的关系 | §12 推荐"cron runner 改 status file 判定"（**runner 层**，未做）；55b4f8ae 做的是"wrapper success 路径 echo status=ok"（**wrapper 层**，已做）——**不同层、互补** |
| 决策 | **建议补**：§12 加一段"wrapper 层缓解已落地（55b4f8ae）"——说明全仓 45 个 wrapper 成功时 echo status=ok，大部分 no_agent 任务不再 silent；但 runner 层综合判定（stderr + delivery + 产出文件）仍推荐，因 wrapper 本身可能崩溃不 echo |
| 风险 | 不补 = §12 读者不知道已有 wrapper 层缓解，可能重复"修复" |

### c) launchd 偶发 SIGKILL（非 OOM）→ **已充分沉淀，无需补 SKILL**

| 维度 | 评估 |
|---|---|
| 当前 SKILL 位置 | §8b（家族 A 启动期 + 家族 B 运行期，含 R1/R2/R3 根因排序 + 诊断步骤 + 升级阈值） |
| 已沉淀质量 | 家族 A/B 分裂 + 三候选根因 + 似然排序 + dtrace 诊断 + 升级阈值：**极高质量** |
| 决策 | **无需补 SKILL**。唯一缺口是 §8b 引用的 reference 文件不存在（见缺口 1） |
| 备注 | 本次事件扩展了"运行期变体"（家族 B），已在 §8b + §13 完整记录 |

### d) 长跑 cron 韧性模式（A1/A2/A3）→ **已充分沉淀，无需补 SKILL**

| 维度 | 评估 |
|---|---|
| 当前 SKILL 位置 | §14（SIGKILL 三件套 A1/A2/A3 完整模板 + 可推广条件 + 反例信号 + 不变量） |
| 已沉淀质量 | A1 bash 重试模板 + A2 RSS 日志 + A3 SIGTERM handler + 推广条件 + 反例信号：**极高质量**，可直接复用 |
| 决策 | **无需补 SKILL**。Brief 问"是否新增 §长跑 cron 韧性模板"——§14 已是该模板 |
| 备注 | A1 推广到其他长跑 cron 的决策树已在 §14 "可推广条件"（lines 259-262），观察期结束后按条件执行 |

### e) 立项模板 → **可选不做**

| 维度 | 评估 |
|---|---|
| 当前状态 | 无标准模板；I-001 立项文档（大象起草）+ 朱雀方案 + 本 crystallize 文档构成非正式三件套 |
| 决策 | **可选不做**。理由：(1) incidents 频率低（本周首例），过早建模板可能过度工程化；(2) I-001 三件套（登记 → 方案 → crystallize）本身可作非正式参照；(3) 如未来 incidents 频率上升（≥1/月），再建标准模板 |
| 备注 | 如要做：在 `incidents/README.md` 写"立项三件套命名规范 + 字段清单"即可，不需 skill 化 |

### f) A1 推广决策点 → **已覆盖，写入立项文档观察期即可**

| 维度 | 评估 |
|---|---|
| 当前 SKILL 位置 | §14 "可推广条件"（lines 259-262）：单 wrapper 验证 ≥1 周 + 0 次 SIGKILL 或被自愈 + review_gate 跑过 |
| 决策 | **无需补 SKILL**。推广决策树写入本 crystallize 文档 §4 观察期管理（下方）+ 立项文档收口章节即可 |

### g) psycopg2/v3 兼容性陷阱 → **可选不做（第二期 B-perf 时再做）**

| 维度 | 评估 |
|---|---|
| 当前状态 | 朱雀方案 §B-perf 提到（pattern_selector.py 用 psycopg v3，calc_pnl_score_detail 期望 psycopg2 连接）；SKILL §11 覆盖了 import scoping 陷阱（局部 import），但未覆盖 v2/v3 类型不兼容 |
| 决策 | **可选不做**。理由：(1) 本次未触发（仅插 print，未透传 conn）；(2) 仅在第二期 B-perf（原型模型缓存 / 批量扫描）落地时才需要；(3) 提前建 reference 可能因信息不全而误导 |
| 备注 | 如 B-perf 立项：在 B-perf 的朱雀方案中必含"psycopg v2/v3 边界"专节，届时沉淀到 SupremeFormless skill 或 hermes-cron-ops reference |

### h) "大象立项 → 朱雀出方案 → 青龙执行"链式治理 → **可选不做**

| 维度 | 评估 |
|---|---|
| 当前状态 | `skills/devops/hermes-routing-brain/SKILL.md` 已有完整治理模型（§难度判定 / §朱雀介入门槛 / §Brief 模板）+ 50 个 Pitfall；I-001 是该模型的验证案例 |
| 决策 | **可选不做**。理由：(1) routing-brain 已 1041 行 / 98KB，再加案例 ROI 低；(2) I-001 的治理链路（大象登记 → 朱雀方案 → 青龙执行 → 大象验收）是标准 L4 流程，无新 Pitfall；(3) huben-forward（坑 9）已是同类"连续失败 → 朱雀复盘"案例，结构相同 |
| 备注 | I-001 的治理价值已在 §8b/§13/§14 的"实战案例"指针中体现（一旦悬空 reference 补上） |

---

## 3. 立项文档收口结构（给立项登记文档追加的章节大纲）

当前立项文档 `2026-06-17-I001-pattern-selector-sigkill.md` 停在 §8"下一步"（status=open）。收口需追加以下章节：

### §9. 执行回执

```
| 阶段 | 角色 | commit | 文件数 | 内容 | 验证 |
|---|---|---|---|---|---|
| silent 误报消除 | 青龙 | 55b4f8ae | 45 wrapper | success 路径 echo status=ok | bash -n 全过 |
| B-mktemp 根治 | 青龙 | 97c6f78d | 41 wrapper + 1 skill + 1 jobs.json | .XXXXXX.sh → .XXXXXX | grep 干净 |
| A1/A2/A3 韧性 | 青龙 | 7e3d7857 | 1 wrapper + 1 py | SIGKILL 重试 + 阶段日志 + SIGTERM | review_gate PASS |
| 大象验收 | 大象 | — | — | bash 语法 + grep + review_gate | PASS 19:46 |
```

### §10. 观察期（1 周 / ≥5 个交易日）

- **起算**：2026-06-17 19:46（验收 PASS）
- **截止**：2026-06-24 18:57（第 5 个交易日形态选股执行后）
- **跟踪机制**：见本 crystallize 文档 §4
- **升级路径**：见本 crystallize 文档 §4 决策树

### §11. 关闭条件

满足以下**全部**条件 → status 改 closed：
1. 观察期内形态选股 ≥5 次执行，0 次 exit=-9 **或**偶发 exit=-9 被 A1 自愈（cron output status=ok）
2. 观察期内无 mktemp File exists 失败（`grep mktemp.*File.exists` 在 cron output 无命中）
3. 观察期内无 silent 误报（形态选股 cron output 非 silent，因 55b4f8ae echo status=ok）
4. A2 阶段日志数据已采集（cron.log 有 `[STAGE]` 行），可用于 R1 vs R2 判定

### §12. 本次未做但需跟踪的事项

| 事项 | 触发条件 | 升级路径 |
|---|---|---|
| **B-perf（缩窗）** | A2 日志显示 RSS 峰值高（偏向 R2） | 立项 I-002 → 朱雀出 B-perf 方案（原型模型缓存 + 批量扫描）→ 青龙执行 |
| **A1 推广** | 形态选股单点验证 ≥1 周 + 0 次 SIGKILL / 自愈无误伤 | 按 §14 可推广条件，推广到其他长跑 cron（需逐个评估，非批量） |
| **C watchdog** | 观察期内 ≥3 次 SIGKILL 且 A1 自愈失败 | 立项 → 朱雀评估 C 的 pre-flight + auto-retry daemon（可能不划算） |
| **dtrace 复现实验** | 需精确锁定 signal 发送者（R1 vs R2） | 需 sudo；在 18:45 时段手动跑 + dtrace 捕获；非紧急，可择期 |
| **runner 层 silent 根治** | §12 silent 误报在其他 wrapper 仍出现 | 立项 → 朱雀出 cron runner status 判定改进方案 |
| **crystallize 收尾** | 本 crystallize 方案落地后 | 大象收方案 → 派青龙执行 §4 清单 → 验收 → 立项文档 status=closed |

---

## 4. Crystallize 执行清单（给青龙）

> 朱雀不执行。以下为青龙落地清单。每项含：改哪个文件 / diff 方向 / 验证 / 回滚 / 优先级。
> 全部为文档/状态更新，无代码逻辑改动。

### 任务 C1 — 创建悬空 reference 文件【必须做 / P0】

**文件**：`skills/devops/hermes-cron-ops/references/incidents-2026-06-17-I001-pattern-selector-sigkill.md`（新建）

**原因**：SKILL.md §8b（line 178）/ §13（line 221）/ §14（line 267）三处引用此文件，但文件不存在。这是最严重的知识库缺陷——读者按指针找不到案例。

**diff 方向**（内容大纲，不写完整正文）：
- 这是一份**精简案例研究**（~150 行），不是立项文档/方案的副本
- 结构：
  1. 事件摘要（1 段：06-17 18:45 形态选股 SIGKILL，130s 运行中被杀，重跑成功）
  2. 指纹（exit=-9 / run_log 339B / Killed:9 / 无 traceback / mktemp X 未替换但非直接因）
  3. 根因三候选（R1 launchd ~45% / R2 瞬时 OOM ~30% / R3 mktemp 级联 ~10%直接+100%放大）
  4. 诊断关键认知（post-mortem 快照不能排除运行期瞬时 OOM → 交叉引用 §13）
  5. 治理四模块（A1 重试 / A2 RSS 日志 / A3 SIGTERM / B-mktemp 根治）+ 各自 commit ref
  6. 指针：立项文档路径 + 朱雀方案路径 + crystallize 方案路径（全在 incidents/）
- **不要复制全文**——reference 是"快速定位案例 + 指针到完整文档"，不是文档镜像
- 与现有 reference 风格对齐（看 `references/launchd-sigkill-0byte-run-log-2026-06-17.md` 的结构）

**验证**：
- `test -f skills/devops/hermes-cron-ops/references/incidents-2026-06-17-I001-pattern-selector-sigkill.md` 返回 0
- `grep -c 'incidents-2026-06-17-I001-pattern-selector-sigkill.md' skills/devops/hermes-cron-ops/SKILL.md` ≥ 3（三处指针不再悬空）
- 文件内容含 commit SHA（55b4f8ae / 97c6f78d / 7e3d7857）+ incidents/ 文档路径指针

**回滚**：`rm` 新建文件（纯新增，无副作用）

---

### 任务 C2 — 更新 §7 mktemp 修复现状【必须做 / P0】

**文件**：`skills/devops/hermes-cron-ops/SKILL.md`

**原因**：§7（line 151）写"未修：`huben-forward-final.sh` + 其他 ~30 个"——全仓已修完（commit 97c6f78d），过时知识误导排查。

**diff 方向**：
- 将 §7 全段改为："**mktemp 模板已全仓根治**（commit 97c6f78d, 2026-06-17）：全仓 43 个 no_agent wrapper（41 个本次修 + 2 个 huben 之前修）已统一为 `XXXXXX` 末尾模板。排查 mktemp File exists 错误时仍需 `grep mktemp ~/.hermes/scripts/cron/no_agent/*.sh` 确认当前状态——但预期不再有 `.XXXXXX.sh` 旧模板。残留文件清理仍需手动（trap 不清上轮残留）。"
- 保留"必须 grep 看当前 wrapper"的核心指导（仍有诊断价值），只改"未修"状态为"已根治"
- 加 commit ref 链接

**验证**：
- `grep '未修' skills/devops/hermes-cron-ops/SKILL.md` 在 §7 区域无命中（或上下文已改为历史描述）
- `grep '97c6f78d' skills/devops/hermes-cron-ops/SKILL.md` 有命中（commit ref 已写入）
- §7 仍保留"grep 看当前状态"的诊断指导（不丢失操作价值）

**回滚**：`git checkout` 该文件（单文件还原）

---

### 任务 C3 — 更新 §8a 根治状态行【必须做 / P0】

**文件**：`skills/devops/hermes-cron-ops/SKILL.md`

**原因**：§8a line 159 写"**根治**：批量改 wrapper 模板... 立项派朱雀出方案 + 青龙执行"——已落地。

**diff 方向**：
- 将 line 159 的"立项派朱雀出方案 + 青龙执行"改为"**已根治**（commit 97c6f78d, 2026-06-17）：全仓 41 个 wrapper 统一修为 `XXXXXX` 末尾模板，实测新格式每次生成唯一随机路径"
- 保留前面的"批量改 wrapper 模板 XXXXXX.sh → XXXXXX"描述（仍有"做了什么"的参考价值）

**验证**：
- `grep '立项派朱雀' skills/devops/hermes-cron-ops/SKILL.md` 在 §8a 区域无命中
- `grep '已根治.*97c6f78d' skills/devops/hermes-cron-ops/SKILL.md` 有命中

**回滚**：`git checkout` 该文件

---

### 任务 C4 — §12 加 wrapper 层缓解注记【建议做 / P1】

**文件**：`skills/devops/hermes-cron-ops/SKILL.md`

**原因**：§12 描述 silent 误报问题 + 推荐_runner 层_修复（未做），但未提及 55b4f8ae 已做的_wrapper 层_缓解。读者不知已有部分缓解。

**diff 方向**：
- 在 §12 "修复建议"段之前（或之后），加一段"**wrapper 层缓解已落地**（commit 55b4f8ae, 2026-06-17）：全仓 45 个 no_agent wrapper 在 success 路径（rc==0）echo `status=ok` + output_tail。这使大部分 no_agent 任务成功时 cron runner 标 `status=ok` 而非 silent。但 wrapper 本身崩溃（SIGKILL / 语法错）时仍 silent——runner 层综合判定（stderr + delivery + 产出文件）仍推荐做，二者互补。"

**验证**：
- `grep '55b4f8ae' skills/devops/hermes-cron-ops/SKILL.md` 在 §12 区域有命中
- §12 原有排查流程（查产出文件 → last_delivery_error → stderr → raw）不丢失

**回滚**：`git checkout` 该文件

---

### 任务 C5 — 立项文档收口（追加 §9-§12）【建议做 / P1】

**文件**：`incidents/2026-06-17-I001-pattern-selector-sigkill.md`

**原因**：立项文档停在 §8"下一步"（status=open），需补执行回执 + 观察期 + 关闭条件 + 未做事项。

**diff 方向**：
- 在文件末尾（§8 之后）追加 §9 执行回执 + §10 观察期 + §11 关闭条件 + §12 未做事项
- 内容直接采用本 crystallize 文档 §3 的大纲（已写好，照搬即可）
- frontmatter `status: open` 暂不改（观察期结束后才改 closed）

**验证**：
- `grep '§9\|## 9\|执行回执' incidents/2026-06-17-I001-pattern-selector-sigkill.md` 有命中
- `grep '观察期\|关闭条件\|未做' incidents/2026-06-17-I001-pattern-selector-sigkill.md` 有命中
- frontmatter 仍为 `status: open`（观察期内不改）

**回滚**：`git checkout` 该文件（或删除追加的 §9-§12）

---

### 任务 C6 — crystallize 本身走 Rainevo crystallize【建议做 / P1】

**命令**（青龙执行）：
```bash
python3 -m skills.rainevo.cli crystallize \
  --task "I-001 形态选股 SIGKILL crystallize：mktemp 全仓根治 + A1/A2/A3 韧性三件套 + silent wrapper 层缓解" \
  --verdict pass \
  --conclusions "1.SIGKILL不可捕获只能重试自愈+缩短窗口+切断级联;2.mktemp.XXXXXX.sh模板已全仓根治commit97c6f78d;3.post-mortem快照不能排除运行期瞬时OOM需ru_maxrss阶段日志;4.silent误报wrapper层已缓解(success echo status=ok)runner层仍推荐;5.A1推广需单点验证1周再扩" \
  --domain infra
```
后续：`fusion_write.py auto_confirm` + `retry_pending`（按 routing-brain Pitfall 54 三步管道）

**原因**：本事件含"跨会话可复用经验 + 稳定修复模式 + 失败复盘 + 新发现"——满足 `rules/gates.md` 第 102 行 crystallize 触发条件。

**验证**：crystallize 命令 exit=0；`auto_confirm` + `retry_pending` 无 pending 堆积

**回滚**：crystallize 是追加写入 Rainevo memory，无需回滚（知识沉淀不可逆但无害）

---

### 执行清单汇总

| 任务 | 文件 | 优先级 | 风险 | 说明 |
|---|---|---|---|---|
| C1 | references/incidents-...I001...md（新建） | P0 必须做 | 极低（纯新增） | 补悬空引用 ×3 |
| C2 | SKILL.md §7 | P0 必须做 | 极低（文档改） | 过时状态→已根治 |
| C3 | SKILL.md §8a | P0 必须做 | 极低（文档改） | 过时状态→已根治 |
| C4 | SKILL.md §12 | P1 建议做 | 极低（文档改） | 补 wrapper 层缓解注记 |
| C5 | incidents/...I001....md | P1 建议做 | 极低（文档改） | 立项文档收口 |
| C6 | Rainevo crystallize | P1 建议做 | 无 | 知识结晶 |

**建议 commit 策略**（青龙）：
- commit 1: `docs(cron-ops): 补 I-001 案例reference + §7/§8a 根治状态更新 + §12 wrapper层缓解注记`（C1+C2+C3+C4，同一主题"知识收尾"）
- commit 2: `docs(incidents): I-001 立项文档收口（执行回执+观察期+关闭条件）`（C5）
- commit 3: crystallize（C6，按 gates.md 走 crystallize → fusion 三步管道，可能并入 commit 2 或独立）

---

## 5. 观察期管理清单

### 5.1 观察期参数

| 参数 | 值 |
|---|---|
| 起算 | 2026-06-17 19:46（大象验收 PASS） |
| 截止 | 2026-06-24 18:57（第 5 个交易日形态选股执行后） |
| 交易日 | 06-18(四) / 06-19(五) / 06-22(一) / 06-23(二) / 06-24(三) |
| 跟踪对象 | 形态选股 job_id=9552b781 |

### 5.2 跟踪机制

**机制：大象人工巡检（每日收盘后问"今天形态选股跑了吗"时顺便查）**

不需新建 cron / 新建 skill。理由：
- 观察期仅 1 周，建自动化巡检 ROI 低
- 大象已有 `hermes-cron-ops` skill 的诊断流程（§1-§6），每日巡检时按流程查即可
- 主公每日收盘后习惯问 cron 状态，大象顺势检查形态选股 = 零额外成本

**每日检查项**（大象用 hermes-cron-ops skill）：
1. `ls -lt ~/.hermes/cron/output/9552b781*/  | head -2` → 今日有无执行记录
2. 读最新 output .md → status 是否 ok（非 silent / 非 failed）
3. 若 status=ok → 检查 `tail -5 logs/pattern_selector/cron.log` 有无 `[STAGE]` 行（A2 日志）
4. 若 status=failed → 按诊断表分诊（exit=-9 → §8b 家族判定；mktemp → §8a；silent → §12）

### 5.3 触发条件 → 升级路径（决策树）

```
每日形态选股执行结果
├─ status=ok（正常）
│  ├─ cron.log 有 [STAGE] 行 → ✅ 正常，记录 RSS 数据
│  └─ cron.log 无 [STAGE] 行 → ⚠️ A2 日志未生效，查 pattern_selector.py 是否被改回
│
├─ status=ok 但 log 有 [RETRY] → ⚠️ SIGKILL 被 A1 自愈
│  ├─ 本周首次 → 记录，继续观察
│  └─ 本周 ≥2 次 → 观察期不关闭，主公复盘节点提前
│
├─ status=silent → ⚠️ 55b4f8ae wrapper echo 未生效
│  └─ 按 §12 排查（查产出文件 / delivery / stderr）
│
├─ status=failed, exit=-9 → 🔴 A1 重试也失败
│  ├─ run_log 0 字节 → §8b 家族 A（启动期），查 mktemp 残留
│  └─ run_log 非零字节 → §8b 家族 B（运行期），查 [STAGE] 最后阶段
│  └─ 本周 ≥3 次 → 观察期升级：立项 B-perf（R2 RSS 飙升）或 C watchdog
│
├─ status=failed, mktemp File exists → 🔴 §8a 级联未切断
│  └─ 清残留 + 查 wrapper 模板是否被改回（97c6f78d 是否 revert）
│
└─ status=failed, 其他 → 按 §诊断表分诊
```

### 5.4 主公复盘节点

| 节点 | 触发条件 | 动作 |
|---|---|---|
| 节点 1：观察期结束 | 06-24 第 5 个交易日执行后 | 大象汇总 5 天数据（exit_code / duration / [STAGE] RSS / 有无 [RETRY]）→ 报主公 → 满足关闭条件 → status=closed |
| 节点 2：提前复盘 | 观察期内第 2 次 SIGKILL（含被 A1 自愈的） | 不等观察期结束，立即报主公 → 评估是否升级 B-perf |
| 节点 3：4 周稳定 | closed 后再观察 3 周（至 ~07-15） | 若 4 周内 0 次 SIGKILL → 确认根治；若有复发 → 重开观察或升级 |
| 节点 4：A1 推广评估 | closed 时 | 按 §14 可推广条件评估是否推广 A1 到其他长跑 cron |

### 5.5 关闭条件（open → closed）

满足以下**全部** → 大象将立项文档 frontmatter `status: open` → `status: closed`，加 `closed_at` + `closed_by` + `close_reason`：

1. 观察期内形态选股 ≥5 次执行
2. 0 次 exit=-9 **或**偶发 exit=-9 被 A1 自愈（cron output status=ok）
3. 0 次 mktemp File exists 失败
4. 0 次 silent 误报（形态选股 cron output 非 silent）
5. A2 阶段日志数据已采集（≥3 次 cron.log 含 `[STAGE]` 行）

关闭后保留跟踪：
- 节点 3（4 周稳定确认）仍执行
- 如 4 周内复发 → 重开 incident（status: closed → reopened）或立新 incident

---

## 6. 剩余风险与不变量声明

**剩余风险（crystallize 本身的）**
1. **reference 文件 C1 内容质量**：朱雀只给大纲，青龙写正文时可能遗漏关键细节——需青龙写完后大象抽查（§8b/§13/§14 指针指向的内容是否覆盖）。
2. **§7/§8a 更新后可能过度乐观**：写"已根治"不等于"永不再现"——需保留"仍需 grep 确认当前状态"的诊断指导（已在 diff 方向中强调）。
3. **观察期跟踪依赖大象人工**：如主公连续多日不问 cron 状态，可能漏检——但 1 周窗口短，风险可控。

**不变量遵守**
- 朱雀不执行：本文档无任何已落地改动，全部为方案。
- 可验证：每任务均给出客观判定标准（test -f / grep / git show）。
- 可回滚：每任务均为单文件改动或纯新增，git checkout 或 rm 还原。
- 低风险：全部为文档/状态更新，无代码逻辑改动，无新工具，无架构变更。
- 最小动作：Crystallize = 沉淀已发生事件的知识，不重做、不扩展。

---

## 7. 大象收方案后的动作建议

1. **收方案**：检测到 `CRYSTALLIZE_READY`（本文档末行）
2. **2 件套预检**：path 抽查（本 crystallize 无 commit，跳过；但确认本文件路径正确）
3. **派青龙**：按 §4 执行清单，commit 策略见 §4 汇总表
4. **fresh verification**：青龙回传后，大象跑 `git show <sha> --name-only` 对账 + `grep` 验证（§4 各任务验证项）
5. **crystallize**：C6 Rainevo crystallize 三步管道（crystallize → auto_confirm → retry_pending）
6. **通知主公**：状态行汇报（`I-001 crystallize 完成 ✅ | 3 缺口已补 | 观察期至 06-24`）

CRYSTALLIZE_READY