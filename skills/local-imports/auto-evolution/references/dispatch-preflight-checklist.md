# 派工前 Preflight Checklist（2026-06-20 主公固化）

> 派工前必跑 5 步，避免 27B 跑空 / mixed commit / trace 冲突等 governance violation。

## 5 步 Checklist

### 1. brief 文件存在性 + 内容非空（**关键**）

```bash
ls -la /tmp/<brief_filename>.md
head -10 /tmp/<brief_filename>.md
```

- ✅ 文件存在 + 内容非空
- ❌ **不**派工（如文件不存在，27B 跑空立即退 exit 0，浪费一轮派工）

### 2. brief 不含 markdown 渲染陷阱

- ❌ `***` placeholder（markdown 截断）
- ❌ 嵌套 heredoc-in-$(...)（bash parse error）
- ✅ 关键字段名 plain text

### 3. brief 已列 allowed_files + forbidden_files

```markdown
allowed_files:
  - /Users/loyuruan/.hermes/skills/local-imports/auto-evolution/SKILL.md
forbidden_files:
  - /Users/loyuruan/.hermes/cron/jobs.json
  - /Users/loyuruan/.hermes/config.yaml
  - any provider/key/permission files
```

### 4. working tree 状态记录到 brief

```bash
cd /Users/loyuruan/.hermes && git status --short | head -20
```

把 M/D/?? 摘要写到 brief 让 27B 知背景（避免 27B 误 stage working tree M 全部 = mixed commit）。

### 5. trace_dir 编号起点（防 daily_cron trace_01/02 覆盖）

```bash
ls -la /Users/loyuruan/.hermes/reports/agent_artifacts/<today>/
```

- 如有 `trace_*.json` 已有 → brief 写"trace_05.json 起点"
- daily_cron 跑过 → 必有 trace_01/02，manual 起点 trace_05+

## 实战案例（2026-06-20）

### Case 1: brief 文件不存在 → 27B 跑空立即退

- **事故**：白虎审查派工（proc_fe1e5ffb8869 / PID 47233）—— 大象直接 `cat /tmp/baihu_audit_7_commits_brief.md` 但文件没写 → cat 失败 → $(cat) = 空 → 27B 收到 -q "" → 跑空立即退 exit 0
- **症状**：exit 0 看起来正常，实际空跑
- **修法**：写 brief 前必 `ls + head` 验证；这次发现后立即 SIGTERM + write brief + 重派
- **预防**：本 checklist 第 1 步

### Case 2: working tree M 残留 → 27B mixed commit

- **事故**：E1 commit ef99ef16 含 routing-brain SKILL.md +316 -3（brief 预期 ~35 行 Brief Guard，实际 +281 行 v1.16 update 残留混入）
- **根因**：27B 用 `git status` 判 scope 而非 `git diff --cached --stat`（违反 §Pitfall AE-5）
- **修法**：brief 显式列 allowed_files + forbidden_files + "commit 只 stage allowed_files"；27B 用 git diff --cached 判 scope
- **后续**：O2 commit cd11b4af 守规矩只动 1 个 allowed_files（**没复发**）

### Case 3: 派工后立即 review+commit（**新规时效铁律**）

- **规则**：subagent 回执 1 turn 内必跑：
  1. `git show --stat <commit>` 2 件套 path 抽查
  2. `git status --short` 验证 working tree 干净
  3. `git log --oneline -N` 看 commit 推进
  4. 立即派下一项（**不** idle 不堆）
- **坑**：堆着不收 = governance violation（27B/青龙/朱雀 跑完产物堆在 working tree）
- **实战**：6 commits 平均 <2 min review+commit 延迟
- **memory 已落**：用户偏好 §"派工后立即 review+commit"

### Case 4: brief premise 错 → 27B 主动 reconcile

- **事故**：brief 写"commit 58 untracked 文件"——实际 33 untracked + 25 already-tracked
- **27B 行为**：主动报告"58 → 33 reconciliation: brief premise 错但 commit 正确" + 只 stage 33 真正 untracked 不重 commit 已 tracked
- **价值**：27B 派工时如发现 brief premise 错，应主动 reconcile 而非僵化执行

## 反例信号

- 派工后未跑 `git show --stat` 2 件套 → 越界 mixed commit 可能溜过
- 派工后未跑 `git status --short` → working tree 残留可能未察觉
- brief 派工前未 `ls + head` 验证 → 27B 跑空（exit 0 假象）
- working tree 残留 M 未在 brief 提示 → 27B mixed commit 风险