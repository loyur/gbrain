# macwiki 入口诊断与跨组件产出核验

> 主公在 macwiki 看不到 wiki 产物时的完整诊断-修复-验证 playbook。
> 2026-06-24 实战案例：每日信息汇总 6-24 早间档文件已生成但主公在 macwiki 看不到，最终修复 `finance_manifest.py` 硬编码 bug + `finance/index.md` wikilink + 补 manifest。

## macwiki 体系结构（2026-06-24 实测）

| 层 | 路径 | 作用 | git tracking |
|---|---|---|---|
| vault 根 | `~/.hermes/skills/rainevo/memory/macwiki/` | Obsidian vault 根，含 `.obsidian/`、`shoujidiannao-log.json` | ❌ `skills/rainevo/.gitignore → memory/macwiki/**` |
| 落盘目录 | `macwiki/<category>/<子目录>/YYYY-MM-DD.md` | 脚本产物 markdown | ❌（被 vault 根 gitignore 连带） |
| 入口索引 | `macwiki/<category>/index.md` | wikilink 入口（Obsidian 主页可见） | ❌ |
| Manifest | `~/.hermes/state/rainevo_reading/<category>_compiled_manifest.json` | 数据层索引（检索工具读这个） | ❌ 根 `.gitignore:69 /state/` |
| Obsidian 同步 | `macwiki/.obsidian/plugins/shoujidiannao/local-state.json` | Obsidian 端 vault 同步状态（手机电脑同步插件） | ❌ |

**finance 子目录结构**（2026-06-24 实测）：

```
macwiki/finance/
├── index.md                              # 入口（wikilink）
├── AI算力/                               # 已有正确子目录
├── 个股分析/                             # 已有正确子目录
├── 每日信息汇总/                         # 落盘目录（2026-06-24.md 等）
├── 每日简报/                             # 落盘目录
├── 交易规则/ 周期行业/ 宏观研究/ 政策/ 散户情绪/ 新能源/ 方法论/ 消费医药/ 金融地产/ 高端制造/ 行业基本面研究/
└── (无 compiled/ 子目录)                 # ⚠️ 旧 wikilink 错误指向
```

## 三层核验清单

主公"在 macwiki 看不到 X"时，按以下顺序核验，每层都给具体命令：

### 1. cron 状态层（jobs.json）

```bash
rg '"last_status":\s*"error"' /Users/loyuruan/.hermes/cron/jobs.json
rg '"id":\s*"<job-id>".*?"next_run_at"' /Users/loyuruan/.hermes/cron/jobs.json
```

- `last_status=ok` + `last_delivery_error=null` → cron 跑成功
- `last_run_at` 时间是否合理（是否在 `next_run_at` 之后 + schedule 频次内）
- `next_run_at` 未过期 = job 还没排到当前窗口（**不**算异常）

### 2. 落盘文件层（产物 .md）

找到对应脚本（如 `cron/no_agent/68f17d30-5b09-471a-94bd-9087b67428e8.sh`），`cat` 读它看 `PAGE_ROOT` 或 `OUT_DIR` 定义：

```bash
grep -E "PAGE_ROOT|OUT_DIR|BRIEF_DIR|OUTPUT_DIR" /Users/loyuruan/.hermes/scripts/<path-to-script>
```

然后 `ls -la` 验证：

```bash
ls -la <产物绝对路径>/<YYYY-MM-DD>.md
```

- 文件存在 + mtime 在 cron `last_run_at` 之后 + 字节数 > 0 → 落盘成功
- 缺文件 → 脚本没成功落盘（去查 cron 状态层）

### 3. 入口层（三道门，最常断链）

```bash
# 门 1: 入口 index.md wikilink 路径是否指向真实子目录
cat /Users/loyuruan/.hermes/skills/rainevo/memory/macwiki/<category>/index.md
# 找 [[compiled/<xxx>/|...]] 这种带 compiled/ 前缀的链接 → 大概率硬编码错误

# 门 2: manifest mtime 是否新鲜
stat -f "%Sm %N" /Users/loyuruan/.hermes/state/rainevo_reading/<category>_compiled_manifest.json
# 对比 ls 落盘文件 mtime，manifest mtime 应晚于落盘文件

# 门 3: Obsidian 同步插件是否收录新文件
stat -f "%Sm %N" /Users/loyuruan/.hermes/skills/rainevo/memory/macwiki/.obsidian/plugins/shoujidiannao/local-state.json
# local-state.json mtime 应晚于落盘文件 mtime
```

**已知断链模式**（2026-06-24 实战）：
- 门 1 断链：`index.md` 写 `[[compiled/每日信息汇总/...]]`，但 `finance/compiled/` 不存在 → Obsidian 端全 dead link
- 门 2 断链：manifest 6 天没刷（最新 6-18），新 daily 文件不在 manifest → 检索工具漏
- 门 3 断链：local-state.json mtime 早于产物 → vault 同步视角下新文件未注册

## finance_manifest.py 已知 bug class

**症状**：`scripts/rainevo_reading/finance_manifest.py` 第 38-44 行硬编码：

```python
COMPILED_DIR = (
    WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macwiki" / "finance" / "compiled"
)
```

但 `finance/compiled/` 子目录**根本不存在**。

**灾难性副作用**：直接 `python3 finance_manifest.py` 会先 WARNING + **用 0 entries 覆盖现有 manifest**（旧 3824 条瞬间变 0 条）。**绝对不能裸跑**。

### 修复模式（commit `696f2a0b` 实战模板）

把硬编码 `COMPILED_DIR` 改成 `_resolve_finance_dir(default)` 三层 fallback：

```python
def _resolve_finance_dir(default: Path) -> Path:
    # Tier 1: env var
    for env_name in ("RAINEVO_MACWIKI_FINANCE_DIR", "FINANCE_COMPILED_DIR"):
        env_val = os.environ.get(env_name)
        if env_val:
            p = Path(env_val).expanduser()
            if p.exists():
                return p.resolve()
    # Tier 2: state file
    state_path = Path("state/rainevo_reading/finance_paths.json")
    if state_path.exists():
        try:
            d = json.loads(state_path.read_text())
            if d.get("finance_dir"):
                p = Path(d["finance_dir"]).expanduser()
                if p.exists():
                    return p.resolve()
        except Exception:
            pass
    # Tier 3: default
    return default.resolve()

FINANCE_DIR = _resolve_finance_dir(
    default=WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macwiki" / "finance"
)
COMPILED_DIR = FINANCE_DIR  # 向后兼容别名
```

**参考实现**：`scripts/finance_industry_sweep.py` 的 `resolve_path()` 同款三层 fallback 模式。

### sync 必跑验证清单（5 步必跑，缺一不可）

1. **必备份**：
   ```bash
   cp state/rainevo_reading/finance_compiled_manifest.json \
      state/rainevo_reading/finance_compiled_manifest.json.bak.$(date +%Y%m%d_%H%M%S)
   ```

2. **review_gate**：`bash scripts/review_gate.sh` 必须过（tier=low, ≤50 行 diff）

3. **dry-run**（如脚本支持 `--dry-run`）：不写文件、不报 WARNING

4. **diff 现有条目**（用 python3-c 跑，单行命令）：
   ```python
   python3 -c "
   import json, glob
   baks = sorted(glob.glob('state/rainevo_reading/finance_compiled_manifest.json.bak.*'))
   bak = json.load(open(baks[-1]))
   new = json.load(open('state/rainevo_reading/finance_compiled_manifest.json'))
   bak_paths = {e['path'] for e in bak.get('entries', [])}
   new_paths = {e['path'] for e in new.get('entries', [])}
   print(f'原有 {len(bak_paths)} 条, 新 {len(new_paths)} 条')
   print(f'丢失 {len(bak_paths) - len(new_paths)} 条')
   print(f'新增 {len(new_paths) - len(bak_paths)} 条')
   "
   ```
   - 原有条目**一条不丢** → OK
   - 有丢失 → **立即回滚**：`cp <最新 bak> finance_compiled_manifest.json`，报告主公

5. **死索引核验**（用脚本内 `FINANCE_DIR` 解析后验证，不用裸拼绝对路径）：
   ```python
   python3 -c "
   import json, os
   import sys
   sys.path.insert(0, 'scripts/rainevo_reading')
   from finance_manifest import FINANCE_DIR
   d = json.load(open('state/rainevo_reading/finance_compiled_manifest.json'))
   entries = d.get('entries', [])
   dead = []
   for e in entries:
       p = e.get('path', '')
       full = os.path.join(str(FINANCE_DIR), p) if not p.startswith('/') else p
       if not os.path.exists(full):
           dead.append(p)
   print(f'总计 {len(entries)} 条, 死索引 {len(dead)} 条')
   if dead:
       for p in dead[:5]: print(f'  DEAD: {p}')
   "
   ```

### commit 阻塞预案（macwiki 现状）

- `state/rainevo_reading/finance_compiled_manifest.json` → 根 `.gitignore:69 /state/` 拦截
- `macwiki/finance/index.md` → `skills/rainevo/.gitignore → memory/macwiki/**` 拦截
- 默认**改完不入 git**；如需入库由主公决定：
  - 加白名单例外（`.gitignore` 加 `!/state/rainevo_reading/finance_compiled_manifest.json`）
  - 或 `git add -f` 强制

## 派工边界偏好（2026-06-24 主公纠正）

- **主公口头解释清楚的事不要重复查**：主公说"昨天 wiki 被误删"、"X 是因为 Y 已知" → **不**派工去查证 cron 历史或补跑过去窗口
- **"派青龙修 X 即可" 的 "即可" = 主公明确划定范围**：相关 follow-up 全部 close，派工 Brief 不应带"顺手查 X"、"补跑 Y"等扩展项（除非主公明示）
- **预算/数量差异容忍**：1% 以内属正常范围（实时价刷新时点不同/小计舍入/费率近似），无需进一步核对或质问
- **执行角色汇报时 X 必须 = 实际执行角色**：白虎执行时不写"朱雀建议"；青龙执行时不写"朱雀建议"；朱雀仅 L4（特难研究/根因/技术取舍/跨模块方案）或主公明示才派

## 增量 vs 全量重生成决策（sync 必问主公）

执行角色 sync 跑前必问主公决策（**不**由执行角色自动定）：

- **A. 接受现状**：manifest 保留旧版（含死索引），sync 成功盘上生效就够；备份留 .bak 供查阅
- **B. 全量重生成**：manifest 反映盘面真实状态，已删文件索引**永久丢失**（即使后续从 git 恢复 .md，索引也找不回来）
- **C. 先从 git 恢复 .md，再跑 sync 还原**：完全闭环，但需要先确认 git 历史里有没有

**派工 Brief 必须显式列出 3 个选项让主公选**，不能默认走 B（"反正盘上是这样"会破坏历史可恢复性）。

## 2026-06-24 实战复盘（端到端时间线）

| 时刻 | 事件 | 派工 |
|---|---|---|
| 09:00 主公 | "每日信息汇总的任务跑了吗？" | 大象直查 cron jobs.json |
| 09:01 大象 | 08:45 早间档 ok，12:25/20:30 未到点；晚间档昨晚 error | — |
| 09:02 主公 | "我在每日信息汇总怎么没看到6-24的wiki？" | — |
| 09:03 大象 | 早间档 deliver=local，12:25/20:30 才是 feishu；今天飞书没收到正常 | — |
| 09:03 主公 | "不是发到飞书。是我在macwiki没看到，你编译到哪去了？" | — |
| 09:05 大象 | 派 leaf subagent 诊断（cron + macwiki 入口） | leaf (terminal, file) |
| 09:09 subagent | 找到 6-24.md 已在 `macwiki/finance/每日信息汇总/`；index.md wikilink 写死 `compiled/`；manifest 6 天没刷 | — |
| 09:10 主公 | "立刻查一下，每日简报的wiki也没看到。看是否编译路径没有更新" | leaf 升级 Brief（双查） |
| 09:14 subagent | 每日简报 6-23.md 在（设计就是"昨天"）；index.md 两处 compiled/ 都坏 | — |
| 09:15 主公 | "选C（修 index + 补 manifest）" | 大象派 leaf 修 |
| 09:21 leaf | 修好 index.md；发现 finance_manifest.py 硬编码 bug；commit 阻塞（gitignore） | — |
| 09:22 主公 | "派青龙修 finance_manifest.py bug 即可，之前几天没产出是因为昨天wiki被误删了" | 大象派 leaf 修脚本（不要查 6-19~6-22 历史） |
| 09:31 leaf | 修好脚本，三层 fallback，过 review_gate，commit `696f2a0b`；但 sync 试运行发现盘上 1378 个文件已删（不只是 4 天 daily） | — |
| 09:32 主公 | "选B（全量重生成）" | 大象派 leaf 跑 sync |
| 09:34 leaf | manifest 3824 → 2921，死索引 0；commit 失败（.gitignore）；新发现 6-23-冲突-洛雨_Win11.md 疑似消失 | — |
| 09:35 大象 | 报告主公"sync 成功 + commit 失败 + 文件疑似消失"，主公自查 | — |

**关键学习**：
1. 入口层断链 3 道门都要查，不要默认"产物在就行"
2. 修入口 → 修脚本 → 跑 sync 三步走，每步单独派工让主公确认范围
3. 主公口头解释（"昨天 wiki 误删"）= 不要重复查证，close follow-up
4. 全量重生成 manifest 是**不可逆**操作（已删文件索引永久丢），必须主公决策

## 验证清单（修复后必跑）

- [ ] `cat macwiki/<category>/index.md` → wikilink 路径全部指向**真实存在**的子目录
- [ ] `ls -la state/rainevo_reading/<category>_compiled_manifest.json` → mtime 在最近一次 sync 之后
- [ ] 死索引数 = 0（用脚本内 `FINANCE_DIR` 解析后验证）
- [ ] 主公在 Obsidian 端能看到新产物（端到端验证）
- [ ] 备份 .bak 文件保留供查阅
- [ ] commit 路径决策完成（白名单 / force-add / 不入库）
