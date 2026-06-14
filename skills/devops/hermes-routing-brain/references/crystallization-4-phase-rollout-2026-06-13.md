# Crystallization TCC 4 阶段上线（2026-06-13 落地实录）

> 朱雀原始方案见 `~/.hermes/.planning/solutions/crystallization-rule-2026-06-13.md`（37KB）。本文是**执行侧**的 4 阶段落地实录，含踩坑教训，给未来类似"规则+工具+审计+补漏"四件套任务复用。

## 触发场景

主公收紧"每次任务无论成败都结晶"规则时，发现当前 `rules/gates.md` 写的是"**需要结晶的**任务"（选择性），与主公预期"每次都结晶"不一致。需要**规则层 + 工具层 + 审计层 + 补漏** 四件套同步落地。

## 4 阶段标准路径

### Phase 1：规则先行（青蛇，中低难度 repo-contained）

**目标：** 改 5-6 个 Markdown 规则/模板文件，把"选择性"收紧为"默认强制 + 明确豁免"。

**典型文件清单：**
- `rules/gates.md`（结晶与 Commit 段）
- `rules/memory.md`（日常运行经验结晶段）
- `templates/dispatch-seed-rainevo.md`（派工模板第 7 条）
- `AGENTS.md`（流程第 3 条）
- `skills/devops/hermes-routing-brain/SKILL.md`（派工 SKILL）

**踩坑：**
- 派工 SKILL 修改需 `cross_profile=true`（本 skill 在 default profile 下，跨 profile 写有保护）
- `fix_brief.md` 模板可能**不需要改**——先 `read` 看是否含 crystallize 触发文字，没有则跳过
- 跑 `python3 scripts/check_hermes_layout.py --strict` 时若有 `learnings/` 等无关报错，是预存问题不阻断

**回传要点：** 改动文件清单 + 每处 diff 一句话 + commit hash + 自我 crystallize 的 task id。

### Phase 2：工具增强（青龙/白虎，中风险基础设施）

**目标：** 让 review_gate 在 auto commit 前自动 crystallize，新增 `task_crystallize.sh` 薄包装供失败/无 commit 任务使用。

**典型改动：**
- `scripts/review_gate.sh`：在 `do_auto_commit` 之前插入 `do_rainevo_crystallize_before_commit` 函数调用；加 `RAINEVO_*` env var 默认值
- `scripts/task_crystallize.sh`：新增薄包装，参数 `--task --verdict --domain --conclusions [--carrier --role --evidence]`，自动补 session/role/carrier/timestamp

**踩坑（必读，否则 review 流程全炸）：**
1. **`set -u` 严格模式**：所有 env var 引用必须 `${VAR:-}` 默认值，否则 unbound variable abort 整个脚本。`CODEX_REVIEW_AUTO_COMMIT_MESSAGE` 是高发点
2. **`commit=pending` 占位**：crystallize 时 commit hash 还不存在，写 `commit=pending`；commit 后由 review_gate receipt 关联 hash
3. **fallback raw 路径必须保留**：crystallize 失败 → raw write → receipt 标 `crystallize=fallback_raw_done`；**不**阻塞 commit
4. **`commit hash` 关联**：未来工具增强 `crystallize --commit <sha>` 或 `--update` 补 hash

**回传要点：** bash -n 结果、smoke test、review_gate 结果（low tier 跑通即可，high tier codex 必 fail-closed 因为 untracked 阻塞）、commit hash、bash 修改的精确行号。

### Phase 3：审计 + 补漏（玄武，Wiki/审计/补漏类）

**目标：** 新增 `audit_crystallization_coverage.py` 检测所有 commit 是否有关联 crystallize；并行补录历史漏掉的 commit。

**典型改动：**
- `scripts/audit_crystallization_coverage.py`：只读，输入 `--since --limit --json`；逻辑用 `skills.rainevo.cli recall` 检索
- 5-10 条 `task_crystallize.sh` 补录调用

**踩坑：**
- **审计 recall 精度差**：刚写入的 crystallize 还在 `pending_fusion_write.jsonl` 队列，未编入 recall 可搜索层。audit 报 missing **不代表** 补录失败，以 `task_crystallize.sh` 退出码 + 末行 `crystallize=done` 为准
- **审计输入**：`--since` 起点不要用太早的日期，否则 audit 会扫到大量历史 commit 都报 missing（已知未补）
- **fallback raw 也是 done**：bug 7.1（`=` boundary）触发 fallback，但脚本输出仍是 `crystallize=fallback_raw_done`，**不**算失败

**回传要点：** py_compile 结果、5 条补录结果、audit 输出（覆盖率）、commit hash、自我 crystallize。

### Phase 4：灰度转强制（大象，看覆盖率）

**目标：** 验证覆盖率 100% → 标记 Phase 4 done → 考虑移除 fallback 路径。

**当前未做（2026-06-13 收尾时）:**
- ⚠️ 2cb1450 正式 codex review 未闭环（codex fail-closed 因为无 uncommitted diff 可审），用户已接受
- ⚠️ 审计脚本 recall 精度未优化（pending fusion 写入即可，不影响 done 判定）

**主公拍板维度（Phase 0 一次性问完）：**
1. 是否接受"纯聊天/即时问答"豁免 → 保留豁免
2. 是否接受"高频 cron no-op 成功心跳按日/周聚合" → 允许
3. 是否授权 review_gate 修改 + 失败阻塞 commit → 阻塞
4. 是否新增 task_crystallize.sh + audit_crystallization_coverage.py → 是
5. 是否补录今天漏结晶的 commit → 是

## 派工分工参考

| Phase | 角色 | 理由 |
|-------|------|------|
| 1 | 青蛇 | Markdown 规则改动，repo-contained，中低难度 |
| 2 | 青龙/白虎 | 门禁脚本改动，影响 commit 链路；白虎可作为青龙 429 fallback |
| 3 | 玄武 | 审计 + Wiki 类任务，玄武的天然范围 |
| 4 | 大象 | 不执行，只看覆盖率汇总 |

**青龙 429 时的替代路径：** 白虎（openai-codex OAuth）能接手 Phase 2 工具增强，**前提是白虎接受"主动做工具改进"而不仅"review/排查后修复"**（这条边界主公 2026-06-13 已扩展）。详见 `rules/roles.md` 白虎段。

## 输出格式（执行角色回传）

成功时**默认静默**，按主公偏好（hermes-routing-brain 派工模板）。只在出错/阻塞/需决策时回传简表：

```text
## Phase X 完成

| # | 项 | 状态 |
|---|----|------|
| 1 | 改动文件清单 | 实际改了哪几个 |
| 2 | bash -n / py_compile | 0 |
| 3 | review_gate verdict | PASS / FAIL / block |
| 4 | commit hash | xxxxxx |
| 5 | 自我 crystallize task id | 2026-06-13 infra: <一句话> |
| 6 | 风险/发现 | 一条最多三句话 |
```

## 关联

- 朱雀方案：`~/.hermes/.planning/solutions/crystallization-rule-2026-06-13.md`
- 5 commits 落地（`0607766` / `1ea718e` / `ee0e47e` / `6e4d4c9` / `9c8e1b7` / `702f081` / `2cb1450` / `e9920f6` / `bad45a8`）
- hermes-config-mgmt SKILL.md "7. Crystallization TCC 实施 Pitfalls" 段——本 4 阶段的执行侧 pitfall 总结
