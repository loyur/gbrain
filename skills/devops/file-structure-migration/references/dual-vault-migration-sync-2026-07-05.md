# Dual-Vault 迁移实战：macraw Phase 1-5+F（2026-07-05）

> 37,461 文件（96.9% 含中文）→ 全量英文 slug 迁移 + 并行 vault 不同步发现

## 背景

Hermes 知识库采用双 vault 模型：
- **macraw/**（37,461 文件）— 原始素材库，未经编译
- **macwiki/**（3,805 文件）— LLM 编译后的知识库

两者独立目录结构，独立命名规则。`macraw` 在 `.gitignore` 中，不产生 git 变更。

## 文件名模式（6 种，Pattern A-F）

| 模式 | 匹配正则 | 文件数 | 占比 | 迁移策略 |
|---|---|---|---|---|
| A: `YYYYMMDD_HHMMSS-source-中文title-N.md` | `^\d{8}_\d{6}-[a-z0-9]+-.*-\d+\.md$` | ~32,182 | 85.9% | **简化**：去掉中文title，保留日期+source+ID |
| B: `CODE.MARKET-中文公司名.md` | `^\d{6}\.[A-Z]{2}-.*\.md$` | ~3,102 | 8.3% | `CODE.MARKET-pinyin-name.md` |
| C: `YYYY-MM-DD-title.md` | `^\d{4}-\d{2}-\d{2}-.*\.md$` | ~675 | 1.8% | 日期保留+拼音 |
| D: 纯数字/符号 | — | <500 | <1% | **跳过** |
| E: 纯英文 | — | <500 | <1% | **跳过** |
| F: 自由命名（ai/ 板块） | — | ~300 | <1% | 中文转拼音 |

### 模式 A 简化正则（Python）

```python
import re
m = re.match(r'^(\d{8}_\d{6}-[a-z0-9_]+)-.*-(\d+)\.md$', filename)
if m:
    new_name = f"{m.group(1)}-{m.group(2)}.md"
```

注意：source 部分（`-cls-`、`-xueqiu-`、`-zsxq-` 等）已含英文标识，无需翻译。

### Slugify 函数（拼音转换）

```python
import re
from pypinyin import lazy_pinyin, Style

# 保留的英文缩写（不转拼音）
KNOWN_ACRONYMS = {'AI','PCB','MLCC','CCL','GS','ETF','LP','DCF',
                  'ROCE','CAGR','ESG','GPT','LLM','MCP','API',
                  'SaaS','CPU','GPU','TMT','PE','PB','ROE','PS','CPO'}

def slugify_cn(text):
    # 1. 全角→半角
    text = text.replace('Ａ','A').replace('Ｂ','B') \
               .replace('（','(').replace('）',')').replace('，',',')
    # 2. 中文→拼音（保护已知缩写）
    for word in KNOWN_ACRONYMS:
        text = text.replace(word, f'_{word}_')
    result = []
    for char in text:
        if '\u4e00' <= char <= '\u9fff':
            result.append(lazy_pinyin(char, style=Style.NORMAL)[0])
        else:
            result.append(char)
    text = ''.join(result)
    for word in KNOWN_ACRONYMS:
        text = text.replace(f'_{word}_', word)
    # 3. 特殊字符归一化
    text = re.sub(r'[&]', ' and ', text)
    text = re.sub(r'[+]', ' plus ', text)
    text = re.sub(r'[%]', ' pct ', text)
    text = re.sub(r'[()（）【】]', '', text)
    text = re.sub(r'[\s_]+', '-', text)
    text = re.sub(r'-{2,}', '-', text)
    text = text.strip('-').lower()
    return text
```

## 目录映射表

### ai/（11 个）

```
AI技术与模型          → ai-tech-models
AI工程与工具链        → ai-engineering-toolchain
AI架构研究             → ai-architecture-research
AI热点与信息           → ai-trends-info
Agent运行经验          → agent-operational-experience
工作流程               → workflows
系统架构               → system-architecture
系统运维               → system-operations
经验沉淀               → learnings
自动进化               → auto-evolution
记忆系统               → memory-system
```

含 `ai/raw/` 下对应子目录 3 个（自动进化、记忆系统等）。

### finance/（18 个）

```
个股分析     → stock-analysis
宏观分析     → macro-analysis
宏观研究     → macro-research
研报纪要     → research-notes
每日信息汇总 → daily-digest
市场热点     → market-hotspots
知识星球     → zsxq
其他新闻     → other-news
雪球         → xueqiu
散户情绪     → retail-sentiment
AI算力       → ai-computing
新能源       → new-energy
周期行业     → cyclical-industries
消费医药     → consumer-healthcare
方法论       → methodology
政策         → policy
交易规则     → trading-rules
群围观记录   → group-chat-logs
```

含 `finance/raw/` 下对应子目录 5 个。未映射：`raw/金融地产/`（不在映射表中）。

## 执行顺序

```
Phase 0: 备份（macraw + macwiki, rsync 硬链接快照）
Phase 1: ai/ 目录名迁移（11 个低风险目录）
Phase 2: finance/ 目录名迁移（18 个低风险目录）
Phase 3: stock-analysis/ + stock/ + macro-analysis/ 文件迁移（~5,451 文件，模式 B+C）
Phase 4: zsxq/ 文件迁移（~16,445 文件，模式 A，最大批次）
Phase 5: other-news/ + 剩余文件（~13,847 文件，模式 A）
Phase F: ai/reading/ 等自由命名文件（~113 文件，模式 F）
```

每 Phase 内先生成映射表（old_path|new_path，写入 CSV），检查冲突（新名已存在），然后批量 `mv`。全程 `mv -n` 防止覆盖。

## 验证标准

```bash
# 1. 文件数不变（37,461）
find macraw -type f -name '*.md' | wc -l

# 2. 无中文文件名残留
find macraw -type f -name '*[^ -~]*' 2>/dev/null | head -20

# 3. macwiki wikilink 完整性
# 先替换 wikilink（旧路径→新路径），再验证
grep -ro '\[\[[^]]*\]\]' macwiki/ | perl -ne 'print if /[^\x00-\x7F]/' | wc -l
```

## 核心发现：dual-vault 不同步

macraw 全部迁移为英文 slug 后，macwiki **未自动同步**：

| 检查项 | macraw（迁移后） | macwiki（同步前） |
|---|---|---|
| 中文目录名 | 0 | **34 个** |
| 中文文件名 | 0 | **3,705 个** |
| 中文 wikilink | — | **9,852 个** |
| 断裂 wikilink | — | **955 个** |

**原因**：subagent 报告"macwiki 0 个中文 wikilink，无需替换"——只检查了 wikilink 格式（`[[...]]`中有无 CJK 字符），忽略了目录名和文件名本身仍是中文。大象独立检查后才发现问题。

**修正**：迁移完成后，必须对 compiled vault 也做 7 项独立验证：
1. 中文文件名 grepping（`find -name '*[^ -~]*'`）
2. 中文目录名 grepping（`find -type d -name '*[^ -~]*'`）
3. 中文 wikilink 扫描（文件内容 `[[...]]` 中是否含 CJK）
4. 旧路径引用扫描（文件内容中是否含旧中文目录名）
5. 总文件数确认
6. index.md 完整性检查
7. 断裂 wikilink 验证（路径是否存在）

**后续方案**：macwiki 需重新编译（从已迁移的 macraw 重新生成）或手动迁移（rename + wikilink 替换）。reading/ 模块不经过编译流水线，需单独处理。

## 参考

- 完整迁移计划：`~/.hermes/plans/macraw-slug-migration-plan.md`
- 朱雀决策 Brief：`~/.hermes/plans/decision-brief-2026-07-05.md`
- 映射表 CSV：`/tmp/macraw-migration-mapping.csv`（35,857 行）
- 备份：`/tmp/macraw-backup-20260705` + `/tmp/macwiki-backup-20260705`
