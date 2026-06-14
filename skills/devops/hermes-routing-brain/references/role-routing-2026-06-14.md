# 角色路由细化（主公 2026-06-14 明确，违反会被当场指出）

## 角色矩阵

| 角色 | agentId | profile | 接什么 | 不接什么 |
|---|---|---|---|---|
| 大象 | main | default | 问答/分类/派工/review 调度/汇总/crystallize 派工/AGENTS.md/rules/SOUL 改 | 执行业务代码；白虎式审查排查 |
| 青蛇 | qingshe | qingshe | 中低难度执行（≤3 文件/80 行/5 命令/简单配置）；复杂任务**必须**同时调 smallcode + codegraph + understand-anything 三件套 | SQL/迁移/凭证/删除/对外发送/实盘/跨模块验证 |
| 青龙 | qinglong | qinglong | 高难度执行（≥4 文件/80+ 行/跨模块/新模块首次）；高后果执行（凭证/迁移/provider/删除/重启/对外发送/实盘）；自修+review gate+commit 闭环 | 研究方案/审查排查 |
| 朱雀 | zhuque | zhuque | 研究/方案/根因分析/技术取舍；**各角色反复错误 ≥2 次任务兜底**（错误归属朱雀） | 写代码/审核/执行/cron/commit |
| 玄武 | xuanwu | xuanwu | Wiki 编译/索引/健康度（raw→compiled/索引/质量门/增量） | 复杂代码/实盘/研究/审查 |
| 白虎 | baihu | baihu | **排查/审查**（review 任务 + 排查问题 + 风险分析 + 脏改动检查） | 显式执行任务（"改 X / 删 Y / 暂停 Z"等） |

## 白虎角色精确定义（主公 2026-06-14 反复明确）

**主公原话**（两次明确，2026-06-14）：

> 1. "白虎是排查、审查发现问题后继续修复，而不是有任务就派白虎去修复"
> 2. "只有排查、审查任务才是白虎。执行任务是青龙和青蛇，中低难度青蛇，高难度青龙"

**白虎可做**：
- 接"review 这次 X 改动 / 排查 Y 问题 / 审查 diff"等**排查/审查**类任务
- **排查过程中**自然发现 low/mid 难度 bug → 顺手修 + review gate + commit（"review → 修"两步合一）
- 显式被主公叫"派白虎"做某排查/审查任务

**白虎不可做**（违规）：
- 派显式执行任务：task description 含"修复 X / 改 X / 暂停 Y / 删 Z / 改 jobs.json / 改 config.yaml / 改 .env / 改 SOUL.md"等**动作动词 + 具体目标**
- 即使"白虎能跑通"也不代表对——主公不接受"派错了但跑通了"

## 显式修复 vs 排查顺手修 判定法

| 信号 | 判定 |
|---|---|
| brief 的"### 任务"段第一句是"排查 X / review Y 改动" | ✅ 排查任务，OK |
| brief 的"### 任务"段第一句是"改 X / 加 Y / 暂停 Z" + 具体路径 | ❌ 显式修复任务，转青龙/青蛇 |
| brief 是"排查"但 90% 内容是"具体怎么改 X" | ⚠️ 灰色，按主导意图判定（→ 转执行） |

## 大象本会话犯过的违规（避免重蹈）

| 派工 | 派错 | 应派 | 后果 |
|---|---|---|---|
| 改 qinglong config.yaml 切 GLM-5.1（pid ca3baaf71d5a） | 白虎 | 青龙 | 主公当场纠正"应该青龙或青蛇啊，白虎是排查审查才派的" |
| 暂停 zsxq-jych-attachment cron（pid 15be7e582055） | 白虎 | 青蛇 | 同上 |
| pause notebooklm | 白虎 | 青蛇 | 同上 |
| GLM key 轮换（白虎 pid ca3baaf71d5a 后续） | 白虎 | 青龙 | 同上 |
| review qinglong fallback 改动 | ✅ 白虎 | — | OK（review 任务） |

## 整改动作（2026-06-14 已落地）

- `rules/roles.md` 末段新增"角色路由细化"段（含白虎/青蛇/青龙/朱雀精确边界）
- `profiles/baihu/SOUL.md` 移除了"review 通过可 auto commit" 单独行（隐含越界）
- `profiles/qingshe/SOUL.md` 加三件套硬约束段
- `commit bf07e27`：chore(roles): 角色路由细化（已入库）

## 派工前自检 checklist

每次派工前大象问自己：
1. 任务 description 是否有"改 X / 加 Y / 删 Z / 暂停 W"等**动作动词 + 具体目标**？
2. 任务触发是"排查"还是"修复"？
3. 是白虎：任务必须**首句是排查/审查动词**，否则转青龙/青蛇
4. 是青蛇：复杂任务 brief 是否含"必须同时调 smallcode + codegraph + understand-anything 三件套"段？
5. 是青龙：高后果（凭证/provider/迁移/重启/删除/对外发送/实盘）brief 是否有"主公在 DM 显式确认 / 朱雀已出方案"段？
6. 是朱雀：是否有"原 N 次执行失败"上下文（≥2 次错误兜底）？
