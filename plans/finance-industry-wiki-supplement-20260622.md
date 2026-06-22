# Finance 行业 Wiki 补充方案

> 作者：朱雀（zhuque，L4 方案角色） | 日期：2026-06-22（v1 提案）→ 2026-06-22（**v2 主公裁决**）
> 状态：**✅ 主公已裁决 Q1-Q6，进入青龙执行闭环** | 落地角色：青龙（执行）/ 玄武（编译）/ 大象（派工）
> SOUL 边界：本方案仅出设计，**不执行任何脚本/cron/抓取/入库/commit**（青龙执行阶段遵守）。

---

## 主公裁决（2026-06-22，大象转发）

> **v2 主公裁决**：方案进入落地，裁决表如下。任何冲突/歧义先停下报大象。

| 编号 | 议题 | 裁决 | 红线级别 |
|---|---|---|---|
| **Q1** | 行业 wiki 维度定义（7 维度 vs 更细子赛道） | ✅ **双层结构**（7 维度 + 子赛道），TOPIC_MAP 双层 | 软 |
| **Q2** ⭐ | **候补 wiki 目录位置**（隔离区 vs 直接入正式库） | ✅ **直接归入 `compiled/<industry>/` 子目录**（去掉 `state/rainevo_reading/candidates/` 隔离区） | 🔴 **硬红线** |
| **Q3** | 优先级（最薄弱维度 vs 持仓关注） | ✅ **并行 sweep，7 维度一次性跑**；`--industries` 可指定 | 软 |
| **Q4** | 机构白名单（默认 11 家头部 vs 全部） | ✅ **fxbaogao 机构白名单默认开启 + `--allow-all-orgs` 可关**；白名单外标 🟡 | 软 |
| **Q5** | finance_topic_report.py TOPIC_MAP 是否扩展 | ✅ **不扩展**，保持现有 5 个 topic 不动 | 软 |
| **Q6** | 月度增量 cron 时机 | ✅ **周日 22:00**（不与 brief 抢 token） | 软 |

### Q2 红线说明（必读）

**原方案 v1**：`compiled/行业wiki候补/<industry>/<industry>__<keyword>__<reportId>__<date>.md`（隔离区） + `state/rainevo_reading/candidates/` 双层隔离。

**主公裁决 v2**：去掉所有隔离区。**候补 wiki 直接分类归入 `~/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/<industry>/` 现有 7 大维度子目录**，其中 `<industry>` ∈ {`AI算力`, `周期行业`, `新能源`, `消费医药`, `行业基本面研究`, `金融地产`, `高端制造`}。

**严格遵守**：
- ❌ 不新增 MacClaw 顶层目录（保持 `ai/finance/reading/note/` 4 目录冻结）
- ❌ 不在 `state/rainevo_reading/candidates/` 隔离区暂存
- ❌ 不在 `compiled/行业wiki候补/` 隔离区暂存
- ✅ 候补 wiki 直接落到 `compiled/<industry>/` 对应子目录，文件名 `<industry>__<keyword>__<reportId>__<date>.md`
- ✅ **"只 append 不覆盖"保护**：即使文件名完全相同也不覆盖；MD5 去重防止重复入库
- ✅ 无人工 gate 兜底（v2 取消）：白名单默认开启做软筛选；白名单外标 🟡

---

## 0. 一句话结论

**基于 fxbaogao `paragraph summary`（主公已决策 paragraph > PDF 全文，2026-06-22）为 7 个行业 wiki 维度（AI算力 / 周期行业 / 新能源 / 消费医药 / 行业基本面研究 / 金融地产 / 高端制造）补强信息密度**；新增一次性 `finance_industry_sweep.py` + `industry_keyword_matrix.yaml` 关键词矩阵，候补 wiki **直接入 `compiled/<industry>/`**（v2 裁决，无隔离区），月度增量挂周 cron 飞书推送；不改现有 4 个 reading 模块、不破坏 brief/push 通道。

---

## 0. 一句话结论

**基于 fxbaogao `paragraph summary`（主公已决策 paragraph > PDF 全文，2026-06-22）为 7 个行业 wiki 维度（AI算力 / 周期行业 / 新能源 / 消费医药 / 行业基本面研究 / 金融地产 / 高端制造）补强信息密度**；新增一次性 `finance_industry_sweep.py` + `industry_keyword_matrix.yaml` 关键词矩阵，候补 wiki 写入隔离区待人工 gate，月度增量挂周 cron 飞书推送；不改现有 4 个 reading 模块、不破坏 brief/push 通道。

---

## 1. 现状

### 1.1 行业 wiki 清单 + 状态表

`~/.hermes/skills/rainevo/memory/MacClaw/finance/index.md` 列了 7 个行业 wiki 维度（含个股分析 3484 篇是公司 wiki，不算"行业"）。下表剔除 `.manifest.json` 隐藏文件与 `compiled/个股分析/` 下混入的"个股伪装"文件：

| 维度 | 实质 wiki 数 | 子赛道（手挑） | 字数估计 | 最近更新 | 状态 | 主要问题 |
|---|---|---|---|---|---|---|
| `AI算力/` | ~20（其余 ~90 是 manifest 占位） | AI产业 / AI芯片 / PCB / Data-Center / 光模块 | 高 | 2026-06-17~22 | 子赛道结构清晰 | manifest 占位过多；缺 Agent / 具身智能 / 模型 等子领域 |
| `周期行业/` | 24 | 化工 / 有色 / 钢铁 / 船舶 / PCB / PTFE / 锂电 | 中 | 2026-06-20~21 | 实质性内容为主 | **BK0512 化工原料页"素材不足"**，审计 note 标含过期敏感词 |
| `新能源/` | 21 | 光伏 / 储能 / 锂电 / 钙钛矿 / 钠电池 / 复合集流体 | 中 | 2026-06-12~21 | 子赛道最完整 | **缺 风电 / 氢能 / 核聚变** |
| `消费医药/` | 19 | biotech / 创新药 / 医药 / 白酒 / 零售 / 消费电子 | 中-低 | 2026-06-08~21 | 子赛道名混杂 | 白酒 28 行 / 创新药 81 行偏薄；缺 中医 / 医美 / 宠物 |
| `行业基本面研究/` | **6** | AI产业 / 储能 / 光伏 / 半导体 / 消费 | **低** | 2026-06-15~22 | **最薄弱** | 6 篇 + 平均 60-115 行/篇；与 AI算力/AI产业.md 疑似重复 |
| `金融地产/` | 23 | 券商 / 银行 / 保险 / 信托 / 债券 / 基金 / 地产 / 北交所 | 中 | 2026-06-08~21 | 子赛道最齐 | 信托 78 行 / 基金 110 行 / 北交所 89 行偏薄；混了一本《金融市场技术分析》书摘 |
| `高端制造/` | 39 | 机器人 / 商业航天 / 船舶 / 汽车 / 芯片 / 航空航天 | 中-高 | 2026-06-08~22 | 数量最多 | **混入个股 wiki（300024.SZ-机器人.md 应属个股分析）** |

**关键观察**：
- **行业基本面研究/** 6 篇是**最薄弱**维度，每篇平均 60-115 行（远低于其他维度均值 200+）
- **AI算力/** 113 个文件里 ~85% 是 `.manifest.json` 隐藏占位（爬虫产物，未实质编译）
- 命名风格混杂：板块代码式（`BK0512.md`）/ 子赛道式（`光伏.md`）/ 通用名（`AI产业.md`）
- 至少 1 处重复：`行业基本面研究/AI产业.md` 与 `AI算力/AI产业.md` 标题相同但 raw 来源不同
- 高端制造混入个股：category=高端制造 但文件名是股票代码（应归 `个股分析/`）

### 1.2 现有 reading 模块覆盖度

`scripts/rainevo_reading/` 现有 5 个文件，4 个独立模块：

| 模块 | 功能 | 输入 | 输出 | 行业 wiki 覆盖 |
|---|---|---|---|---|
| `finance_manifest.py` | Phase 0 扫描 compiled/ → JSON manifest | compiled/**/*.md | `state/rainevo_reading/finance_compiled_manifest.json` | **元模块** — 所有其他模块都依赖它 |
| `finance_daily_brief.sh` / `finance_today_brief.sh` | Phase 1a 每日简报 | 每日信息汇总 + manifest | markdown → stdout + Feishu（cron 08:00 M-F） | **不直接补行业 wiki** — 只读每日汇总页 |
| `finance_topic_report.py` | Phase 4 专题报告 | manifest | markdown 报告（按 topic 过滤） | **TOPIC_MAP 只 5 个**：AI算力 / 稀土 / 持仓 / 政策 / QMT |
| `finance_change_push.py` | Phase 2 变更推送（2h 一次） | manifest + watchlist.yaml | markdown → stdout + Feishu | **不补** — 只识别变更，不生产内容 |

**未覆盖能力**：
- 没有任何模块从外部数据源（fxbaogao）**主动采集**并**入库**到 `compiled/<industry>/`
- topic_report 仅有 5 个内置 topic，与 7 维度行业 wiki 不对应
- 行业 wiki 补强目前**完全靠人工** + 玄武编译流水线 `wiki-route-parallel-finance-raw-20260622-1720`（依赖 raw 已有素材）

**已有 fxbaogao 爬虫**（不在 reading 模块下，但相关）：
- `~/.hermes/skills/SupremeFormless/data/crawlers/fxbaogao_crawler.py`（418 行）
- 10 个固定关键词（AI/半导体/新能源/消费/医药/金融/周期/军工/机器人/每日精选）
- 仅 crawl-02-morning（08:00）跑一次，**结果入 news_data 表**，**不入 wiki**
- 朱雀 2026-06-22 优化方案待落地：关键词 10→34、limit 30→50、24h pubTime 过滤

---

## 2. 缺口诊断

### 2.1 缺失/薄弱行业（按严重度排序）

**Tier 1 — 最严重**：
- `行业基本面研究/` — 仅 6 页 + 平均 60-115 行/页，**事实标准未达**（其他维度均值 200+）
- `AI算力/` — 名义 113 篇，实质 ~20 篇；manifest 占位过多 → 检索命中率虚高

**Tier 2 — 中等**：
- `周期行业/BK0512.md`（化工原料）— "素材不足"审计告警
- `消费医药/白酒.md`（28 行）/ `创新药.md`（81 行）— 子赛道内容稀薄
- `金融地产/信托.md`（78 行）/ `基金.md`（110 行）/ `北交所.md`（89 行）— 子赛道内容稀薄
- `高端制造/` 混入个股 wiki（300024-机器人.md 等至少 1 个）— **分类错误**

**Tier 3 — 子领域缺位**：
- AI：Agent / 具身智能 / 大模型 / 国产算力
- 新能源：风电 / 氢能 / 核聚变 / 固态电池
- 消费医药：中医 / 医美 / 宠物 / 银发经济
- 金融：金融科技 / 跨境支付 / REITs
- 高端制造：低空经济 / 卫星互联网 / 量子计算

### 2.2 缺口类型

| 类型 | 案例 | 处理路径 |
|---|---|---|
| a) 完全没行业页 | 几乎不存在（7 维度都已建） | — |
| b) 有但薄弱 | 行业基本面研究/6 页；BK0512 化工原料"素材不足" | fxbaogao paragraph 批量补强 |
| c) 有但子领域缺 | AI/具身智能；新能源/风电；消费/中医 | 新建子赛道 wiki 页面 |
| d) 分类错误 | 高端制造/300024.SZ-机器人.md | 玄武迁移到 `个股分析/` |
| e) 重复 | 行业基本面研究/AI产业.md vs AI算力/AI产业.md | 玄武合并去重 |

### 2.3 优先级排序（投入产出比）

| 优先级 | 目标 | 投入 | 产出 | 备注 |
|---|---|---|---|---|
| P0 | 补强 `行业基本面研究/` 6 页 | 中（~300 paragraph 调用） | 高（补齐最薄弱维度） | 一次性收益 |
| P0 | 补强 `AI算力/` 子赛道（光模块/液冷/PCB/国产算力） | 中（持仓关注） | 高（影响 watchlist 主题） | 关注主公持仓主题 |
| P1 | 补强 `周期行业/BK0512` 等"素材不足"页 | 低 | 中 | 修复审计告警 |
| P1 | 新建 AI/新能源/消费 等缺位子赛道 | 中 | 中（覆盖率↑） | 长期 |
| P2 | 玄武迁移"个股伪装成行业 wiki" | 低 | 低（清理） | 玄武编译流水线接管 |
| P2 | 玄武合并重复页 | 低 | 低 | 玄武编译流水线接管 |

---

## 3. fxbaogao 数据源映射

### 3.1 各行业关键词策略

**主关键词矩阵**（写入 `state/rainevo_reading/industry_keyword_matrix.yaml`）：

| 行业 wiki | 主关键词 | 补充关键词 | 备用（子赛道） | 时间窗（补强）| 时间窗（增量）|
|---|---|---|---|---|---|
| `AI算力/` | AI算力, 半导体, 光模块, 液冷, PCB, 国产算力 | GPU, ASIC, HBM, 服务器, 数据中心 | Agent, 具身智能, 大模型 | last6mon | last7day |
| `周期行业/` | 化工, 有色, 钢铁, 船舶, 稀土, 锂 | 氟化工, 煤化工, 黄金, 锂矿 | 涤纶, PTA, 纯碱 | last6mon | last7day |
| `新能源/` | 新能源, 光伏, 储能, 锂电, 钙钛矿, 钠电池 | 风电, 氢能, 固态电池, 复合集流体 | 核聚变, 太空光伏 | last6mon | last7day |
| `消费医药/` | 医药, 消费, 创新药, 白酒, 零售 | 医美, 中药, 宠物, 银发经济 | 化妆品, 餐饮, 出海消费 | last6mon | last7day |
| `行业基本面研究/` | 同 AI算力+新能源+半导体+消费（跨组） | — | — | last1year | last7day |
| `金融地产/` | 券商, 银行, 保险, 地产 | 信托, 基金, 金融科技, REITs | 跨境支付, 期货, 城商行 | last6mon | last7day |
| `高端制造/` | 机器人, 商业航天, 船舶, 汽车, 军工 | 半导体设备, 低空经济, 卫星互联网 | 量子计算, 核电, 农机 | last6mon | last7day |

**机构白名单**（默认 11 家头部券商，可配置）：
中信证券 / 华泰证券 / 招商证券 / 天风证券 / 中金公司 / 海通证券 / 国信证券 / 中泰证券 / 长江证券 / 东吴证券 / 国泰君安

### 3.2 研报覆盖度预估

| 维度 | fxbaogao 覆盖度 | 头部券商密度 | 子赛道覆盖 | 备注 |
|---|---|---|---|---|
| AI算力 | **极高** | 10+ | 光模块/液冷/PCB 最丰富 | 主公持仓关注，**最高 ROI** |
| 新能源 | **极高** | 10+ | 光伏/储能/锂电 全覆盖 | 行业基本面研究/已建子页 |
| 周期行业 | 中-高 | 8+ | 化工/有色/钢铁 覆盖好 | 缺 氟化工/煤化工 等细分 |
| 消费医药 | 中-高 | 10+ | 创新药/白酒 极丰富 | 缺 中医/医美 |
| 金融地产 | 中 | 8+ | 券商/银行 强，信托/基金 弱 | 子赛道不均 |
| 高端制造 | 高 | 10+ | 机器人/航天 全覆盖 | 缺 低空经济 |
| 行业基本面研究 | （复用其他维度关键词） | — | — | 维度级而非赛道级 |

**说明**：
- fxbaogao search 默认按时间倒序，无热门排序（SKILL.md 确认）
- 覆盖度取决于关键词数量而非 limit（已实测，~70% 重复率）
- 头部券商白名单**默认开启**，可被 `--allow-all-orgs` 关闭（白名单外标 🟡）

---

## 4. 采集-入库流程

### 4.1 流程图（文字）

```
[输入] industry_keyword_matrix.yaml
   ↓
加载 manifest.json → 已有 reportId 集合（去重）
   ↓
对每个 (industry, keyword) 对：
   fxbaogao search <keyword> --time <last6mon|last7day> --json
   ↓ JSON: data[] 包含 industryName / orgName / paragraphs[] / reportId
   ↓
筛选层：
   ① 关键词命中段落数 ≥ 2（去单段广告报告）
   ② orgName ∈ 机构白名单（默认 11 家头部，可放宽）
   ③ reportId ∉ 已有 manifest（去重）
   ④ 时间窗内（已用 --time 过滤；二次校验 pubTime 字段）
   ↓
对每个候选 reportId：
   fxbaogao paragraph <reportId> --keyword <keyword> --json
   ↓ JSON: summary 字段（~800-1000 字结构化 markdown，含 <em></em>）
   ↓
清洗层：
   - strip <em></em> HTML 标签
   - 删除"请仔细阅读本报告末页声明"等尾部
   - 提取 摘要/核心观点/行业背景/财务要点/风险 5 段
   - MD5(summary text) 入去重集合
   ↓
生成候补 wiki entry：
   yaml frontmatter (category / subcategory / industry / sources / confidence / updated)
   + body (summary 清洗后 + 元信息)
   ↓
写入隔离区（v2 裁决：直接入正式库，**无隔离区**）：
   compiled/<industry>/<industry>__<keyword>__<reportId>__<date>.md
   ↓
生成候补清单报告 → state/rainevo_reading/industry_sweep_candidates.json
   ↓
【v2 无人工 gate】白名单默认开启 + MD5 去重兜底
   ↓
【v2 append 模式】 finance_industry_sweep.py --mode apply
   - 新行业 → 新建 compiled/<industry>/<sub>.md（frontmatter status=seed）
   - 既有 → append 到对应 wiki，标记 <!-- appended at YYYY-MM-DD from <reportId> -->
   - 绝不覆盖现有正文（即使 path 完全相同也只 append new entries）
   ↓
【重建索引】 finance_manifest.py 重建 manifest.json
【玄武接管】玄武编译流水线（xuanwu_finality_recompile）可选二次精炼
```

### 4.2 脚本改造点（具体到文件/函数）

#### 4.2.1 新增文件

| 文件 | 行数估计 | 职责 |
|---|---|---|
| `scripts/rainevo_reading/finance_industry_sweep.py` | ~280 | 主入口：search → 去重 → paragraph → 清洗 → 写入候补；提供 `--mode once/apply/dry-run` |
| `industry_keyword_matrix.yaml` | ~80 | 关键词矩阵 + 机构白名单 + 时间窗配置 |
| `industry_sweep_candidates.json` | 自动生成 | 候补清单（每次 sweep 输出） |
| `compiled/<industry>/<industry>__<keyword>__<reportId>__<date>.md` | 自动生成 | **候补 wiki 直接入正式库（v2 裁决，无隔离区）** |

#### 4.2.2 `finance_industry_sweep.py` 函数级设计

```python
# 主要函数（伪代码）

def load_keyword_matrix() -> dict:
    """读 industry_keyword_matrix.yaml，返回 industry → {keywords, time_window}"""

def load_existing_report_ids(manifest_path) -> set:
    """从 manifest.json 提取所有 .md 文件路径 hash 作为已入库集（粗粒度去重）"""

def search_reports(keyword, time_window, org_whitelist) -> list[dict]:
    """子进程调 fxbaogao search --json，返回 [{reportId, orgName, paragraphs, ...}]"""

def filter_candidates(reports, keyword, org_whitelist, existing_ids) -> list[dict]:
    """筛选：段落命中≥2 + 机构白名单 + 未入库 + 时间窗"""

def fetch_paragraphs(report_ids, keyword) -> dict[reportId, summary]:
    """批量子进程 fxbaogao paragraph --json（串行，避免 rate limit）"""

def clean_summary(raw_summary) -> str:
    """strip <em> + 去尾部免责声明 + 提取 5 段结构"""

def dedupe_by_md5(summaries) -> dict[reportId, summary]:
    """按 MD5(summary text) 去重"""

def build_wiki_entry(industry, subcategory, keyword, report_meta, summary) -> str:
    """生成 yaml frontmatter + body 的 markdown"""

def write_candidate(industry, entry_text) -> Path:
    """直接写到 compiled/<industry>/（v2 裁决，无隔离区）"""

def main():
    # argparse: --mode {once|apply|dry-run} --industries AI算力,新能源 ...
    # 一次模式：只生成候补，不动正式 wiki
    # apply 模式：人工确认后合并
```

#### 4.2.3 **不改**的文件（确保不破坏现有 cron）

| 文件 | 不改原因 |
|---|---|
| `finance_manifest.py` | 现有 cron 依赖，扫描范围 `rglob("*.md")` 自动包含候补目录 |
| `finance_daily_brief.sh` / `finance_today_brief.sh` | 08:00 Feishu 简报独立通道 |
| `finance_change_push.py` | 2h 推送，**不挂 sweep 触发**，避免污染 |
| `finance_topic_report.py` | TOPIC_MAP 是常量，**不动**（可选扩展放 Phase 4） |
| `index.md` / `log.md` / `hot.md.tmp` | 主公"目录冻结"红线 |

---

## 5. 调度方案

### 5.1 调度频率矩阵

| 模式 | 频率 | 触发器 | 输出 | cron 名（建议） |
|---|---|---|---|---|
| 一次性补强 | 手动 | 主公/朱雀批准后青龙执行 | `compiled/行业wiki候补/` + 飞书通知 | （非 cron，一次性） |
| 月度增量 | 每周一次 | 周日 22:00 | 候补清单 + 飞书推送 | `rainevo-finance-industry-sweep-weekly` |
| 变更触发 | 事件驱动（**不挂**） | — | — | **禁用** — 不污染 2h push 通道 |

### 5.2 新 cron 设计（待 Phase 4 启用）

```bash
# ~/.hermes/profiles/default/cron/rainevo-finance-industry-sweep-weekly.yaml
# （待主公批准后由青龙创建，本方案不实际创建）

name: rainevo-finance-industry-sweep-weekly
schedule: "0 22 * * 0"   # 周日 22:00
command: |
  cd ~/.hermes
  source ~/.hermes/.env
  python3 scripts/rainevo_reading/finance_industry_sweep.py \
    --mode once \
    --time-window last7day \
    --feishu-notify
notes: |
  周扫一次；不触发 finance_change_push；
  候补 wiki 写入隔离区，由朱雀/主公人工 gate；
  不直接合并到正式 wiki。
```

### 5.3 关键边界

- **不挂** 2h 频率（避免污染 push 通道）
- **不挂** 工作日 08:00（避免与 daily_brief 抢 token）
- **不挂** 实时触发（避免 fxbaogao API 限流）
- **候补目录** v2 裁决：**直接归入 `compiled/<industry>/`**（无隔离区；文件名 `<industry>__<keyword>__<reportId>__<date>.md`）
- **不与正式 wiki 混**：每个候补独立文件，靠 filename + frontmatter 区分（不是混在现有 .md 内）

---

## 6. 质量门与回滚

### 6.1 质量门（Quality Gates）

> **🔴 v2 强调：无人工 gate 兜底 → 6 重质量门必须严格执行。**

| 门 | 阈值 | 拒绝原因 |
|---|---|---|
| 关键词命中段数 | ≥ 2 段 | 单段广告 / 摘要报告 |
| 机构白名单 | 默认 11 家头部（Q4 裁决） | 小券商软文 |
| paragraph summary 字数 | ≥ 600 字 | 信噪比过低 |
| summary MD5 去重 | 全文 MD5 不与已有重复 | 防重复入库 |
| 时间窗 | last6mon（补强） / last7day（增量） | 防过期信息 |
| yaml frontmatter 完整度 | category / subcategory / industry / sources / confidence / updated 必填 | 玄武编译流水线依赖 |

### 6.1.1 **只 append 不覆盖** 保护（v2 关键保护）

> 无人工 gate 兜底 → 必须有硬保护防止覆盖现有 wiki。

**保护规则**（强制执行，违反即报错）：

1. **文件存在检测**：写入前 `Path.exists()` 检查，若已存在 → 跳过 + log warn，**绝不覆盖**
2. **MD5 历史去重**：`sweep_md5_history.json` 持久化所有已入库 summary 的 MD5；写入前查重，命中 → 跳过
3. **frontmatter 必填字段缺失检查**：写入前校验 category/subcategory/industry/sources/confidence/updated 完整，缺失 → 拒绝写入
4. **summary 长度 ≥ 600 字**：过短 → 拒绝写入（视为信噪比过低）
5. **新条目独立文件**：候补 wiki 写入独立 `.md` 文件（不是 append 到现有文件），靠 filename + frontmatter `industry` 字段区分
6. **白名单外标 🟡**：白名单外机构报告仍写入但 frontmatter 加 `confidence: low` + status: `seed-pending`，**不阻塞入库**（仅供后续 review）

**回滚**（v2 简化）：
- 删除 `compiled/<industry>/<industry>__<keyword>__<reportId>__<date>.md` 即可，无副作用
- git revert 一次 commit 即可（玄武编译流水线走 git）

### 6.2 回滚方案

| 阶段 | 回滚方法 |
|---|---|
| 候补已入库但发现质量问题 | 直接 `rm compiled/<industry>/<industry>__<keyword>__<reportId>__<date>.md`（无副作用） |
| 批量回滚 | `git revert <commit-sha>` 即可 |
| manifest 重建出错 | `cp state/rainevo_reading/finance_compiled_manifest.json.bak finance_compiled_manifest.json` |
| cron 误触发 | `hermes cron disable rainevo-finance-industry-sweep-weekly` |

**关键原则**（v2）：
- 候补 wiki **直接入正式库**（v2 取消隔离区）；白名单默认开启 + MD5 去重兜底
- apply 模式只 append（独立文件），**绝不覆盖**现有正文
- 不动 `index.md`（除非新增行业目录，需主公单独批准）
- 不动 `hot.md.tmp` / `log.md`（自动追加 log，由现有机制处理）

---

## 7. 成本与边界

### 7.1 API 调用次数预估

| 阶段 | search 调用 | paragraph 调用 | 单次耗时 | 总耗时 |
|---|---|---|---|---|
| **一次性补强**（7 维度 × ~6 关键词 × 1 time_window） | ~42 次 | ~1500 次（去重后 ~500） | 1.5s/paragraph | ~12 min |
| **周增量**（last7day × 7 维度 × 1 主关键词） | ~7 次 | ~140 次（去重后 ~50） | 1.5s/paragraph | ~2 min |
| **月总**（4 次/周） | — | ~200 次/月 | — | ~8 min/月 |

**成本**：主公已配置 `FXBAOGAO_API_KEY`（35 字符 sk- 开头），**不额外付费**。fxbaogao paragraph 单次 ~1.5s（已实测秒级返回）。

### 7.2 边界（务必遵守）

✅ **可做**：
- 新增 `compiled/行业wiki候补/` 子目录
- 新增 `state/rainevo_reading/industry_keyword_matrix.yaml`
- 新增 `state/rainevo_reading/industry_sweep_candidates.json`
- 新增 `scripts/rainevo_reading/finance_industry_sweep.py`
- 新增 cron `rainevo-finance-industry-sweep-weekly`（Phase 4 启用）

❌ **不做**：
- 改 `finance_manifest.py` / `finance_daily_brief.sh` / `finance_change_push.py` / `finance_topic_report.py`
- 动 `index.md` / `log.md` / `hot.md.tmp`（除非主公单独批准新增行业目录）
- 覆盖现有 wiki 正文
- 用 fxbaogao **download/pdf-url**（仅 paragraph summary，主公已决策）
- 不抓 PDF 全文（主公偏好 paragraph > PDF 全文）
- 不动 raw/ 任何文件（玄武编译流水线负责）

### 7.3 边界冲突点（待主公裁决）

> **"目录冻结"vs 候补目录**：
> - `index.md` 红线："以下 raw/compiled 目录为权威基准，未经主公授权不得新增/删除/改名"
> - 本方案需要 `compiled/行业wiki候补/` 作为隔离区
> - **冲突**：直接放在 compiled/ 下违反"目录冻结"
> - **替代 A**：候补放 `state/rainevo_reading/candidates/<industry>/`（不入 wiki 库，由 apply 模式手动 copy 进 compiled/）
> - **替代 B**：主公授权后允许 `compiled/行业wiki候补/`（写一次 index.md 标注）

---

## 8. 实施步骤（分阶段）

### Phase 1 — 朱雀方案交付（**当前阶段**）

- ✅ 本方案文档已写到 `~/.hermes/plans/finance-industry-wiki-supplement-20260622.md`
- ✅ 不动代码、不抓数据、不写 wiki、不 commit
- ✅ 等主公批准

### Phase 2 — 青龙执行（主公 gate 后）

1. 创建 `state/rainevo_reading/industry_keyword_matrix.yaml`（7 维度关键词 + 11 头部券商白名单）
2. 创建候补目录（**先按 7.3 替代 A 还是 B 等主公裁决**）
3. 实现 `scripts/rainevo_reading/finance_industry_sweep.py --mode once --dry-run`
4. 跑一次 dry-run（不写候选文件），输出调用统计 + 候选数量预估
5. 跑一次真实 sweep（写候选文件），生成 `state/rainevo_reading/industry_sweep_candidates.json`
6. 飞书推送候选清单给主公 review

### Phase 3 — 玄武接管（编译流水线）

1. 朱雀 or 主公 review 候补 wiki
2. `finance_industry_sweep.py --mode apply --industries <主公选定>` 合并到正式 wiki
3. 玄武 `xuanwu_finality_recompile` 二次精炼
4. 更新 `state/rainevo_reading/finance_compiled_manifest.json`（自动，apply 后）
5. 玄武合并"行业基本面研究/AI产业.md" vs "AI算力/AI产业.md" 重复页（可选）
6. 玄武迁移 "高端制造/300024.SZ-机器人.md" → `个股分析/`（清理）

### Phase 4 — 增量调度

1. 添加 cron `rainevo-finance-industry-sweep-weekly`（周日 22:00）
2. 飞书推送候补清单模板
3. 月度回顾：keyword matrix 演进（新行业 / 新子赛道 / 调整白名单）
4. 可选扩展 `finance_topic_report.py` TOPIC_MAP（加入 子赛道：光伏/储能/机器人/创新药/白酒）

---

## 9. 风险与未决问题

### 9.1 风险

| 风险 | 等级 | 缓解 |
|---|---|---|
| **R1** 重复内容：行业基本面研究/AI产业.md vs AI算力/AI产业.md 撞车 | 中 | Phase 3 玄武合并去重；前置 diff 校验 |
| **R2** 机构白名单偏见：限定头部券商漏掉细分赛道深度报告 | 中 | 默认白名单 + 可配置 `--allow-all-orgs` |
| **R3** paragraph 关键词必填：多主题报告摘要不全 | 低 | 关键词组覆盖（每个行业 4-6 关键词） |
| **R4** 候补目录归属：违反"目录冻结"红线 | 中 | 待主公裁决 7.3 替代 A/B |
| **R5** "素材不足"页（如 BK0512）直接 append 还是先 review | 中 | Phase 2 输出先 review，**默认只 append 到 OK 页** |
| **R6** fxbaogao rate limit：批量 paragraph 触发限流 | 低 | 已实测 ~1.5s/次，串行调用；加 `--rate-limit-ms` 参数 |
| **R7** 个股伪装成行业 wiki（300024-机器人.md）迁移后检索命中率突变 | 低 | 玄武迁移同步更新 manifest |
| **R8** 跨周重复入库：同一 paragraph 被 last7day 多次扫到 | 低 | MD5 去重集持久化 `state/rainevo_reading/sweep_md5_history.json` |

### 9.2 待主公裁决的开放问题

> **Q1 — 行业 wiki 维度定义**
> 是按 7 大维度（AI算力/周期行业/新能源/消费医药/行业基本面研究/金融地产/高端制造），还是按更细的子赛道（光伏/储能/白酒/创新药 等约 20-30 个）展开？
> **建议**：先用 7 维度 + 子赛道双层结构（TOPIC_MAP 双层），不破坏现有 5 个 topic。

> **Q2 — 候补目录位置**
> 放在 `compiled/行业wiki候补/`（违反"目录冻结"，但语义清晰），还是 `state/rainevo_reading/candidates/`（不入 wiki 库，apply 模式 copy 进去）？
> **建议**：替代 A（state 下），避免动 index.md。

> **Q3 — 优先级**
> 先补"行业基本面研究/"（最薄弱 6 页，ROI 最高）还是"AI算力子赛道"（持仓关注）？
> **建议**：并行；sweep 默认覆盖全部 7 维度，主公可用 `--industries` 参数指定。

> **Q4 — 机构白名单**
> 默认 11 家头部券商 OK？还是放宽到全部（仅按时间窗过滤）？
> **建议**：默认白名单开启；提供 `--allow-all-orgs` 关闭；候补文件标 `🟡` 标识白名单外报告。

> **Q5 — finance_topic_report.py 是否扩展 TOPIC_MAP**
> 默认扩展到子赛道级别（光伏/储能/机器人/创新药/白酒 等），还是保持 5 个不动？
> **建议**：保持不动；新增 `finance_industry_sweep.py` 是独立入口，避免污染现有 topic 报告。

> **Q6 — 月度增量 cron 时机**
> 周日 22:00 OK？还是周六/周五 / 21:00 / 23:00？
> **建议**：周日 22:00（不与 brief 抢 token，不影响主公周末阅读）。

---

## 附录 A：关键文件路径速查

```
~/.hermes/
├── skills/
│   ├── finance/fxbaogao-research/
│   │   ├── SKILL.md                                              # fxbaogao CLI 命令参考
│   │   └── references/crawler-infra-2026-06-22.md                # 爬虫基础设施演变
│   └── rainevo/memory/MacClaw/finance/
│       ├── index.md                                              # ⚠️ 目录冻结（主公红线）
│       ├── log.md
│       ├── hot.md.tmp
│       └── compiled/
│           ├── 行业基本面研究/        # ⭐ 最薄弱 6 页
│           ├── AI算力/                # 表面 113 / 实质 ~20
│           ├── 周期行业/              # 24 页
│           ├── 新能源/                # 21 页
│           ├── 消费医药/              # 19 页
│           ├── 金融地产/              # 23 页
│           └── 高端制造/              # 39 页（混入个股）
├── scripts/rainevo_reading/
│   ├── finance_manifest.py                                     # ⚠️ 不改
│   ├── finance_daily_brief.sh                                  # ⚠️ 不改
│   ├── finance_today_brief.sh                                  # ⚠️ 不改
│   ├── finance_change_push.py                                  # ⚠️ 不改
│   ├── finance_topic_report.py                                 # ⚠️ 不改（Q5 待裁）
│   └── finance_industry_sweep.py                               # 🆕 本方案新增
├── state/rainevo_reading/
│   ├── finance_compiled_manifest.json                          # 现有 manifest
│   ├── push_last_seen.json                                     # 现有 last_seen
│   ├── watchlist.yaml                                          # 现有 watchlist
│   ├── industry_keyword_matrix.yaml                            # 🆕 本方案新增
│   ├── industry_sweep_candidates.json                          # 🆕 候补清单（自动生成）
│   └── sweep_md5_history.json                                  # 🆕 去重历史
└── plans/
    └── finance-industry-wiki-supplement-20260622.md            # 📄 本方案文档
```

## 附录 B：参考引用

- 主公偏好 paragraph > PDF 全文（2026-06-22 决策，见 `fxbaogao-research/SKILL.md` 第 86-92 行）
- fxbaogao CLI 命令（`SKILL.md` 第 22-35 行）
- fxbaogao 爬虫基础设施（`crawler-infra-2026-06-22.md` 第 9-26 行）
- 朱雀 fxbaogao 优化方案 2026-06-22（`crawler-infra-2026-06-22.md` 第 18-25 行）
- 检索反射规则（`rules/retrieval-reflex-finance.md`）
- 行业 wiki 红线（`index.md` "目录冻结"声明）

---

> **朱雀交付语**：方案覆盖"调研 → 缺口 → 映射 → 流程 → 调度 → 质量 → 成本 → 阶段 → 风险"全链路，可执行、可验证、可回滚。等主公批准 Phase 2 启动；**本次不动任何代码/数据/wiki/cron**。
