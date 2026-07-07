# ROUTING_MATRIX 扩展 + DEFAULT_FALLBACK_SUBDIR 修复（2026-07-07）

## 背景

原 ROUTING_MATRIX 仅 6 条规则，`DEFAULT_FALLBACK_SUBDIR = "每日信息汇总"`。实测 500 条中有 67% 堆在每日信息汇总，宏观研究和个股分析以外的 category 完全无法分流。

## 修改内容

**DEFAULT_FALLBACK_SUBDIR**: `"每日信息汇总"` → `"其他新闻"`

**ROUTING_MATRIX**: 6 条 → 25 条，覆盖 4 个来源 × 11 个分类组合。新增的精确路由：

| 来源 | Category | 路由到 |
|---|---|---|
| zsxq | AI算力/芯片/GPU/光模块/HBM | ai-computing/ |
| zsxq | 散户情绪/情绪/散户 | retail-sentiment/ |
| zsxq | 新能源/光伏/锂电/储能/风电/电动车/电池 | new-energy/ |
| zsxq | 消费医药/消费/医药/白酒/食品/CRO/创新药 | consumer-healthcare/ |
| zsxq | 高端制造/机器人/军工/航天/低空经济/自动化 | market-hotspots/ |
| zsxq | 周期行业/化工/有色/钢铁/煤炭/石油/材料/期货 | cyclical-industries/ |
| zsxq | 金融地产/银行/券商/保险/地产 | market-hotspots/ |
| zsxq | 方法论/投资体系/框架/策略 | methodology/ |
| zsxq | 交易规则/交易制度/QMT/实盘 | trading-rules/ |
| xueqiu | 宏观研究/市场热点/政策宏观 | 宏观研究/ |
| xueqiu | 散户情绪/情绪/股民 | retail-sentiment/ |
| eastmoney_news | AI算力/芯片/半导体 | ai-computing/ |
| eastmoney_news | 个股分析/个股/股票 | 个股分析/ |
| eastmoney_news | 新能源/光伏/锂电/储能/风电 | new-energy/ |
| eastmoney_news | 消费医药/消费/医药 | consumer-healthcare/ |
| eastmoney_news | 高端制造/机器人/军工 | market-hotspots/ |
| eastmoney_news | 周期行业/化工/有色/钢铁 | cyclical-industries/ |
| eastmoney_news | 散户情绪/情绪/散户 | retail-sentiment/ |
| jiuyan | 全部（无限定） | 个股分析/ |

## route_category() 重构

旧函数有 3 套冗余 fallback（ROUTING_MATRIX 后的 zsxq/eastmoney/xueqiu guard clause + jiuyan 的独立 category 匹配 + jinfutou guard clause）。重构为 4 步清晰链：

```
FALLBACK_SUBDIRS → ROUTING_MATRIX → 遗留来源硬编码 → DEFAULT_FALLBACK_SUBDIR
```

移除的硬编码：
- `if "zsxq" in source or "知识星球" in source: return "每日信息汇总"`（已被 ROUTING_MATRIX 兜底覆盖）
- `if "eastmoney" in source: return "宏观研究"`（已被 ROUTING_MATRIX 覆盖）
- `if "xueqiu" in source: return "个股分析"`（已被 ROUTING_MATRIX 覆盖）
- jiuyan 的独立 category allow-list 匹配（已被 ROUTING_MATRIX 的 `jiuyan→个股分析` 覆盖）

### 保留的遗留硬编码（无法在 ROUTING_MATRIX 中表达）：
- `jinfutou/金斧头` → `其他新闻`（单一来源，无 category 匹配逻辑）
- `发现报告` → `宏观研究`（source 名含括号机构名变体，用 `in` 匹配）

## directory mapping gotcha

macraw/finance/ 的实际目录名与 wiki_classification.yaml 的 cn 名不一致：

| 代码中 category 名 | 实际 macraw/daily-info 目录 |
|---|---|
| 新能源 | new-energy/ **(en)** |
| 消费医药 | consumer-healthcare/ **(en)** |
| 周期行业 | cyclical-industries/ **(en)** |
| 高端制造, 金融地产 | market-hotspots/ **(聚合兜底)** |
| 散户情绪 | retail-sentiment/ **(en)** |
| 方法论 | methodology/ **(en)** |
| 交易规则 | trading-rules/ **(en)** |
| AI算力, AI板块 | ai-computing/ **(en)** |

验证命令：
```bash
ls -d ~/.hermes/skills/rainevo/memory/macraw/finance/daily-info/*/
```
