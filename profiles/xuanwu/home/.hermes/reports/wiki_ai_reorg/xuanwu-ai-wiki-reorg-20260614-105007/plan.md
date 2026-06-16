# AI Wiki Reorg Plan — xuanwu-ai-wiki-reorg-20260614-105007

## Survey Summary

| Category | Count |
|---|---|
| Keep (AI compiled) | 0 |
| Recompile to Finance | 0 |
| Review (gray zone) | 0 |
| **Total** | **0** |

## Fixed AI Directory Structure
```
ai/compiled/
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

## Step Plan

### Step 1: Rules & Prompts
- Create rules/wiki/ai_directory_policy.md
- Update rules/memory.md -> point 经验结晶 to 08-Agent运行经验/
- Create wiki_manager/prompts/ai/08-Agent运行经验.md
- Audit/archive non-fixed AI prompt overlays

### Step 2: Finance Recompile (0 pages)
1. Extract content -> finance raw
2. Run finance compile pipeline
3. Quality gate verification

### Step 3: AI Directory Restructure (0 pages)
1. Delete finance-recompiled pages from AI
2. Move keep pages to fixed 8 categories
3. Clean empty directories
4. Rebuild _index.md

### Step 4: Review Gray Zone (0 pages)
Model-assisted classification needed.

## Verification
- quality gate --domain ai --threshold 5 --post-check --auto-heal --json
- quality gate --domain finance --threshold 5 --post-check --auto-heal --json
- index --domain all --incremental
- scripts/review_gate.sh
