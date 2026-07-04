# 治理纪律 Pitfalls（AE-10/12/13/19/20/21）

> 汇总时效铁律、brief 纪律、interrupt 收口、元规则边界等治理级 pitfall。

## AE-10: 派工后立即 review+commit 时效铁律（主公 2026-06-20 固化）

**铁律**：subagent（27B / 青龙 / 朱雀 / 青蛇 / 白虎）回执后，**1 turn 内**必须跑完以下 4 步：
1. 读 stdout + commit hash 解析
2. `git show --stat <commit_hash>` 验证只动 allowed_files
3. 跑 `CODEX_REVIEW_PATHS=<allowed_files> bash scripts/review_gate.sh --uncommitted`
4. 立即派下一项 subagent（不 idle 等）

**不堆** = governance violation：
- 27B / 青龙 / 朱雀 跑完产物堆在 working tree = 不允许
- "等等再 commit" = 错；"先派下一项再补 commit" = 错

**大象派工后绝不**做：静默等通知 / 先看其他事 / 等主公确认 / 拖到下个 turn

---

## AE-11: 派工命令 cd 路径必须与 brief **逐字符**一致

### 症状

大象 write_file brief 时按 `/Users/loyuran/.hermes` 双 n 路径写；但派工 terminal command cd 打单 n → bash cd 失败 → exit 1 → 无 commit 但浪费 1 turn。

### 修法

推荐用 `$HOME/.hermes` 变量消除手误。派工前 5 秒检查：`ls "$HOME/.hermes"` 验证存在。

---

## AE-12: brief `no_commit_reason` 必须**严格**明确

### 症状

大象误判 tracked file 改动为"no commit"（如 config.yaml 改 base_url + 7 plist 删除 = 非 source 改动）→ 主公质疑"为何不 commit"。

### 正确判断

"no commit" 真的边界：
1. 改动仅在 .gitignore 拒绝的路径
2. 改动仅在 Ollama local model store（非 git repo）
3. 改动仅在 daemon 状态 / hermes runtime state
4. 改动全部是运行时副作用

**tracked file 改动 = 必须 commit**。"config 改动" / "launchd 改动" 都不是 no_commit 的合理理由。

### 修法

**brief `commit_required` 段模板**：
```markdown
commit_required: yes
- 必须 commit source 改动（按主公 2026-06-20 固化新规）
- 1 commit 包含 N 类改动
- commit message: <type>(scope): <subject>
- CODEX_REVIEW_PATHS 限定为 allowed_files
- 跑 scripts/review_gate.sh 后 PASS → auto commit
- 2 件套 path 抽查确认只动 allowed_files
```

---

## AE-13: 派工前**必**先 write_file brief 再 cat 引用

### 症状

派工命令 `cat /tmp/<brief>.md` 但未先 write_file → cat 失败 → bash 空字符串 → hermes 收到空 brief → 27B 启动立即退（"Goodbye!"）。

### 修法

**派工命令模板强制 2 步**：
1. `write_file(path="/tmp/<brief>.md", content="<brief>")`
2. `terminal(background=true, command='cd "$HOME/.hermes" && hermes ... --yolo', notify_on_complete=true)`

派工前检查：`test -f /tmp/<brief>.md && echo "OK" || echo "MISSING brief — write_file first!"`

---

## AE-19: 27B 跑 final verification 时被 interrupt → wiki record + crystallize 没收口

### 症状

subagent 跑完 4-5 commit + trace_NN.json + final verification 步骤时，被 interrupt 打断。subagent 写 wiki record + 跑 crystallize 通常在最后 verification 之后，interrupt 后 wiki record 仍 fallback run 版本，crystallize 队列空。

### 修法——3 选 1

1. brief 必加段 `wiki record + crystallize 5 条原子结论` 是**必填**的 step，不放最后
2. 每个 commit 后立即写 wiki stub
3. **大象收口**：interrupt 后大象 1 turn 内手动 append wiki record + 跑 crystallize

---

## AE-20: 大象自身 rules/AGENTS/SOUL/skills 元规则变更按 gates.md §Commit 收口

### 症状

subagent 提交 commit 含 `rules/routing.md` + `profiles/baihu/config.yaml` 元规则变更，但按 gates.md 应由大象自己收口。

### 修法

**派工 brief 必加段（涉及元规则变更时）**：
```markdown
## 元规则边界（gates.md §Commit 应用）
- rules/*.md / AGENTS.md / SOUL.md / profiles/*/config.yaml / skills/<元规则>/SKILL.md 由大象自己收口
- brief 列 allowed_files 时**不**含元规则（除非显式授权 subagent）
- subagent commit 含元规则 = 大象收到回执 1 turn 内 review + 标注 "subagent 越权但接受" 或 revert
```
