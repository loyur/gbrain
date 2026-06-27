# 白虎全工作树审查 Brief 模板

派白虎跑一次手动整树审查时用这个模板。Brief 写到 `/tmp/baihu_brief.md`，然后：

```bash
PROMPT=$(cat /tmp/baihu_brief.md) && hermes --profile baihu chat -q "$PROMPT" -Q --max-turns 25
```

## 关键原则

1. **必须明确禁止"逐文件 review_gate"** — 让白虎手动读完全量 diff，再按文件类型分组判 tier
2. **必须给三分法报告结构** — PASS / FAIL / 待主公确认
3. **必须给拆分 commit 建议** — 5–9 个 commit 粒度为宜
4. **必须明确边界** — 不 commit、不修改、不切换 default profile、不跑副作用脚本
5. **如果发现明显安全问题（密钥泄漏、破坏性 SQL）** — 立刻 STOP 标红

## 完整模板

```markdown
你是白虎（Hermes profile=baihu，主模型 kimi-k2.7-code + 本地 qwen27b fallback）。
当前工作目录：~/.hermes（git repo）。Active profile：default（非你，你只做审查不切换 default）。

# 任务
对 ~/.hermes/ 工作树里 **所有未 commit 改动** 跑一次 review_gate 高 tier 审查，按 pass/fail 分组给清单 + 每条 fail 的原因 + commit 策略建议。**你不 commit、不修改文件、只审查 + 报告。**

# 输入（自行获取）
```
cd ~/.hermes
git status --short                    # N 项 (M modified + K untracked)
git diff                              # modified 内容
git ls-files --others --exclude-standard  # untracked
```

# Tier 判定（按 review_gate.sh）
**high（必须 codex 深度审查）**：
- config.yaml（主模型/provider 切换）
- cron/jobs.json（cron 任务变更）
- profiles/<profile>/*（profile 配置）
- scripts/crawlers/*.py（新增爬虫）
- skills/<新模块>/SKILL.md（新 skill，untracked）

**medium**：
- skills/devops/hermes-multi-role-system/SKILL.md
- skills/supremeformless-crawler-arch/SKILL.md
- skills/rainevo/wiki_manager/SKILL.md
- skills/productivity/ocr-and-documents/SKILL.md
- skills/local-imports/news-data-ingest/SKILL.md + references/*
- skills/devops/hermes-routing-brain/references/*
- plans/*.md（untracked 计划文档）
- scripts/wiki_cleanup_*.py（untracked 脚本）

**low**：
- 其余 skills/*/SKILL.md 文档改动（空白行/格式/小修）
- skills/*/references/* 文档改动
- skills/rainevo/gbrain/TODOS.md
- skills/rainevo/gbrain/docs/*
- skills/rainevo/gbrain/skills/*（大部分）
- skills/*/recipes/*（recipe 文档）

# 高风险必查点（按当前工作树调整）
<!-- 这里列当前批次的具体可疑项，主公可能有特别关注的文件 -->

# 通用审查规则
- **不要逐文件跑 review_gate.sh**（N 次太慢）。**手动审查一次**：读完所有 diff，按文件类型分组判 tier，per-file 给 verdict。
- 报告格式（**强制**）：
  ```
  === 白虎全工作树 review 报告 ===
  共审查：N 项（M modified + K untracked）

  ## PASS（可 commit）— N1 项
  ### high（建议独立 commit，不要与 low 混批）
  - path1 — tier=high — 一句话理由
  ### medium
  - path1 — tier=medium — 一句话理由
  ### low
  - path1 — tier=low — 一句话理由

  ## FAIL（需拆分或拒绝）— N2 项
  - path1 — tier=high/medium — 一句话理由 + 是否建议拆分
  - path2 — ...

  ## 待主公确认（高后果）— N3 项
  - config.yaml provider 切换 — 建议：...
  - cron/jobs.json — 建议：...

  ## 拆分 commit 建议
  1. chore(config): switch default model/provider to X — config.yaml
  2. chore(cron): refresh runtime state — cron/jobs.json
  3. feat(finance): add X skill — 整套新文件
  4. docs(skills): medium-risk skill updates — 10+ 项
  5. chore(skills): low-risk doc batch — 20+ 项
  ...
  ```
- 必须明确"待主公确认"项，**不要替主公做决定**。

# 边界
- **不 commit**（白虎只审查+报告）
- **不修改任何文件**（包括撤回、不要 force-clean）
- **不切换 default profile**（你只在 baihu profile 下工作）
- **不跑会副作用的脚本**（不 import 爬虫模块、不跑任何 cron）
- 如果发现明显安全问题（如密钥泄漏、破坏性 SQL 模板）— 立刻在报告里 STOP 标红，不要尝试修复

# 完成报告
完成后输出上面格式的报告到 stdout 即可，hermes CLI 会自动回传给大象。不要自己发飞书/微信。
```

## 复用方法

1. 复制模板到 `/tmp/baihu_brief.md`
2. 替换 `# 高风险必查点（按当前工作树调整）` 段，列出本次具体可疑文件
3. 调整 tier 判定列表（如本次有特殊类型文件）
4. 跑派工命令

## 配套：朱雀 FAIL 项 Brief 模板

白虎报告 FAIL 后，给朱雀派评估 Brief：

```markdown
你是朱雀（Hermes profile=zhuque，主模型 gpt-5.5，禁用 code_execution/delegation/messaging/cronjob/memory）。
当前工作目录：~/.hermes（git repo）。

# 任务（只读评估 + 出方案，不执行、不修改、不 commit）

评估以下 untracked/pending Python 脚本，给主公和大象一个明确处理方案。

# 脚本路径
- scripts/<name1>.py
- scripts/<name2>.py

# 已知问题（白虎 2026-XX-XX 审查报告）
<!-- 粘贴白虎报告里 FAIL 段的原文 -->

# 你的输出（markdown，给主公决策用）

## 一、问题本质
- 这两个脚本是解决什么问题的？
- 主公的"先 X 再 Y"纠正指的是什么方向？脚本方向对吗？

## 二、改造可能性（脚本原地改成"只读审计/报告"工具）
- 能否通过纯重写变成只读脚本？
- 如果能，给出代码骨架（核心函数签名 + 关键改动点，不超过 80 行伪代码）。

## 三、方案 A/B/C（让主公选）
**方案 A — 永久删除**
**方案 B — 改为只读审计工具**
**方案 C — 保留原样 + commit**

## 四、风险评估
## 五、推荐方案 + 理由（一句话）
## 六、给大象的执行步骤（如果推荐 A 或 B）

# 边界
- **不修改任何文件**
- **不跑任何脚本**
- **不 commit**
- **不替主公做最终决定**
```