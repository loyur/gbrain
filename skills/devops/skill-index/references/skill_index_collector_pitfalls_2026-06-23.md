# skill_index_collector 已知 Pitfall 复盘（2026-06-23，朱雀 L4 方案）

> **触发**：首次 `run_count >= 3` 触发 `--apply` 时必爆。
> **范围**：~/.hermes/scripts/skill_index_collector.py（30KB / 801 行）+ ~/.hermes/scripts/skill_index_cron.sh
> **不修后果**：SupremeFormless 等带子模块的 skill 被破坏（子模块目录整体搬到 `.disabled/`），同时 shutil.move FileNotFoundError。

## 根因（两类并存）

### Bug A — submodule 误收录（结构性）

**链路**：

```
scan_skills (line 142-182)
  └─ os.walk 递归扫描 ~/.hermes/skills/
     └─ SKIP_PATH_TOKENS = (/.archive/, /.hub/, /logs/, /.curator_backups/, /test/, /fixtures/, /examples/)
     └─ **没有跳过 SupremeFormless 子目录的 token**
     └─ root = ~/.hermes/skills/SupremeFormless/modules/strategies 时：
        - SKILL.md 存在 → 收录
        - name = frontmatter `supremeformless-modules-strategies`
        - dir_name = "strategies"
        - path = .hermes/skills/SupremeFormless/modules/strategies
        - abs_path = ~/.hermes/skills/SupremeFormless/modules/strategies
        - category = "SupremeFormless"
        - disabled = False

dedup_skills (line 185-200)
  └─ 按 name_lower 去重
  └─ 顶层 name_lower = "supremeformless"
  └─ 子模块 name_lower = "supremeformless-modules-strategies"（**不同**）
  └─ **不合并 → 两者都保留**

enrich + classify (line 347-359)
  └─ use30=0 / use90=0 / use365=0 / pinned=False / referenced_by_core=False
  └─ classification = "unused"

compute_actions (line 446-457)
  └─ consecutive_unused >= 3 + not disabled + classification=unused + not pinned
  └─ **进入 disable_list**
```

**实测**（2026-06-23 dry-run）：

```
proposed_disable 含 7 个 SupremeFormless 子模块：
  supremeformless-monitor              | .hermes/skills/SupremeFormless/monitor
  supremeformless-stock-pool           | .hermes/skills/SupremeFormless/stock_pool
  supremeformless-trading-day-summary  | .hermes/skills/SupremeFormless/supremeformless-trading-day-summary
  supremeformless-modules              | .hermes/skills/SupremeFormless/modules
  supremeformless-modules-strategies   | .hermes/skills/SupremeFormless/modules/strategies
  supremeformless-modules-news         | .hermes/skills/SupremeFormless/modules/news
  supremeformless-modules-pnl          | .hermes/skills/SupremeFormless/modules/pnl
```

### Bug B — disable 顺序破坏（顺序）

**apply_actions (line 485-496)**：

```python
for s in disable_list:                  # 按 os.walk 天然顺序遍历
    ok, info = _apply_disable(s, state)
```

**实测 disable_list 顺序**（2026-06-23 dry-run 抓取）：

```
1. supremeformless-monitor              → shutil.move(SupremeFormless/monitor,          .disabled/monitor)          # OK
2. supremeformless-stock_pool           → shutil.move(SupremeFormless/stock_pool,       .disabled/stock_pool)       # OK
3. supremeformless-trading-day-summary  → shutil.move(SupremeFormless/supremeformless-trading-day-summary, .disabled/supremeformless-trading-day-summary) # OK
4. supremeformless-modules              → shutil.move(SupremeFormless/modules,          .disabled/modules)          # OK — 但移走了 modules/ 整棵树
5. supremeformless-modules-strategies   → shutil.move(SupremeFormless/modules/strategies, .disabled/strategies)  # ❌ src 不存在
6. supremeformless-modules-news         → shutil.move(SupremeFormless/modules/news,     .disabled/news)             # ❌ src 不存在
7. supremeformless-modules-pnl          → shutil.move(SupremeFormless/modules/pnl,      .disabled/pnl)              # ❌ src 不存在
```

**根因**：os.walk depth-first 父目录先于子目录遍历，而 `disable_list` 直接用 `for s in skills` 顺序，未按 path 深度倒序排序。

## 修复方案（推荐 A）

### 方案 A — filter_submodules + 深度倒序（双层防御）

**改动点**（总 ~25 行）：

1. **新增 `filter_submodules(skills)` 函数**（~10 行）：path 是其他 skill path 前缀的项排除
   ```python
   def filter_submodules(skills):
       paths = {s["path"] for s in skills}
       return [s for s in skills if not any(
           other != s["path"] and s["path"].startswith(other + "/")
           for other in paths
       )]
   ```
2. **main 流程插入**（2 行）：`scan_skills` → `dedup_skills` → **`filter_submodules`** → `enrich`
3. **`compute_actions` 后排序**（1 行）：`disable_list.sort(key=lambda s: -len(s["path"].split("/")))`

**为什么不写 SKIP_PATH_TOKENS**：

- 写死 `/SupremeFormless/` 路径 → 未来主公新增子模块时再中招
- 其他 skill（如 `finance-stock-sweep/`、`devops/` 内部嵌套）也漏
- 静态白名单 vs 动态识别 → 选动态

### 方案 B — 仅深度倒序排序（兜底不充分）

- 改动量：~3 行
- **仍误 disable 子模块**：只是不再抛异常，**仍会破坏 SupremeFormless skill 完整性**
- 不推荐作为主方案，可作为方案 A 的额外兜底

### 方案 C — 写死 SKIP_PATH_TOKENS（淘汰）

- 静态白名单无法应对动态目录变化
- 直接淘汰

## 验证三件套

### 1. dry-run（零风险，必先做）

```bash
python3 ~/.hermes/scripts/skill_index_collector.py 2>&1 | grep "建议 disable"
# 预期：proposed_disable 不含 supremeformless-modules-* / supremeformless-monitor / supremeformless-stock-pool / supremeformless-trading-day-summary / supremeformless-modules
# 顶级 supremeformless 父 skill（use30/90 高 → core）本来就不会进 unused 列表
```

### 2. 真跑（必须备份）

```bash
# 备份
cp -a ~/.hermes/skills ~/.hermes/skills.backup-$(date +%Y%m%d-%H%M%S)
cp -a ~/.hermes/reports/skill-index ~/.hermes/reports/skill-index.backup-$(date +%Y%m%d-%H%M%S)

# 强制 APPLY
echo 4 > ~/.hermes/reports/skill-index/.cron_run_count
bash ~/.hermes/scripts/skill_index_cron.sh

# 验证
# - applied.failed 为空
# - applied.disable 不含 7 个 SupremeFormless 子模块
# - .disabled/ 不出现 strategies / news / pnl / modules / monitor / stock_pool / supremeformless-trading-day-summary
# - .hermes/skills/SupremeFormless/modules/strategies/SKILL.md 仍存在
```

### 3. 回滚

```bash
rm -rf ~/.hermes/skills
mv ~/.hermes/skills.backup-<ts> ~/.hermes/skills
rm -rf ~/.hermes/reports/skill-index
mv ~/.hermes/reports/skill-index.backup-<ts> ~/.hermes/reports/skill-index
echo 0 > ~/.hermes/reports/skill-index/.cron_run_count
```

## 派工 Brief 模板片段

```yaml
profile: qinglong
goal: |
  给 ~/.hermes/scripts/skill_index_collector.py 加两段防御：
  (a) scan_skills 后增加 filter_submodules() 过滤 submodule（~10 行）
  (b) compute_actions 后对 disable_list 按 path 深度倒序排序（~3 行）
context: |
  - 当前 .cron_run_count=3，下次 cron 跑将首次触发 APPLY
  - dry-run 显示 proposed_disable 含 7 个 SupremeFormless 子模块
  - 顺序 parent (modules) 先于 children (modules/strategies) → FileNotFoundError + 破坏父 skill
scope:
  - 仅修改 ~/.hermes/scripts/skill_index_collector.py
  - 新增 2 段代码：filter_submodules 函数 + disable_list 深度倒序排序
  - 不修改 SKIP_PATH_TOKENS
  - 不修改 SKILL.md frontmatter
  - 不修改 skill_index_cron.sh
red_lines:
  - 必须先备份 ~/.hermes/skills 才能进入真跑验证
  - 真跑前 dry-run 必须显示 proposed_disable 不含 7 个 SupremeFormless 子模块
  - 真跑后必须验证 .disabled/ 不出现 strategies / news / pnl / modules / monitor / stock_pool / supremeformless-trading-day-summary 目录
verify:
  1. dry-run: proposed_disable 不含 7 个 SupremeFormless 子模块
  2. dry-run: 顶级 supremeformless 仍 core 分类
  3. dry-run: 其他真顶级 skill 的 disable 决策不受影响
  4. 真跑: APPLY 跑完，applied.failed 空，applied.disable 不含 7 个
  5. 真跑: 文件系统验证 .disabled/ 干净、SupremeFormless 子模块完整
review_gate: tier=低 (L1 白虎直审)
  风险等级：低（改动 < 30 行、单文件、不触碰 skill 目录）
```

## 风险评估

| 维度 | 当前 | 方案 A 修复后 |
|---|---|---|
| 误 disable 风险 | 100%（必破坏 SupremeFormless） | 极低（filter + 排序双层兜底） |
| 漏 disable 风险 | — | 0%（顶级 skill disable 决策完全不受影响） |
| state.json 兼容 | — | 不变（7 个 SupremeFormless 子模块从未 disable 过，无 original_paths 残留） |
| 历史 latest.json | — | 保留全量记录，下次 diff 显示 "unused → standby" 分类变化（预期） |
| .disabled/ 现有 41 个 entry | — | 不受影响（都是真顶级 skill 的 disable 副本） |
| rainevo-curator 集成 | — | 正向：不再误把 SupremeFormless 子模块移走 |

## 通用模式提炼（跨 skill 可复用）

本 bug 是 "**递归扫描 + 批量变更层级资源**" 类工具的典型坑，跨场景可复用：

1. **嵌套元数据 ≠ 独立实体**：递归扫描时如果遇到嵌套元数据文件（如 SKILL.md、package.json、manifest），其 name/id 与父不同则会被 dedup 漏掉 → 必须按"路径前缀"显式识别 submodule
2. **批量变更前必须排序**：bulk mutation（move/delete）层级资源时，**父先于子必然导致子 src 悬挂** → 按 depth descending 排序
3. **dry-run 输出是根因金矿**：APPLY 模式工具的 dry-run 输出里，`proposed_action` 列表本身就是结构性 bug 的诊断信息 —— 看是否有"path 是另一个 path 前缀"的项
4. **L4 方案验证三件套**：dry-run → 备份后真跑 → 回滚命令 —— 是任何不可逆操作的标配