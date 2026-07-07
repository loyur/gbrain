# macwiki 文件名命名规则 v3

> 生效日期: 2026-07-07
> 原则: 以中文为准，有意义、可读、统一。
> 通用规则（所有目录适用）: 禁止非法字符 `<>:"/\|?*`，禁止以 `.` 开头（隐藏文件），禁止空格（用 `-` 连接）。

---

## 一、finance 域

### AI算力/
  命名规则: 概念名称.md（中文概念名，简明扼要，最大长度 30 字符的英文/中文名）
  示例: `ChatGPT概念.md`, `机器人概念.md`, `脑机接口.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`（仅禁止非法字符 + 非隐藏文件）
  修正建议: 当前 142 个文件中 131 个（92%）已符合短中文概念名。11 个长文件（爬虫导入的 raw 日期前缀文件名）应保留不动——它们是历史遗留，wiki 编译阶段不应改名。**不改名策略**：此目录文件来自三处（概念卡片、爬虫日记、编译产物），爬虫产生的长名文件不可改名以避免破坏引用。
  建议理由: 概念题材 Wiki 的核心是概念卡片（短中文名），长文件名是爬虫副产品，已存在于文件系统且 index.md 引用不存在。改为只告警不强制。

> ⚠️ 注意: 当前已有 `20260630_160012-zhishixingqiu-124898.md` 等 11 个非概念名文件，只告警不自动改名。

---

### 个股分析/
  命名规则: **已有规范，保持不动**
  格式: `{代码}.{交易所}-{名称}.md`
  子目录规则:
  - 港股: `{5位数字}.HK-{中文名称}.md`
  - 北交所: `{6位数字}.BJ-{中文名称}.md`
  - 美股和其他: `{代码}.US-{中文/英文名称}.md`
  - 台湾股: `{代码}.TW-{名称}.md`（如有）
  示例: `00700.HK-腾讯控股.md`, `920018.BJ-宏远股份.md`, `NVDA.US-英伟达.md`
  正则（根目录）: `^\d{6}\.(SZ|SH)-.+\.md$`
  正则（港股）: `^\d{5}\.HK-.+\.md$`
  正则（北交所）: `^\d{6}\.BJ-.+\.md$`
  正则（美股和其他）: `^[A-Z0-9.]+\.US-.+\.md$`
  修正建议: 无需检查（已有明确规范，cron 编译时已确保合规）

---

### 交易规则/
  命名规则: 中文概念/规则名称.md（与 AI算力 类似，概念卡片风格）
  示例: `举牌.md`, `高股息精选.md`, `股权转让(并购重组).md`, `qmt-xtquant-direct-connection.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 只有 15 个文件，全部是概念卡片风格。少量英文名文件（如 `qmt-xtquant-direct-connection.md`）可接受。只检查非法字符和隐藏文件。
  建议理由: 目录名"交易规则"暗示内容为规则文档，当前文件实际是概念。保持宽松，仅排除非法字符。

---

### 周期行业/
  命名规则: 中文概念名称.md（板块/行业概念名）
  示例: `化工.md`, `水泥概念.md`, `钢铁.md`, `磷化工.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 只检查非法字符和隐藏文件。70 个文件均符合概念名风格。
  建议理由: 同 AI算力模式，概念卡片为主，已足够规整。

---

### 宏观研究/
  命名规则: `{时间戳}-{来源}-{标题摘要}.md`（日期前缀 + 描述性名称）
  示例: `20260703_081048-发现报告(财报)-中简科技2025年年度报告更正后-126347.md`, `券商研报.md`
  正则: `^(?!\.)(?!index\.md$)(?!log\.md$)[^<>:"/\\|?*\x00-\x1f]+\.md$`
  修正建议: 当前 11 个文件中 10 个为时间戳前缀的爬虫导入名，1 个为简短名。**不改名策略**——这些文件是爬虫编译产物，文件名包含来源唯一标识，改名会丢失溯源信息。只检查非法字符。
  建议理由: 宏观研究的来源多样（发现报告、东方财富、知识星球），文件名包含来源+ID，不可轻易改名。

---

### 政策/
  命名规则: 中文概念名称.md（政策解读类概念名）
  示例: `PPP概念.md`, `新型城镇化.md`, `统一大市场.md`, `深圳国企改革.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 只检查非法字符和隐藏文件。51 个文件全部为概念卡片风格。
  建议理由: 同 AI算力模式。

---

### 散户情绪/
  命名规则: `YYYY-MM-DD.md`（日期格式的每日情绪汇总）
  例外: 偶有微信文章导入（`wechat-inbound-*.md`）可保留
  示例: `2026-07-07.md`, `wechat-inbound-20260703-mp.weixin.qq.com-s-3txQfFhYqU6.md`
  正则: `^(?:\d{4}-\d{2}-\d{2}|wechat-inbound-|index|log)`
  修正建议: 9 个文件中 8 个已符合日期格式，1 个为微信文章导入。日期文件不改名。微信文件如果混入很多可建议改名为 `YYYY-MM-DD-{来源}.md` 格式，当前仅 1 个不强制。
  建议理由: 散户情绪本质是每日情绪汇总表，日期是最自然的索引。微信文章导入偶发，可保留原文件名。

---

### 新能源/
  命名规则: 中文概念名称.md（概念卡片）+ 少量爬虫导入文件
  示例: `光伏.md`, `新能源汽车.md`, `钠离子电池.md`, `20260701_204241-发现报告(国泰君安证券)-商品研究晨报-绿色金融与新能源-125404.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 概念卡片（60+/64）保持原样。爬虫导入的 2-3 个长文件名保留。只检查非法字符。
  建议理由: 同 AI算力模式，概念卡片为主，爬虫副产品不多。

---

### 方法论/
  命名规则: 宽松规则，文件名自描述即可。推荐 `{主题}.md`（中文/英文混合）
  示例: `评分体系方法论.md`, `三策略决策反馈闭环.md`, `qmttrailingstop工作流程.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 仅 7 个文件，全部合理可读。只检查非法字符。
  建议理由: 方法论文件数量少、命名风格多样，强行规整必要性低。

---

### 每日信息汇总/
  命名规则: **已有规范，保持不动**
  格式: `YYYY-MM-DD.md`（可选后缀 `_{分类字母}`）
  正则: `^\d{4}-\d{2}-\d{2}(_[A-Z])?\.md$`
  示例: `2026-07-07.md`
  修正建议: 脚本已检查此格式。

---

### 每日简报/
  命名规则: `YYYY-MM-DD.md`（与每日信息汇总一致）
  示例: `2026-07-06.md`
  正则: `^\d{4}-\d{2}-\d{2}\.md$`
  修正建议: 当前仅部分日期有文件（有缺口），已有文件全部符合 `YYYY-MM-DD` 格式。如果有非日期文件，建议按最近内容日期改名或添加日期前缀。
  建议理由: 简报天然按日生成，日期索引最合理。与每日信息汇总格式对齐。

---

### 消费医药/
  命名规则: 中文概念名称.md
  示例: `白酒.md`, `医药电商.md`, `幽门螺杆菌概念.md`, `露营经济.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 只检查非法字符。103 个文件全部符合概念名风格。
  建议理由: 同 AI算力模式。

---

### 金融地产/
  命名规则: 中文概念名称.md
  示例: `券商.md`, `银行.md`, `地产.md`, `跨境支付(CIPS).md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 只检查非法字符。33 个文件全部符合概念名风格。
  建议理由: 同 AI算力模式。

---

### 高端制造/
  命名规则: 中文概念名称.md
  示例: `低空经济.md`, `军工.md`, `机器人概念.md`, `商业航天.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 只检查非法字符。45 个文件全部符合概念名风格。
  建议理由: 同 AI算力模式。

---

### ai-computing/（历史遗留）
  状态: **已标记旧目录，不告警、不检查**（见 `KNOWN_LEGACY_DIRS`）
  内容: 仅 1 个文件 `kyber-delay-analysis-2026-07-06.md`

---

## 二、ai 域

> **简化策略**：ai 域各目录内容来源多样（手写文档、cron 产物、session 存档、知识卡片），文件名风格差异大。**不强制特定命名格式**，只检查：
> 1. 没有非法字符（`<>:"/\|?*`）
> 2. 不以 `.` 开头
> 3. 不以空格开头/结尾
> 4. `.md` 扩展名

### AI技术与模型/（55 文件）
  命名规则: 不强制格式，只检查非法字符。现有风格包括日期纯名（`2026-04-18.md`）、knowledge- 前缀、conclusion- 前缀、英文名等。
  示例: `2026-04-18.md`, `knowledge-a01-卧龙系统总览.md`, `browser-harness-浏览器自动化框架.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 55 个文件中有 5 个纯日期名（`2026-04-18.md` 等）、大量 knowledge-/conclusion- 前缀文件。这些已有稳定内部引用，不适宜改名。只检查非法字符。
  建议理由: 内容类型多元，强行统一标准会破坏已有 wikilink 引用。

### Agent与自动化系统/（19 文件）
  命名规则: 不强制格式，只检查非法字符。
  示例: `A01-卧龙系统总览.md`, `AI子系统重构.md`, `系统设计原则.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 风格包含 `A{NN}-` 前缀、`knowledge-` 前缀和中文名。不强制改名。

### AI工程与工具链/（16 文件）
  命名规则: 不强制格式，只检查非法字符。
  示例: `A04-核心配置文件说明.md`, `多智能体交易框架.md`, `system-performance-patterns.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 风格多样（有 A/D 编号前缀、英文名、中文名）。不强制改名。

### 记忆系统/（199 文件）
  命名规则: 不强制格式，只检查非法字符。
  现有风格:
  - `{YYYYMMDD}_{YYYYMMDD}_{HHMMSS}_{hash}.md`（自动 cron 存档，约 90 个）
  - `{YYYYMMDD}_cron_{uuid/hash}.md`（约 50 个）
  - `session-archive-{date}-{topic}.md`（约 30 个）
  - `P{NN}-{topic}.md` / `B{NN}-{topic}.md`（结构化文档，约 4 个）
  - `index.md`, `log.md`
  示例: `20260612_cron_4ea7577b_fdc6_4592_9a13_91c6a80fbdc_1783041547.md`, `session-archive-2026-06-11-daily-a-share-review.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 记忆系统是 gbrain 的自动产物，文件名由系统生成并包含唯一标识。**绝对不能改名**。仅检查非法字符。
  建议理由: 文件名包含 gbrain 内部唯一 hash/ID，改名会导致引用断裂。

### AI产品与应用/（0 文件）
  规则: 尚为空目录，暂不定义规则。
  修正建议: 暂无。

### AI基础设施/（1 文件）
  命名规则: 不强制格式，只检查非法字符。
  文件: `hermes-moa2-feasibility-2026-06-28.md`（合理可读）
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`

### 治理安全与评测/（0 文件）
  规则: 尚为空目录，暂不定义规则。

### Agent运行经验/（58 文件）
  命名规则: 不强制格式，只检查非法字符。
  现有风格:
  - `YYYY-MM-DD.md`（纯日期，~10 个）
  - `turn-{date}-{topic}.md`（~13 个）
  - `crystallization-{date}-{topic}.md`（~8 个）
  - `knowledge-{topic}.md`
  - `conclusion-{date}-{topic}.md`
  示例: `2026-05-07.md`, `turn-2026-06-23-0081.md`, `crystallization-2026-06-23-一次Agent运行故障的诊断与修复过程.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 风格多样，但命名本身有意义。只检查非法字符。
  建议理由: 运行经验包含多种类型的记录（turn 日志、crystallization 成果、纯日记），统一格式不实际。

### AI热点与信息/（0 文件）
  规则: 尚为空目录，暂不定义规则。

### 自动进化/（14 文件）
  命名规则: `YYYY-MM-DD.md`（纯日期，每日一条的进化日志）
  示例: `2026-07-07.md`
  正则: `^\d{4}-\d{2}-\d{2}\.md$`
  修正建议: 14 个文件全部符合 `YYYY-MM-DD.md` 格式。如有非日期文件，建议按日期改名。
  建议理由: 自动进化是每日 cron 产物，日期索引最合理。

### 工作流程/（4 文件）
  命名规则: 不强制格式，只检查非法字符。
  示例: `B05-AI工作流程.md`, `派工超时管理.md`, `routing-reflection-closed-loop.md`
  正则: `^[^<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]{0,79}\.md$`
  修正建议: 仅 4 个文件，全部命名合理。不强制改名。

---

## 三、reading 域

### 个人成长/
  命名规则: `reading-{来源}-{书名/主题}-{YYYY-MM-DD}.md`
  示例: `reading-douban-思考-快与慢-2026-05-04.md`, `reading-websearch-纳瓦尔宝典-2026-05-09.md`
  正则: `^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$`
  修正建议: 9 个文件全部符合此格式。如有非标准文件，建议按 `reading-websearch-{主题}-{YYYY-MM-DD}.md` 格式修改。
  建议理由: reading 域文件来自豆瓣/Perplexity/Web 搜索等固定来源，带来源前缀便于追溯，加日期便于排序。

### 人文历史/
  命名规则: `reading-{来源}-{书名/主题}-{YYYY-MM-DD}.md`
  示例: `reading-perplexity-bai-nian-gu-du-2026-07-02.md`, `reading-websearch-悉达多-2026-05-08.md`
  正则: `^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$`
  修正建议: 10 个文件全部符合格式。
  建议理由: 同个人成长。

### 商业管理/
  命名规则: `reading-{来源}-{书名/主题}-{YYYY-MM-DD}.md`
  示例: `reading-websearch-创业十八年-2026-05-11.md`
  正则: `^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$`
  修正建议: 2 个文件全部符合格式。

### 投资理财/
  命名规则: `reading-{来源}-{书名/主题}-{YYYY-MM-DD}.md`（大多数文件）
  例外: 中金研报（`中金-韩股杠杆风险-2026-06-28.md`）——属于研报导入，命名不同但合理。
  示例: `reading-douban-聪明的投资者-第4版注疏点评版-2026-05-05.md`, `中金-韩股杠杆风险-2026-06-28.md`
  正则: `^(?:reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}|中金-.+-\d{4}-\d{2}-\d{2})\.md$`
  修正建议: 9/10 文件符合 reading 格式，1 个中金研报文件名不同但合理。不强制修改中金文件。
  建议理由: 中金研报来自不同管道（fxbaogao），文件名格式有自身规律。

### 科技前沿/
  命名规则: `reading-{来源}-{书名/主题}-{YYYY-MM-DD}.md`
  示例: `reading-websearch-Agent设计模式-2026-05-07.md`, `reading-websearch-英伟达之道-2026-05-07.md`
  正则: `^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$`
  修正建议: 9 个文件全部符合格式。

### 跨分类随机/
  命名规则: `reading-{来源}-{书名/主题}-{YYYY-MM-DD}.md`
  示例: `reading-websearch-三生万物-2026-05-06.md`, `reading-websearch-置身事内-2026-05-06.md`
  正则: `^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$`
  修正建议: 5 个文件全部符合格式。

### archive/（0 文件）
  规则: 空目录，暂不定义规则。

---

## 四、全局禁止规则（所有目录强制）

| 规则 | 说明 |
|---|---|
| 非法字符 | `<>:"/\|?*` 以及 ASCII 控制字符 `\x00-\x1f` |
| 隐藏文件 | 文件名不能以 `.` 开头 |
| 首尾空格 | 不能以空格开头或结尾 |
| 扩展名 | 必须为 `.md` |
| 保留文件名 | `index.md`, `log.md`, `hot.md`, `README.md` 不检查 |
| 已知遗留目录 | `ai-computing/` 目录不检查、不告警 |

---

## 五、正则规则汇总表（供脚本使用）

```python
# ── 各目录正则规则配置 ──────────────────────────────────
# 结构: {目录名: {regex: str, description: str, fix: str}}

FILENAME_RULES: dict[str, dict] = {
    # === finance 域（有严格格式要求的目录） ===
    "每日信息汇总": {
        "regex": r"^\d{4}-\d{2}-\d{2}(_[A-Z])?\.md$",
        "description": "YYYY-MM-DD[_X].md",
        "fix": "按日期格式重命名",
    },
    "每日简报": {
        "regex": r"^\d{4}-\d{2}-\d{2}\.md$",
        "description": "YYYY-MM-DD.md",
        "fix": "按日期格式重命名（简报日期）",
    },
    "散户情绪": {
        "regex": r"^\d{4}-\d{2}-\d{2}(\.md|-.+\.md)$|^wechat-inbound-.+\.md$",
        "description": "YYYY-MM-DD.md 或 wechat-inbound-*.md",
        "fix": "按日期格式重命名，或保留 wechat-inbound 前缀",
    },
    "自动进化": {
        "regex": r"^\d{4}-\d{2}-\d{2}\.md$",
        "description": "YYYY-MM-DD.md",
        "fix": "按日期格式重命名",
    },
    # reading 域通用规则
    "个人成长": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$",
        "description": "reading-{来源}-{书名}-YYYY-MM-DD.md",
        "fix": "添加 reading-{来源}- 前缀和日期后缀",
    },
    "人文历史": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$",
        "description": "reading-{来源}-{书名}-YYYY-MM-DD.md",
        "fix": "添加 reading-{来源}- 前缀和日期后缀",
    },
    "商业管理": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$",
        "description": "reading-{来源}-{书名}-YYYY-MM-DD.md",
        "fix": "添加 reading-{来源}- 前缀和日期后缀",
    },
    "投资理财": {
        "regex": r"^(?:reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}|中金-.+-\d{4}-\d{2}-\d{2})\.md$",
        "description": "reading-{来源}-{书名}-YYYY-MM-DD.md 或 中金-{主题}-YYYY-MM-DD.md",
        "fix": "添加 reading-{来源}- 前缀和日期后缀，中金研报保持原格式",
    },
    "科技前沿": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$",
        "description": "reading-{来源}-{书名}-YYYY-MM-DD.md",
        "fix": "添加 reading-{来源}- 前缀和日期后缀",
    },
    "跨分类随机": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$",
        "description": "reading-{来源}-{书名}-YYYY-MM-DD.md",
        "fix": "添加 reading-{来源}- 前缀和日期后缀",
    },
    # 个股分析——子目录各有规则
    "港股": {
        "regex": r"^\d{5}\.HK-.+\.md$",
        "description": "{代码}.HK-{名称}.md",
        "fix": "按 5位代码.HK-名称 格式重命名",
    },
    "北交所": {
        "regex": r"^\d{6}\.BJ-.+\.md$",
        "description": "{代码}.BJ-{名称}.md",
        "fix": "按 6位代码.BJ-名称 格式重命名",
    },
    "美股和其他": {
        "regex": r"^[A-Z0-9.]+\.US-.+\.md$",
        "description": "{代码}.US-{名称}.md",
        "fix": "按 代码.US-名称 格式重命名",
    },
    "台湾股": {
        "regex": r"^[A-Z0-9.]+\.TW-.+\.md$",
        "description": "{代码}.TW-{名称}.md",
        "fix": "按 代码.TW-名称 格式重命名",
    },
}

# ── 宽松检查目录（只检查非法字符，不检查格式）──
LAX_DIRS: set[str] = {
    "AI算力", "交易规则", "周期行业", "宏观研究", "政策",
    "新能源", "方法论", "消费医药", "金融地产", "高端制造",
    "AI技术与模型", "Agent与自动化系统", "AI工程与工具链",
    "记忆系统", "AI产品与应用", "AI基础设施", "治理安全与评测",
    "Agent运行经验", "AI热点与信息", "工作流程", "archive",
}

# ── 已有规范不检查的根目录 ——
SKIP_CHECK_PARENTS: set[str] = {"个股分析"}
```

---

## 六、修改 step_filename_heal() 代码变更方案

### 当前问题

`step_filename_heal()` 目前只检查了：
1. `每日信息汇总` → `YYYY-MM-DD` 格式
2. `个股分析` → 跳过隐藏文件
3. 其余目录 → 直接 pass

需要扩展到覆盖 finance/ai/reading 所有目录。

### 设计原则

1. **三个维度检查**：
   - 维度 1（严格格式检查）：对已知格式规范的目录（每日信息汇总、每日简报、散户情绪、自动进化、reading 各目录、个股分析子目录）
   - 维度 2（宽松检查）：只检查非法字符 + 隐藏文件 + 首尾空格（AI算力、概念卡片目录等）
   - 维度 3（跳过检查）：不告警、不检查（`index.md`/`log.md`/`hot.md`/`README.md`，`ai-computing` 目录）

2. **只告警不改名**：除 `每日信息汇总` 外，所有目录**只告警不自动改名**。改名的风险太大——wikilink 引用、Obsidian 链接、gbrain 索引都会断。

3. **可配置规则表**：用 `FILENAME_RULES` dict 和 `LAX_DIRS` set 定义规则，不硬编码在代码逻辑中。

### 代码变更

**函数替换**：将 `step_filename_heal()` 替换为以下实现：

```python
# ── 文件名规则配置 ──────────────────────────────────────
# 严格格式检查目录（正则匹配）
FILENAME_RULES: dict[str, dict] = {
    "每日信息汇总": {
        "regex": r"^\d{4}-\d{2}-\d{2}(_[A-Z])?\.md$",
        "desc": "YYYY-MM-DD[_X].md",
    },
    "每日简报": {
        "regex": r"^\d{4}-\d{2}-\d{2}\.md$",
        "desc": "YYYY-MM-DD.md",
    },
    "散户情绪": {
        "regex": r"^\d{4}-\d{2}-\d{2}(\.md|-.+\.md)$|^wechat-inbound-.+\.md$",
        "desc": "YYYY-MM-DD.md or wechat-inbound-*.md",
    },
    "自动进化": {
        "regex": r"^\d{4}-\d{2}-\d{2}\.md$",
        "desc": "YYYY-MM-DD.md（每日进化日志）",
    },
    # reading 域（统一格式）
    "个人成长": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md",
    },
    "人文历史": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md",
    },
    "商业管理": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md",
    },
    "投资理财": {
        "regex": r"^(?:reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}|"
                 r"中金-.+-\d{4}-\d{2}-\d{2})\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md or 中金研报格式",
    },
    "科技前沿": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md",
    },
    "跨分类随机": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+-\d{4}-\d{2}-\d{2}\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md",
    },
    # 个股子目录
    "港股": {
        "regex": r"^\d{5}\.HK-.+\.md$",
        "desc": "{5位代码}.HK-{名称}.md",
    },
    "北交所": {
        "regex": r"^\d{6}\.BJ-.+\.md$",
        "desc": "{6位代码}.BJ-{名称}.md",
    },
    "美股和其他": {
        "regex": r"^[A-Z0-9.]+\.US-.+\.md$",
        "desc": "{代码}.US-{名称}.md",
    },
    "台湾股": {
        "regex": r"^[A-Z0-9.]+\.TW-.+\.md$",
        "desc": "{代码}.TW-{名称}.md",
    },
}

# 宽松目录名（只检查非法字符和隐藏文件）
LAX_DIRS: set[str] = {
    "AI算力", "交易规则", "周期行业", "宏观研究", "政策",
    "新能源", "方法论", "消费医药", "金融地产", "高端制造",
    "AI技术与模型", "Agent与自动化系统", "AI工程与工具链",
    "记忆系统", "AI产品与应用", "AI基础设施", "治理安全与评测",
    "Agent运行经验", "AI热点与信息", "工作流程", "archive",
}

# 个股分析是父目录，其子目录（港股/北交所等）各自有规则
# 所以个股分析本身跳过检查（子目录的文件不会以"个股分析"为 parent_dir）
SKIP_PARENTS: set[str] = {"个股分析"}

# 保留文件名
RESERVED_FILENAMES: set[str] = {"index", "log", "hot", "README"}
```

然后在 `step_filename_heal()` 中：

```python
def step_filename_heal(domain: str, report: HealReport, mode: str) -> None:
    """Step 3: 文件名合规检查（只告警不改名，体现铁律②：先读再编译）"""
    root = MACWIKI / domain
    if not root.exists():
        return

    for md_file in root.rglob("*.md"):
        stem = md_file.stem
        parent_dir = md_file.parent.name

        # 保留文件名跳过
        if stem in RESERVED_FILENAMES:
            continue

        # 历史遗留目录跳过
        if parent_dir in KNOWN_LEGACY_DIRS:
            continue

        # === 维度 0: 全局非法字符检查 ===
        rel_path = md_file.relative_to(MACWIKI)
        errors = []

        # 禁止以 . 开头（隐藏文件）
        if stem.startswith("."):
            errors.append("隐藏文件(.开头)")
            report.add("filename", f"[{domain}] {rel_path}: ❌ {errors[-1]}")

        # 禁止包含非法字符 (<>:"/\|?*)
        if re.search(r'[<>:"/\\|?*\x00-\x1f]', md_file.name):
            illegal_chars = re.findall(r'[<>:"/\\|?*\x00-\x1f]', md_file.name)
            errors.append(f"包含非法字符: {set(illegal_chars)}")
            report.add("filename", f"[{domain}] {rel_path}: ❌ {errors[-1]}")

        # 禁止首尾空格
        if md_file.name != md_file.name.strip():
            errors.append("文件名含首尾空格")
            report.add("filename", f"[{domain}] {rel_path}: ❌ {errors[-1]}")

        # 如果已有全局错误，跳过格式检查
        if errors:
            continue

        # === 维度 1: 严格格式检查（对已知格式规范的目录） ===
        if parent_dir in FILENAME_RULES:
            rule = FILENAME_RULES[parent_dir]
            if not re.match(rule["regex"], md_file.name):
                report.add("filename",
                           f"[{domain}] {rel_path}: "
                           f"不合规(期望{rule['desc']})")
            continue

        # === 维度 2: 宽松检查（只检查非法字符，已在前置检查完成） ===
        if parent_dir in LAX_DIRS:
            # 已通过全局非法字符检查，无需额外检查
            continue

        # === 维度 3: 跳过检查的目录（skip_parents 的子文件） ===
        if parent_dir in SKIP_PARENTS:
            continue

        # === 未知目录告警 ===
        report.add("filename",
                   f"[{domain}] {rel_path}: 未知目录 '{parent_dir}'，按宽松规则仅检查非法字符✅")
```

### 变更的要点

| 点 | 说明 |
|---|---|
| **只告警不改名** | 除 `每日信息汇总` 维度 1 现有逻辑外，所有目录只告警不 rename。改名风险高（wikilink, Obsidian, gbrain） |
| **全局前置检查** | 先检查非法字符/隐藏文件/空格，再检查格式。两者分离 |
| **FILENAME_RULES 表式配置** | 新增目录或改格式时只需更新 dict，不改代码逻辑 |
| **保留现有行为** | 每日信息汇总的检查逻辑完全保留（仅告警不 rename，已如此） |
| **兼容个股分析子目录** | 个股分析作为 `SKIP_PARENTS` 跳过，其子目录（港股/北交所等）在 `FILENAME_RULES` 中各自有规则 |
| **兼容 legacy** | `ai-computing` 在 `KNOWN_LEGACY_DIRS` 中，已跳过 |

### 在文件中的具体定位

- `FILENAME_RULES` dict: 放在 `KNOWN_LEGACY_DIRS` 之后（~line 34）
- `LAX_DIRS` set: 放在 `FILENAME_RULES` 之后
- `RESERVED_FILENAMES` set: 放在 `LAX_DIRS` 之后
- `SKIP_PARENTS` set: 放在 `RESERVED_FILENAMES` 之后
- `step_filename_heal()` 函数: 替换第 155-178 行的现有实现

### 注意事项 / 坑

1. **`rglob("*.md") 性能**：finance 个股分析下有 2700+ 文件，加上 memory 系统的 199 个文件，总扫描量约 3000+ 文件。每个文件只做字符串操作无 IO（除了检查 frontmatter 的除外），性能可接受（< 1 秒）。如果将来更慢，可以改为 `root.rglob("*.md")` 按 domain 迭代。

2. **`散户情绪` 的 wechat-inbound 例外**：目前只有 1 个 wechat-inbound 文件，如果将来增加更多来源（如 `xueqiu-`、`zsxq-`），需要更新 regex。

3. **`投资理财` 的中金研报例外**：当前只有 1 个 `中金-` 前缀文件，如果其他研究机构加入需要扩展 regex。

4. **`ai-computing` 已标记为 historic**：当前不检查。如果将来内容被正式迁移到 `AI算力/`，可以从 `KNOWN_LEGACY_DIRS` 移除。

5. **只告警不改名的策略**：如果主公将来需要自动改名，可以升级为：`stem_new = re.sub(pattern, replacement, stem)` + `md_file.rename(md_file.with_stem(stem_new))`。建议先在告警模式下运行一段时间确认规则合理，再开启自动改名。
