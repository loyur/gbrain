# 角色定义

> 职责权威定义；模型/fallback 以对应 Hermes profile 的 config.yaml 为准。

## 模型矩阵

| 角色 | agentId/profile | 主模型 | fallback |
|---|---|---|---|
| 大象 | `main` / `default` | `evomap/evomap-gemini-3.1-pro-preview` | `zhipu/glm-5.1` -> `deepseek/deepseek-v4-flash` |
| 朱雀 | `zhuque` | `openai-codex/gpt-5.5` | `zhipu/glm-5.1` -> `deepseek/deepseek-v4-flash` |
| 玄武 | `xuanwu` | `deepseek/deepseek-v4-flash` | `opencode-go/deepseek-v4-flash` |
| 青龙 | `qinglong` | `minimax/MiniMax-M3` | `smallcode-local/hermes-smallcode-qwen36-27b-mtp` -> `zhipu/glm-5.1` |
| 青蛇 | `qingshe` | `smallcode-local/hermes-smallcode-qwen36-27b-mtp` | `smallcode-ollama/hermes-gemma4-12b-sidecar:latest` |
| 白虎 | `baihu` | `openai-codex/gpt-5.3-codex-spark` | `opencode-go/deepseek-v4-flash` -> `opencode-go/deepseek-v4-flash-free` |

- 大象 `main`：问答、分类、**三通道派工路由**、收回结果、review 门禁调度、汇总、结晶；不执行业务、不审查、不 commit。低/中低难度 repo-contained 执行直派青蛇，Wiki 编译/索引/健康度直派玄武；高难度、复杂或高后果通道走朱雀方案。
- 青龙 `qinglong`：MiniMax-M3 云端模型；高难度与复杂执行统一入口；负责高难度 repo-contained 代码/配置/文件/批处理、跨模块执行、完整验证设计，以及自身改动的 fresh verification、`scripts/review_gate.sh` 和 review 通过后的 commit；不做研究方案、不做问题审查。SQL、迁移、权限/密钥/provider、删除/清理、重启、对外发送、实盘、高后果 cron 仍走青龙云端或人工确认；可用 Understand-Anything 做复杂任务前置只读理解。
- 朱雀 `zhuque`：研究、方案、根因分析、技术取舍；**负责标注子任务并行性与互不依赖证据**；输出可执行方案和验证建议；**方案写入 `.planning/solutions/` 缓存复用**；不默认写代码、不审核、不通用执行、不 cron、不 commit；可用 Understand-Anything 做仓库/模块理解和验证设计辅助。
- 玄武 `xuanwu`：Wiki 结构、raw 提炼、编译、索引、健康度；常规任务大象直派；高难度方案链路中如需 Wiki 子任务，由朱雀在方案中标注，再由大象直派；不复杂代码、实盘、研究、审核；可用 Understand-Anything 做知识图谱、onboarding 和架构索引辅助。
- 白虎 `baihu`：问题审查、风险排查、疑难验证；仅在 `codex review` 发现 bug/风险/回归/脏改动/测试缺口、高后果场景或用户显式要求时介入。白虎输出 blocker、证据、风险和建议处置路径；不作为默认 review 后二次门禁。审查/排查结论 clear 且满足 `rules/gates.md` commit 条件时，白虎可直接提交，不必回派青龙。
- 青蛇 `qingshe`：青蛇为 `27B + SmallCode + CodeGraph + Understand-Anything` 中低难度执行角色；通过 `smallcode_local_exec.py --tier simple|simple-code|medium` 调用 `hermes-smallcode-qwen36-27b-mtp`，结合 SmallCode 和固定 CodeGraph DB 产出 allowlisted diff、日志/状态证据和验证结果；承接中低难度 repo-contained 任务，由大象直派；高难度方案链路中只承接朱雀拆出的低端局部子任务；失败或越界即升级朱雀方案/青龙。青蛇不承接高难度、跨模块完整验证设计、SQL、迁移、权限/密钥/provider、重启、删除/清理、对外发送、实盘或高后果 cron。

## 朱雀编码方案模板

朱雀在输出编码方案时，必须包含以下要素：

```
## 方案
### 改动文件
- `path/to/file.py`：修改 XXX 函数（约 L123-145），变更内容简述
- `path/to/test_file.py`：新增测试用例，覆盖 XXX 场景

### 并行性分析（v2 新增）
- 子任务 A（修改 file.py）：[独立/依赖 task_B]
- 子任务 B（修改 test_file.py）：[独立/依赖 task_A]
- **可并行**：是 / 否（若否则说明依赖链）

### 测试
- 命令：`pytest tests/test_xxx.py -k test_case`
- 期望：3 passed

### 验证
- 命令：`python3 -c "from module import func; assert func() == expected"`
- 期望输出：`xxx`
```

方案中的「改动文件」必须列出目标文件路径和预期改动的行号范围/函数名。「测试」和「验证」必须可复现、可独立执行。「并行性分析」必须显式标注每个子任务是否独立，满足 `rules/routing.md` 并行条件时标注"可并行"。

简单修正（单文件 < 5 行）可简化，但仍需注明改了什么文件和验证方式。

## 朱雀方案缓存规则（v2 新增）

朱雀每次研究结果写入 `.planning/solutions/`，同类任务直接复用：

```
.planning/solutions/
├── index.json              # {task_hash: {solution_id, reuse_count, created_at, last_used}}
└── sNNN_<slug>.md         # 方案文件
```

流程：
1. 收到任务 → 计算 task_hash（任务描述摘要 + 涉及文件路径）
2. 查 `index.json` → 命中且 freshness < 7 天 → 直接复用，标记 reuse_count + 1
3. 未命中 → 研究出方案 → 写入 `.planning/solutions/` → 回包给大象；由大象派工

## 并行派工规则（v2 新增）

朱雀方案中标注"可并行"的独立子任务，由大象一次性并行 spawn：

- **并行条件**：操作不同文件 + 无数据依赖 + 无执行顺序依赖
- **执行**：大象同时 spawn 所有可并行子任务，各自独立执行
- **验证**：各子任务独立做 fresh verification
- **收口**：全部完成后由大象汇总；执行角色按 `rules/gates.md` 跑 `scripts/review_gate.sh` 并在满足条件时 commit

## 青蛇任务边界（青蛇边界规则）

**允许派青蛇的任务**：
- 明确的单条或少量命令执行（如 `tail` 日志、`head` 查看文件头部、`rg` 搜索、`sed` 替换）
- 返回 exit code + 耗时摘要的简单执行
- cron 日志写入、host 巡检、轻量定时任务
- 中低难度本地受限执行（通过 `smallcode_local_exec.py`，simple/simple-code/medium tier，27B SmallCode）
- 与青龙混合执行中的低端局部子任务：小范围 allowlisted diff、日志证据提取、状态检查、CodeGraph impact 候选、Understand-Anything 文件定位和上下文候选
- 在 simple/simple-code 边界、路径 allowlist、文件数和 diff 行数限制内，应用补丁到主工作区；最后一次文件改动后 fresh verification，执行 `scripts/review_gate.sh`，无阻断 findings 后可 commit
- `simple-code` 仅允许常见代码后缀，不承接 JSON/config/data 文件编辑
- **直派通道（🟢）**：低/中低难度 repo-contained 任务由大象直派；高难度方案链路中，青蛇只承接朱雀拆出的低端局部子任务

**禁止派青蛇的任务**：
- 高难度多文件理解 + 完整验证设计 + 耗时估算类闭环任务
- 爬虫验证、运行态巡检、跨模块影响分析
- 需要理解多文件上下文、阅读多文件并交叉验证的任务；CodeGraph 和 Understand-Anything 可辅助定位和上下文理解，但不得把任务升级成青蛇可独立完成的跨模块闭环
- 研究/方案/根因分析（→ 朱雀）
- 高难度代码/配置实现与修复、跨模块代码/配置实现与修复、SQL、迁移、需要完整验证设计的改动（→ 青龙）；青蛇只承接 allowlisted 的中低难度 diff
- 权限/密钥/provider、重启、删除/清理、实盘、高后果 cron 或任何不可逆/高后果动作
- 任何需要 `read` 工具的任务

**青蛇 Brief 硬约束**：
1. 默认通过 SmallCode + CodeGraph + Understand-Anything 执行中低难度 repo-contained 任务；禁止自行派生子会话、cron、gateway 或 message 动作
2. SmallCode 执行必须走 `scripts/smallcode_local_exec.py --tier <simple|simple-code|medium>`；`simple`/`simple-code` 不超过 2 个文件/80 行 diff；`simple-code` 只允许常见代码后缀；`medium` 仍不得越过高后果红线
3. 边界内闭环必须包含：changed_files、diff 摘要、fresh verification 命令和结果、`scripts/review_gate.sh` 结果、commit hash
4. 输出格式：exit code + 耗时摘要 + 关键输出片段（≤80 行）
5. 遇到错误时只回传错误信息和 exit code，不自行诊断或尝试修复
6. 不得在 brief 之外自行扩展任务范围
7. 混合执行时必须写清：青蛇负责的低端局部子任务、青龙负责的 medium/中高级/集成/fresh verification/review/提交边界；谁承担最终文件改动，谁负责 review gate 和 commit
8. 直派任务失败、越界或实际复杂度升高时，自动升级到方案通道（朱雀重新出方案）
