# 派工 Brief 模板（9 字段结构化格式）

> 大象派工给执行角色时用的**结构化 9 字段 brief**。
> 相比自由 markdown brief，9 字段格式机器可解析、字段固定、减少每次手工拼 ~500 字符重复内容。
> O2 决策树跑通后，字段可由决策树步骤直接填充 → `render_brief.py` 渲染 → 派工。
>
> **何时用 9 字段 brief vs 自由 brief**：
> - 9 字段 brief（本模板）：执行类任务（修复/改动/封装），scope 清晰、路径可枚举
> - fix_brief（`templates/fix_brief.md`）：cron/脚本 bug 修复，侧重报错原文 + 根因 + 日志路径
> - zhuque_research_brief（`templates/zhuque_research_brief.md`）：朱雀根因研究/方案设计

---

## 9 字段定义

| # | 字段 | 类型 | 必填 | 说明 |
|---|------|------|------|------|
| 1 | `scope` | list[str] \| str | ✅ | 任务范围（1-5 行，说明目标 + 当前阶段） |
| 2 | `risk_tier` | str | ✅ | 风险级别：low / medium-low / medium-high / high |
| 3 | `allowed_files` | list[str] | ✅ | 允许改动的文件路径（逐文件，不用目录通配） |
| 4 | `forbidden_files` | list[str] | ✅ | 禁止改动的文件路径 |
| 5 | `implementation` | list[str] | ✅ | 实现步骤（编号列表，最后一步通常是 review_gate + commit） |
| 6 | `verification` | list[str] | ✅ | 验证命令 + 期望结果（每条可跑） |
| 7 | `source_gate` | list[str] | ✅ | commit 前置条件 + commit message 建议 |
| 8 | `no_commit_reason` | str | ✅ | 什么情况下不 commit |
| 9 | `final_output` | list[str] \| str | ✅ | 期望执行角色回传的格式 |

可选字段：`required_context`（list[str]，背景/上下文/约束，放在 scope 之后）。

---

## YAML 输入格式（render_brief.py 的输入）

```yaml
# /tmp/brief_input.yaml — 大象填 9 字段，render_brief.py 渲染成 markdown brief

scope:
  - 封装 brief 模板，避免大象每次手工拼 9 字段
  - 写到 hermes-routing-brain SKILL.md 引用 templates/brief.md

required_context:
  - 大象每次派工手工拼 brief 9 字段
  - 浪费 context（每次拼 ~500 字符重复内容）

risk_tier: low

allowed_files:
  - /Users/loyuruan/.hermes/skills/devops/hermes-routing-brain/SKILL.md
  - /Users/loyuruan/.hermes/skills/devops/hermes-routing-brain/templates/brief.md
  - /Users/loyuruan/.hermes/skills/devops/hermes-routing-brain/scripts/render_brief.py

forbidden_files:
  - /Users/loyuruan/.hermes/cron/jobs.json
  - /Users/loyuruan/.hermes/config.yaml
  - /Users/loyuruan/.hermes/.env
  - any provider/key/permission files

implementation:
  - 在 SKILL.md 加 §Brief Template 段，引用 templates/brief.md
  - 新建 templates/brief.md 含 9 字段模板 + 注释 + placeholder 格式
  - 新建 scripts/render_brief.py 从 yaml 渲染 brief markdown
  - 大象派工时填 9 字段 → render → 写 /tmp/<profile>_<target>_brief.md → 派工

verification:
  - python3 -c "assert 'Brief Template' in open('SKILL.md').read()"
  - python3 scripts/render_brief.py --help
  - REVIEW_TIER=low CODEX_REVIEW_PATHS=... bash scripts/review_gate.sh --uncommitted

source_gate:
  - review_gate PASS
  - commit message 建议：docs(routing-brain): brief template + render helper

no_commit_reason: review_gate 失败 / allowed_files 外冲突 → 不 commit

final_output:
  - DONE / BLOCKED + 改动文件 + 验证输出 + review_gate verdict + commit hash
  - 2 件套 path 抽查
```

---

## 渲染 + 派工流程

```bash
# 1. 大象填 YAML（write_file 或手工）
# 2. 渲染成 markdown brief
python3 ~/.hermes/skills/devops/hermes-routing-brain/scripts/render_brief.py \
    --yaml /tmp/brief_input.yaml \
    --output /tmp/<profile>_<target>_brief.md

# 3. 派工（文件 + cat，不用 heredoc 嵌 $(...)）
hermes --profile <profile> chat -q "$(cat /tmp/<profile>_<target>_brief.md)" --yolo

# 或用 hermes_dispatch_brief.py 跑 background
HERMES_PROFILE=<profile> HERMES_BRIEF_FILE=/tmp/<profile>_<target>_brief.md \
    python3 ~/.hermes/skills/devops/hermes-routing-brain/scripts/hermes_dispatch_brief.py
```

---

## 字段填写要点

### scope
- 1-5 行，说明任务目标 + 当前阶段
- 不要写成完整 brief（9 字段本身就是 brief）

### risk_tier
- `low`：单文件 docs / 小改 / 低后果
- `medium-low`：多文件 / 可逆 / 有 review_gate 保护
- `medium-high`：跨模块 / cron 配置 / 可逆但需谨慎
- `high`：不可逆 / provider/key/权限 / 实盘 / 对外发送

### allowed_files / forbidden_files
- **逐文件**（不用目录通配除非确实整个目录都可改）
- forbidden_files 常含 `cron/jobs.json` / `config.yaml` / `.env`
- 对账：allowed_files 与 forbidden_files **不重叠**

### implementation
- 编号列表，每步可执行
- 最后一步通常是 review_gate + commit

### verification
- 每条都是可跑的命令 + 期望结果
- `assert` / `grep` / `bash -n` / `--help` / test render

### source_gate
- commit 前置条件列表
- 含 commit message 建议
- 含 stage 约束（只 stage allowed_files，不 `git add -A`）

### no_commit_reason
- 一句话：什么情况下不 commit
- 执行角色跑 review_gate 失败时**必须**走此条

### final_output
- 期望执行角色回传的格式
- 通常：`DONE / BLOCKED` + 改动文件列表 + 验证输出摘要 + commit hash
