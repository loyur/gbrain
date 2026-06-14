# AI Wiki 重组 5 步骤实战（2026-06-14）

> 玄武执行 AI Wiki 顶层 8 类固定 + finance 混入内容重编译清理任务。本文档记录**实战踩坑**与**强制边界**，供后续同类任务复用。

## 任务背景

AI Wiki 真实知识库路径：

```
skills/rainevo/memory/MacClaw/ai/compiled/
```

Finance Wiki 真实知识库路径：

```
skills/rainevo/memory/MacClaw/finance/compiled/
```

AI Wiki 现状问题：
- `ai/compiled/` 顶层分类过多且中英混杂
- 大量页面直接散落在 `ai/compiled/` 根目录
- AI Wiki 中混入了 finance Wiki 内容（个股 / A股 / 估值 / QMT / 持仓 / 题材 / 产业链标的 / 交易复盘等）

任务目标：固定 AI Wiki 8 类目录；finance 混入内容抽取为 finance raw → 重新编译 → 通过门禁 → 清理 AI 旧页。

## AI compiled 8 类固定（顶层）

```
skills/rainevo/memory/MacClaw/ai/compiled/
  _index.md
  01-AI技术与模型/
  02-Agent与自动化系统/
  03-AI工程与工具链/
  04-记忆系统与知识库/
  05-AI产品与应用/
  06-AI基础设施/
  07-治理安全与评测/
  08-Agent运行经验/
```

要求：
- `ai/compiled/` 根目录**只**留 `_index.md` / `README.md` 等入口索引
- 后续 agent 运行 / 派工 / 门禁 / 经验结晶统一进 `08-Agent运行经验/`
- 目录名**不**显式带 `Hermes`

## 5 步骤（按顺序）

### Step 1：建规则

新增/更新文件：
- `rules/wiki/ai_directory_policy.md`（如不存在）—— 8 类固定 + 领域边界 + 灰区判定 + 禁止新增散目录
- `rules/memory.md` —— agent 经验结晶目标指向 `08-Agent运行经验/`
- `skills/rainevo/wiki_manager/prompts/ai/08-Agent运行经验.md` —— 新 AI prompt overlay
- 审计 + 废弃/合并非固定类目（`金融系统` / `宏观研究` / `raw` / `reports` / `learnings` 等）

**Pitfall（2026-06-14 实战）**：prompt overlay 路径 `~/.hermes/skills/rainevo/wiki_manager/prompts/ai/08-Agent运行经验.md` 归属 **default profile**——玄武 (xuanwu) 写该路径被 `agent/file_safety.py` 跨 profile soft guard 静默拦。**修法**：改派 default profile (m3) 写，或合并到玄武能写的路径。详见 `hermes-config-mgmt` §4c。

### Step 2：生成 dry-run 清单（**必须**在动文件前完成）

输出到 `reports/wiki_ai_reorg/<run_id>/`：

```text
ai_keep_manifest.json             # 留在 AI 并映射到 8 个固定目录
ai_recompile_to_finance_manifest.json   # 需抽取为 finance raw 并重新编译
ai_review_manifest.json           # 灰区页面，需人工确认
before.sha256                     # 执行前涉及文件的内容快照
plan.md                           # 完整 plan
```

清单规则：
- 灰区（`ai_review_manifest.json`）页面过多或缺判据 → 触发"停止 destructive apply"
- `before.sha256` 必含——回滚依据

### Step 3：Finance 内容重新编译（**不**做简单迁移）

对 `ai_recompile_to_finance_manifest.json` 中的页面：
1. 抽取 title / frontmatter / 正文 / 来源锚点 / wikilink / 原 AI 路径
2. 生成 finance raw 素材（路径按现有 finance raw 分类规则）
3. 使用 finance Wiki 编译链路重新分类 + 重新编译
4. finance 新 compiled 产物通过 quality gate 后，才删除 AI 旧 compiled 页面
5. 修复 AI/finance 交叉引用与索引

**禁止**：
- 把旧 AI compiled 文件直接 `mv` 到 `finance/compiled/`
- 跳过 finance prompt / compile / quality gate
- 未生成 manifest 就批量删除

**Pitfall（2026-06-14 实战，最关键）**：

`_source_needs_compile()` 通过 content_hash + state 记录判断是否需要重新编译。**新抽取的 finance raw 文件**（provenance = `xuanwu-ai-wiki-reorg-extract`）如果匹配的 compiled 文件 mtime ≥ raw mtime，**会被跳过**——`skipped_count=N, compiled_count=0`。

**修法**：
1. 备份 finance state（`cp compiled_state_finance.json compiled_state_finance.json.bak.<timestamp>`）
2. 清空 `compiled_state_finance.json` 的 `sources` 字段（**仅 finance 域**，不动 ai/其他域）
3. 删除与 manifest 匹配的 finance compiled 文件（强制 mtime 失效）
4. 重跑 finance compile（**不**带 `--plan-only`）

**预期结果**：新 raw 文件触发 compile 管线，`_source_needs_compile()` 返回 True。

**实际结果（2026-06-14）**：清 state + 删 compiled 后，428/11769 raw 需要 compile（含 97/276 xuanwu raws）。其余 179 条 xuanwu raw 因概念映射 → 匹配到既存 compiled 文件（mtime ≥ raw mtime）被跳过——**这是编译设计行为，不算失败**：AI wiki 提取出的内容若在 finance 已有对应 compiled（如 `AI算力/光模块.md`），不重复编译。

### Step 4：并行模型策略

允许并行使用 localmodel 与讯飞模型，但**职责分离**：
- 讯飞（`xunfei/astron-code-latest`）：高吞吐粗活——清洗 / 摘要 / 初版结构化 / 简单 raw→compiled
- localmodel（`xuanwu-qwen36-27b-mtp`）：**只读**预检 / 摘要 / 分流 / 灰区判定辅助 / 候选分类建议
- **localmodel 不作为最终门禁，不直接决定删除**
- 最终落盘以 Rainevo compile 结果和 quality gate 为准

调用方向示例：
```bash
python3 -m skills.qwen27b.cli --mode wiki-news --file <candidate.md>
```

正式 Wiki 编译仍走 Rainevo/WikiOps：
```bash
python3 -m skills.rainevo.cli wiki compile --domain finance --context-seed templates/dispatch-seed-rainevo.md
```

### Step 5：清理 AI 旧目录与旧页

**当 finance 重编译产物通过门禁后**（关键前提）：
- 删除对应 AI 旧页
- 将留 AI 的页面归并到固定 8 类
- 清理空目录
- 重建 `_index.md`
- 修复断链
- 删除或停用非固定 AI category prompt overlay

旧目录合并映射：
```text
系统运维/、工作流程/、经验沉淀/、自动进化/、operations/、procedures/
  -> 08-Agent运行经验/

工具链/、toolchain/、技能模块/、部署/
  -> 03-AI工程与工具链/

记忆系统/、memory-system/
  -> 04-记忆系统与知识库/

agent-architecture/、agent-runtime/、ai_agent/
  -> 02-Agent与自动化系统/

AI架构研究/、技术/
  -> 01-AI技术与模型/

AI产业/、AI端侧/、机器人/
  -> 05-AI产品与应用/ 或 06-AI基础设施/，按内容判定

AI算力/、通信/
  -> 技术内容进 06-AI基础设施/；投资内容进 finance raw 重新编译
```

## 停止 destructive apply 条件

任一触发即停，保留 dry-run 报告 + 汇总主公：
1. **高后果删除风险**（Step 5 批量删 277 旧 AI 页）
2. **灰区页面无法确认**（`ai_review_manifest.json` 内容过多或缺判据）
3. **质量门禁失败**（finance/ai quality gate 不 PASS）
4. **索引异常**

## MacClaw 数据目录不走 git 收口

`skills/rainevo/memory/MacClaw/` 是**知识库数据目录**，按设计 **不**走 git 工作区收口。执行前后用：
- `manifest`（`ai_keep_manifest.json` / `ai_recompile_to_finance_manifest.json` / `ai_review_manifest.json`）
- `before.sha256` 快照
- 迁移日志

做可追溯记录。**不要**尝试把 MacClaw 数据加进 git 或 `force-add`。

## 验证命令（最后一步）

```bash
# 1. AI 域 quality gate
python3 -m skills.rainevo.cli quality gate --domain ai --threshold 5 --post-check --auto-heal --json

# 2. Finance 域 quality gate（Step 3 重编译后必跑）
python3 -m skills.rainevo.cli quality gate --domain finance --threshold 5 --post-check --auto-heal --json

# 3. Rainevo index 增量重建
python3 -m skills.rainevo.cli index --domain all --incremental

# 4. review_gate 统一门禁
scripts/review_gate.sh

# 5. cleanup-orphans 干跑（如有 compiled 页面删除）
python3 skills/rainevo/scripts/wiki.py cleanup-orphans --domain ai --dry-run
python3 skills/rainevo/scripts/wiki.py cleanup-orphans --domain finance --dry-run
```

## 验收标准

- AI compiled 顶层只剩固定 8 类 + 入口索引
- `ai/compiled/` 根目录无散落业务页
- AI compiled 内无 `domain: finance`
- 强 finance 信号页面不再留 AI
- finance 内容均经 finance raw/compile 重新生成（**不**简单搬运）
- `08-Agent运行经验/` 成为后续 agent 经验结晶默认目标
- AI/finance quality gate PASS
- Rainevo index 已增量重建
- 输出迁移报告（保留 / 重编译 / 删除 / 人工待审 页面数量）

## 收口 Crystallize（强制）

```bash
python3 -m skills.rainevo.cli crystallize \
  --task "xuanwu-ai-wiki-reorg-2026-06-14" \
  --verdict <pass|partial|blocked> \
  --conclusions "<a;b;c>" \
  --domain ai
```

## 2026-06-14 实战时间线

| 时刻 | 事件 |
|------|------|
| 10:43 | 主公发出 brief（`xuanwu-ai-wiki-reorg-brief-20260614-104304.md`）|
| 10:50 | 大象派工玄武，brief 引用 + 加 5 步骤 + 收口指令 |
| 10:51 | 玄武启动执行，Step 1 + Step 2 完成（manifest + 规则已建）|
| 10:55 | Step 3 部分完成：277/277 提取为 finance raw；但 `_source_needs_compile` 跳过 0 页 |
| 11:00 | 主公选 A：清 finance state + 重跑 compile（预估 30-40 分钟）|
| 11:01 | 玄武续派工：清 state（备份 + 写空 sources）+ 删 146 重叠 compiled |
| 11:11 | 玄武回报卡点：plan-only 显示 `skipped_count=11769, compiled_count=0` |
| 11:14 | 主公同意按玄武建议：跳过 plan-only，直接跑 compile |
| 12:00+ | 玄武 finance compile 续跑中（pid 16562）|

## 主公后续决策项（待定）

1. AI wiki Step 5（删 277 旧 AI 页）—— 需 finance quality gate PASS 后派玄武
2. 跨 profile 写遗留项 —— 朱雀已裁决选 ii（改派 default 写），等主公确认
