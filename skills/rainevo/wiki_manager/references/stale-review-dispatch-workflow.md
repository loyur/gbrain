# Stale Wiki Review + Compile 派工工作流

> 适用于 `wiki-review-notify` cron 推送的 `>N 天未审` 列表 → 派玄武审 + 编译。
> 配合 `references/notify-review-contract.md`（JSON 字段）、`hermes-routing-brain` §角色速判（玄武直派）使用。

## 触发

- `wiki-review-notify` cron（默认 22:30 每天）→ 调 `python3 -m skills.rainevo.wiki_manager notify-review --days 14 --limit 20` → 输出 JSON → `scripts/wiki_review_notify.sh` 渲染推 Feishu
- cron 任务 ID 通常 `f8cfe63e-...` 形式（见 `cron/jobs.config.json` `wiki-review-notify` 段）

## 关键路径约定（与 memory + AGENTS.md 一致）

| 概念 | 路径 |
|---|---|
| **Vault 根** | `/Users/loyuruan/.hermes/skills/rainevo/memory/macwiki/` |
| 编译产物 | `<vault>/finance/compiled/...` |
| 原始输入 | `<vault>/finance/raw/...` |
| notify JSON 报告 | `~/.hermes/run/wiki/review_notify_<domain>_<YYYYMMDD>.json` |
| review_notify 脚本 | `~/.hermes/skills/software-development/hermes-config-mgmt/scripts/wiki_review_notify.sh` |

> ⚠️ **Vault 根不是 `~/macwiki/`** — 后者曾被删/移到 Trash；当前真实位置在 `.hermes/skills/rainevo/memory/macwiki/`。**所有 4 profile 都有**同名软链/同步副本（xuanwu/qinglong/zhuque/baihu/qingshe），但写入以 default 为准。

## Git 边界

- `memory/macwiki/` 和 `memory/macraw/` 下的所有数据（`finance/`、`ai/`、`reading/`）→ **不走 git**（按 memory + AGENTS.md）
- `wiki_manager/SKILL.md` / `references/` / `scripts/*.py` → **走 git**（按 `gates.md`）
- `wiki_manager/prompts/` → **不走 git**（编译流水线只读它，不进版本）
- 编译后改 5 篇 compiled 文件 → **不 commit**；如顺手改 `wiki_manager/scripts/*.py` → 走 review_gate + auto commit

## 派工决策（按 hermes-routing-brain §角色速判 + §难度判定）

| 待审数 | 派工 | 载体 |
|---|---|---|
| N ≤ 10 | 玄武 L1/L2 直派 | `hermes --profile xuanwu chat -q "..." --yolo --cli -Q`（**brief 必先 write_file**，按 Pitfall 70）|
| N > 10 | Kanban 分批 / 多 profile 后台 | 多 `hermes --profile` 进程或 Kanban dispatcher |
| 同一执行角色 2 次失败 | 升级朱雀 | 派 `zhuque` 出根因方案 → 重派 xuanwu |

**不派朱雀**（除非主公明示 / 2 次失败）— Wiki 审 + 编译是玄武主路径。

## 两步工作流（玄武执行）

### Step 1: 审（每篇 1 行 review notes）

对每篇 stale compiled 文件，玄武读 + 对比 raw，回答 3 件事：

1. **内容是否仍准确**（数据/数字/引用是否过期、错误、缺失）
2. **格式是否符合 wiki_manager 标准**（frontmatter / 章节结构 / 引用规范 / **50KB 上限**）
3. **是否需要重编译**（内容正确 + 仅刷新 freshness → 走 compile；内容过期或错误 → 标具体修订点 + 走 compile）

**每篇 1 行输出格式**：
```
• <path>：<结论 emoji> <一句话>（<可选 raw 状态>）
```
- ✅ 保留 — 内容正确 + raw 未变
- 🔄 需重编 — 内容过期 / 错误 / raw 已变
- ⚠️ raw 缺失 — raw 已被清理/归档到 `_archived`，compiled 保留为历史

### Step 2: 编译（按 Step 1 结论分流）

| 结论 | 动作 |
|---|---|
| 🔄 需重编 | 触发 `python3 -m skills.rainevo.wiki_manager compile --domain finance --since <raw_mtime>` 或 file-specific compile |
| ✅ 保留 | 跳过 |
| ⚠️ raw 缺失 | **不删 compiled**，仅标"raw 缺失，compiled 保留为历史" |

> ⚠️ **`wiki_manager compile` 不会自动重编译存量**（按 `wiki_manager/SKILL.md` §模板/代码更新不自动触发存量重编译）— 重编必须显式触发。

## Brief 模板（派玄武骨架）

```markdown
# Brief — 玄武审并编译 N 篇 Wiki 待审（>N 天未审）

## 任务
- 触发：cronjob `wiki-review-notify`（job_id `xxx`）HH:MM 报出 N 篇 wiki 待审
- N 篇路径（每篇给绝对 + 相对 vault 两种形式）：
  1. <相对 path>（<stale_days> 天未审，updated <mtime>）
  2. ...

## 角色与通道
- 角色：玄武 `xuanwu`（model: `zai/glm-5-turbo`，fallback: `deepseek-v4-flash`）
- 通道：直派
- 载体：`hermes --profile xuanwu chat -q "$(cat /tmp/xuanwu-wiki-review-brief.md)" --yolo --cli -Q`
- 不派朱雀

## 用户约束
- 优先派玄武（Wiki 类）做审 + 编译
- macraw/macwiki 数据**不走 git**
- 不写死硬代码（路径、端口）

## 两步流程
- Step 1: 审（每篇 1 行 review notes）
- Step 2: 编译（按 Step 1 结论分流）

## 边界
### 允许改动路径
- N 篇 compiled 绝对路径（每篇）
- N 篇对应的 raw 路径（如审需对比）
- `wiki_manager/`（如顺手修脚本/配置）

### 禁止改动路径
- 其他 wiki 域（ai/、reading/、其他 finance 章节）
- `cron/jobs.*`（除非 cron bug 需修）
- `profiles/*/config.yaml`
- 其它 4 profile 的 skills/rules/memory
- `~/.Trash/...`

### wiki/git 范围
- N 篇 compiled → **不走 git**
- `wiki_manager/scripts/*.py`、`references/*.md`、`SKILL.md` → **走 git**（如改）
- 禁止 `git add -A` / `--all` / `.` — 必精确 pathspec

### 高后果
- 无（Wiki 审/编主路径，可逆）

## 验收
### Fresh verification
1. N 行 review notes（每篇 1 行）
2. 编译状态（触发的 compile 命令 + 输出末尾检查）
3. 可选：重跑 `notify-review --days 14` 验证 freshness

### Review gate
- **仅在改了 wiki_manager 内部**时才跑 `bash scripts/review_gate.sh --tier low --single-review`
- 只改 macraw/macwiki 内文件 → **不跑**（没东西可 review）

### 结晶（按 gates.md 第 102 行）
- 触发条件：发现新"过期判定"模式 / "raw 缺失"边界 / 流程缺陷
- 命令：`cd /Users/loyuruan/.hermes && python3 -m skills.rainevo.cli crystallize --task "xuanwu-wiki-review-N-stale-YYYY-MM-DD" --verdict <pass|pass-with-note> --conclusions "<最多 5 条>" --domain process`
- 完全平凡（5 篇都保留 / 都成功重编）→ **不 crystallize**

### commit
- 仅 wiki_manager 内部改动 → `git add <精确 pathspec>` + review_gate 通过后 auto commit
- macraw/macwiki 内文件 → **不 commit**

## 回传（玄武必报 6 段）
1. N 行 review notes
2. 编译结果（哪些重编 / 哪些跳过 / 失败原因）
3. raw 端对比发现
4. 改动文件清单（精确路径）
5. commit hash（如有）
6. 阻塞项 / 下一步建议

## 派工不变量
- 玄武只审 + 编译 N 篇，不动其他 wiki / cron / profile
- 玄武不调大象代 commit
- 玄武不写 memory（config `memory_enabled: false`）
- 玄武不跨 profile 写文件
- 玄武不重跑 review_gate（无改动时）
- 大象派工后跑 2 件套 fresh verification（角色汇报 + path 抽查）

## 派工载体（严格按 Pitfall 70）
```bash
# 1. write_file 写 brief
write_file(path="/tmp/xuanwu-wiki-review-brief.md", content="<完整 brief>")

# 2. 派工命令（纯 command substitution，无 heredoc 嵌 $()）
cd /Users/loyuruan/.hermes && hermes --profile xuanwu chat -q "$(cat /tmp/xuanwu-wiki-review-brief.md)" --yolo --cli -Q
```

## 大象派工后 2 件套验收（按 Pitfall 41）

1. **件套 1 角色汇报**：玄武回传上面"回传"6 段
2. **件套 2 path 抽查**（大象跑）：
   - `git status` + `git diff --stat`（如玄武改了 wiki_manager 内部）
   - 对账 brief 允许/禁止路径
   - 列 `actual_changed_files` / `outside_allowed` / `hit_forbidden`
   - 任一越界 → DONE_WITH_CONCERNS / BLOCKED

## 常见 Pitfall（玄武派工必避）

1. **macraw/macwiki 数据不走 git** — 改了 5 篇 compiled 文件不要 commit
2. **`wiki_manager compile` 不自动重编译存量**（`wiki_manager/SKILL.md` §模板/代码更新不自动触发存量重编译）— 重编必须显式触发
3. **JSON 字段 `title` / `days_since_review` 不存在** — 必须读 `path` + `stale_days`（按 `notify-review-contract.md`）
4. **Vault 根在 `.hermes/skills/rainevo/memory/macwiki/`**，不是 `~/macwiki/`
5. **Brief 必先 write_file** 再 `$(cat ...)`（Pitfall 70）— 绝不用 `cat <<EOF` 嵌 `$()`
6. **玄武 memory disabled**（`config.yaml` `memory_enabled: false`）— 不能写 memory
7. **其他 4 profile 的 skills 跨 profile 软保护** — 玄武只写 default profile 资产
8. **5 篇路径全部列出** — 玄武不必自己 find，但 brief 必须列绝对 + 相对两种形式

## 验收成功标志

- N 行 review notes（每篇 1 行结论）
- 重编文件 mtime 更新（fresher than stale threshold）
- 重跑 `notify-review --days 14` → 原 N 篇从 top_stale 消失
- 改 wiki_manager 内部时：`git log` 显示 commit + `git show <sha> --name-only` 匹配允许路径
- 无越界 commit / 无跨 profile 写 / 无 memory 写入
