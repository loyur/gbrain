# Plan: Heal Pitfall Recurrence Scanner

> 立项时间:2026-06-23
> 起因:auto-evolution Daily Flow 第 3 条已加「Prefer healing-loop recurrences」(commit `74205dff`),但当前是**人工判断**:朱雀/青龙读 references 文档判断哪些 pitfall 是高频复发类。本立项把它变成**自动化扫描工具**,输出近 N 天复发 ≥阈值 的 pitfall 类,作为 bugfix target 的优先候选。

## 目标

输出一个 CLI 工具,扫描 heal 经验库,按复发频率给 pitfall 类排序,产出 auto-evolution 可直接消费的 bugfix 候选列表。闭环:heal 环的经验库 → 复发频率量化 → evolution 环的 target 排序。

## 非目标(明确不做)

- 不做语义聚类/LLM 归类(易出错、非确定性、重)。第一版只用结构化信号。
- 不改 heal 环的写入格式(不强制 references 作者改写法)。
- 不自动派工(只产候选列表,target 选择仍由朱雀/人工拍板)。

## 输入信号(已核实格式 — 2026-06-23 实测修正)

⚠️ **设计修正**:初版假设"抓所有 `YYYY-MM-DD` 字符串"会导致严重虚高 —— 高频文件 `cron-job-script-field-leading-prefix-pitfall.md` 有 38 个日期字符串,但其中绝大多数是**噪声**(next_run_at 预测、last_error 时间戳引用、plan 文档路径名里的日期)。真实命中信号是**结构化标记**,必须精确匹配。

精确的命中载体(工具只抓这些):

| 载体 | 正则 | 语义 | 可信度 |
|---|---|---|---|
| markdown 标题 `### YYYY-MM-DD HH:MM 巡检` | `^###\s+\d{4}-\d{2}-\d{2}` | 一次巡检命中(主要格式) | 高 |
| 正文 `实战（YYYY-MM-DD` | `实战（\d{4}-\d{2}-\d{2}` | 一次实战记录 | 高 |
| 文件名 `*-YYYY-MM-DD.md` | 文件名尾部日期 | 文件级一次创建/命中 | 中 |

**复发有两个维度**(工具都要量化):
1. **文件内复发** — 单个 reference 文件里上述标记 ≥2 次(如 leading-prefix-pitfall 的多个 `### 2026-06-19 ... 巡检` 标题)。
2. **跨文件同类** — 同一根因散落在多个 reference + SKILL.md 段(如 SIGKILL/mem-pressure 出现在多个文件)。

**明确不抓**(噪声):内文里非标题/非实战标记的裸 `YYYY-MM-DD`(next_run_at 预测、last_error 引用、路径名日期)。


## 工具设计(第一版)

**语言**:Python 3(与 `scripts/hermes_cron_lookup.py`、`skills/rainevo/heal/cron_heal_watcher.py` 一致)。
**位置**:`scripts/heal_pitfall_recurrence_scan.py`(归 `scripts/` 源码树,可被 cron 和 auto-evolution 调用)。

### CLI 接口

```
python3 scripts/heal_pitfall_recurrence_scan.py [--days 7] [--min-hits 2] [--format json|md]
```

- `--days N`:时间窗口(默认 7 天,与 Daily Flow 第 3 条对齐)
- `--min-hits K`:最低命中次数阈值(默认 2,与「≥2 次」对齐)
- `--format`:json(机器消费)/ md(人读,朱雀 brief 友好)

### 输出 schema(md 示例)

```markdown
# Heal Pitfall Recurrence Report (2026-06-23, window=7d, min_hits=2)

| 排名 | pitfall 类 | 文件 | 近7天命中 | 最近命中 | 建议 |
|---|---|---|---|---|---|
| 1 | script 字段前缀错位 | cron-job-script-field-leading-prefix-pitfall.md | 4 | 2026-06-23 | 高优先:根因仍复发,修创建链路/plan模板 |
| 2 | SIGKILL mem-pressure | cron-sigkill-mem-pressure-fix-pattern.md | 3 | 2026-06-20 | 中:已移植模板,查是否还有未覆盖 job |
```

json schema 对齐 auto-evolution trace 风格,字段:`pitfall_class / source_files / hits_in_window / last_hit_date / recurrence_type(intra_file|cross_file) / suggested_action`。

### 判定逻辑(结构化,无 LLM)

1. **归类键 = 文件路径去扩展名**(第一版不做语义合并,避免误聚类。跨文件同类留作 v2)。
2. 扫描以下路径:
   - `skills/devops/hermes-cron-health-watcher/references/*.md`
   - `skills/devops/hermes-cron-health-watcher/SKILL.md`(正文段,非 references 索引段)
   - `skills/devops/hermes-cron-ops/references/*.md`
3. 提取日期(只抓高/中可信度结构化标记,见上方「输入信号」表):
   - markdown 标题行 `^###\s+(\d{4}-\d{2}-\d{2})` → 1 hit
   - 正文 `实战（(\d{4}-\d{2}-\d{2})` → 1 hit
   - 文件名尾部 `-(\d{4}-\d{2}-\d{2})\.md$` → 1 hit(去重:同一文件同一天不重复计)
   - **不抓**内文裸日期(噪声)
4. 过滤:`hits_in_window >= min_hits` 且 `last_hit_date >= today - days`
5. 排序:命中次数降序,并列时最近命中日期降序

### 已知局限(第一版接受,v2 再做)

- **语义合并缺失**:SIGKILL 坑在 `cron-sigkill-mem-pressure-fix-pattern.md` 和 `dispatcher-a1-sigkill-promotion-2026-06-18.md` 算两个不同类。v1 接受这个噪声(宁可漏合并也不要错合并导致朱雀误修)。
- **未命中文件 = 无 `实战（` 标记**:部分 reference 是纯模板无实战记录,自动跳过(正确行为)。

## 验证(工具自身)

```bash
# 1. 语法
python3 -m py_compile scripts/heal_pitfall_recurrence_scan.py
# 2. 空跑(window 极大,min_hits=1,应列出所有有日期标记的文件)
python3 scripts/heal_pitfall_recurrence_scan.py --days 9999 --min-hits 1 --format md
# 3. 真实窗口
python3 scripts/heal_pitfall_recurrence_scan.py --days 7 --min-hits 2
# 4. json 可解析
python3 scripts/heal_pitfall_recurrence_scan.py --format json | python3 -c "import json,sys; json.load(sys.stdin)"
```

期望:第 3 步应输出 `cron-job-script-field-leading-prefix-pitfall.md`(已知 38 个日期命中)排首位。

## 集成(工具就绪后)

auto-evolution Daily Flow 第 3 条「Prefer healing-loop recurrences」从人工读文档,改为:
```bash
python3 scripts/heal_pitfall_recurrence_scan.py --days 7 --min-hits 2 --format md
# 取排名前 1-2 的 pitfall 类作为当日 bugfix 候选
```
这是 SKILL.md 的二次小改(core_md),工具落地后单独 commit。

## 路径分类(按 auto-evolution 契约)

- `scripts/heal_pitfall_recurrence_scan.py` → `source`(走 review_gate + commit)
- 后续 SKILL.md 集成改动 → `core_md`(走 review_gate + commit)
- 工具产出的报告 → `runtime_artifact`(不 commit)

## 落地步骤

1. 写 `scripts/heal_pitfall_recurrence_scan.py`(纯解析,无外部依赖)
2. 跑验证 4 件套
3. 手动核对输出合理性(对照已知的 leading-prefix-pitfall 38 命中)
4. review_gate + commit(`feat(heal): pitfall recurrence scanner for auto-evolution target ranking`)
5. (可选,独立 commit)SKILL.md Daily Flow 集成调用命令

## 风险

- **低**:纯只读扫描工具,不改 heal 流程、不改 cron、不动 provider。最大风险是归类噪声,已在设计里用「宁可漏合并」缓解。
- **可逆**:工具是新增脚本,删掉即回退。
