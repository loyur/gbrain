# Brief Working Tree Preflight（AE-17 / AE-18 / AE-19 应用，2026-06-24 实战）

实战场景：27B ollama 迁移 batch1a（4 commit 派工 + 1 主动 fix），subagent 在 working tree 已有 17 M + 3 untracked 状态下派工。**brief 必含的 4 段 preflight**（避免 27B 主观判断 + 避免 interrupt 漏 wiki/crystallize）。

## 1. 派工 brief 必加段：Working Tree Preflight

```markdown
## Working Tree Preflight（必填）
1. `cd $HOME/.hermes && git status --short` → 列出所有 M + D + untracked
2. **按主题分组** M：每个 commit 一个主题（如 27B 迁移 / wiki 类目 / devops SKILL）
3. **明确 allowed_files** 列表 per commit（commit N: [file1, file2, ...]）
4. **明确禁 stage** 列表（如 wiki_manager/ + wiki_classification.yaml + tests/）

## 2 件套 path 抽查（必填，AE-9 防御）
- `git diff --cached --stat` → 只看 staged 区域，应只含 allowed_files
- `git show --stat HEAD --name-only` → 改后验证
- 越界 = `git reset --soft HEAD^` + 拆 hunk（**需要大象 amend 授权**）
```

**反例信号**：
- 派工 brief 没 working tree 段 → 27B 主观判断
- 派工 brief 只列"commit N" 没说 allowed_files → 27B git add -A
- 派工 brief 没禁 stage 列表 → 27B 把 working tree 残留一起 commit

---

## 2. 派工 brief 必加段：Archive 处理（AE-18）

working tree 已有 staged R `image-vlm/* → archive/image-vlm/*` 时：

```markdown
## Archive 处理（禁 source rm 不 add archive）
- 方式 A：`git mv source/* archive/dst/` + 1 commit (rename)
- 方式 B：`rm -rf source/* archive/dst/*` + commit D
- 方式 C（危险）：`rm source/*` 但 archive untracked → **禁止**
```

**反例信号**：
- `D source/file` (unstaged) + `?? archive/dst/file` (untracked) 同时存在 → archive 任务未完成
- `git ls-files archive/dst/` 返回空 → archive 内容 disk 有但 git 没追踪

**实战案例**：2026-06-24 batch1a 末态 `image-vlm` 处于方式 C（disk 有兜底但 git 不知道）。sub-batch 1b 必须用 `git mv` rename 才能 commit。

---

## 3. 派工 brief 必加段：Wiki + Crystallize 不放最后（AE-19）

```markdown
## Wiki Record + Crystallize 必填段（per AE-10 时效铁律 + AE-14 5 条限制）
- 必填 step 5（**不**放最后避免 interrupt 漏）
- 每个 commit 后立即 append wiki stub（trace_NN 写好就 append）
- 5 条原子结论：<commit 状态>; <关键 pitfall>; <技术发现>; <流程教训>; <剩余风险>
- crystallize 命令：`python3 -m skills.rainevo.cli crystallize --conclusions "<5 atom>"`
```

**反例信号**：
- interrupt 时 wiki record mtime 仍早于 subagent 启动 → wiki 未写
- pending_fusion_write.jsonl mtime 不变 → crystallize 未跑
- 主公发新消息打断 subagent → 大象立即收口（不等下个 session）

**实战案例**：2026-06-24 batch1a interrupt 在 final verification V3 grep + V4 Ollama 27B 步骤，5 commit + trace_01-04 落地，wiki record + crystallize 未跑（待大象收口）。

---

## 4. 派工 brief 必加段：根因 fix 边界（AE-16）

```markdown
## 根因 fix 边界（AE-5 应用）
- 允许 fix 范围：与 commit 主题同一目录 / 同一函数 / 同一 config pin
- 不允许 fix 范围：跨模块、跨语言、跨 owner
- 改 allowed_files 外的文件 = 必须在 wiki record 标注"超 brief 字面"
- 同一模块的"顺手 fix"应拆独立 commit（不混入原 commit）
```

**反例信号**：
- commit message 与 diff 描述不一致
- git show --stat 显示文件数 > brief allowed_files
- working tree 残留 M 在 commit 后消失 = pre-existing 被 commit

**实战案例**：2026-06-24 batch1a commit 696f2a0b（finance_manifest.py COMPILED_DIR 三层 fallback，主公按 AE-5 流程接受）

---

## 实战对照（2026-06-24 batch1a 5 commit）

| commit | 文件数 | 文件列表 | brief 范围 |
|---|---|---|---|
| 1.1 (6d24b3d7) | 3 D | plist + start + guard | ✓ |
| 1.2 (f42bacbd) | 1 M | dispatcher | ✓ |
| 1.3 (81b4a593) | 6 M | qwen27b×3 + smallcode + roles + model-tiers | ✓ |
| 1.4 (5e9de029) | 6 M | SF 4 + rainevo 2 (finance_industry_sweep + industry_keyword_matrix) | ✓ |
| 1.4b (696f2a0b) | 1 M | finance_manifest (超 brief) | AE-5 接受 |

**brief working tree 段写了对的**：13 文件 4 commit + 禁 stage 列表（image-vlm R / devops / auto-evolution SKILL.md / wiki_manager / wiki_classification / tests / weekly_skill_upgrade / registry / untracked）。subagent 严格按 allowed_files stage，5 commit scope 全部正确（除 1.4b 主动 fix AE-16）。

**brief wiki + crystallize 段放最后**：subagent interrupt 时漏掉 → AE-19 触发。

**brief archive 段没显式**：subagent 决定 image-vlm 不 archive（方式 C 危险）→ AE-18 触发，待 sub-batch 1b 用 `git mv` rename。
