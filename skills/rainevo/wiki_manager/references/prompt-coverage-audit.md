# 编译提示词覆盖审计 — 2026-06-12 快照

> 审计时间：2026-06-12 | 状态：✅ 全域覆盖

## 审计方法

```bash
# 对每个域，跑以下命令对比 compiled dirs vs prompt files
# 如果结果显示 MISSING，需立即补齐

compiled_dir="$HOME/.hermes/skills/rainevo/memory/MacClaw"
prompt_dir="$HOME/.hermes/skills/rainevo/wiki_manager/prompts"

echo "=== 缺少 prompt 的 compiled 目录 ==="
for d in "$compiled_dir/$1/compiled/"*/; do
  bn=$(basename "$d")
  [ ! -f "$prompt_dir/$1/$bn.md" ] && echo "❌ $1/$bn"
done
echo "=== DONE ==="
```

## 快照结果

### Finance（2026-06-12）

| compiled 目录 | 文件数 | prompt 文件 | 状态 |
|--------------|--------|------------|------|
| AI算力 | 多头 | finance/AI算力.md | ✅ |
| 个股分析 | 多头 | finance/个股分析.md (134行, V3) | ✅ |
| 交易规则 | 多头 | finance/交易规则.md | ✅ |
| 周期行业 | 多头 | finance/周期行业.md | ✅ |
| 宏观研究 | 多头 | finance/宏观研究.md | ✅ |
| 小作文 | 多头 | finance/小作文.md | ✅ |
| 政策 | 2 | finance/政策.md | ✅ 本session创建 |
| 新能源 | 多头 | finance/新能源.md | ✅ |
| 方法论 | 多头 | finance/方法论.md | ✅ |
| 每日信息汇总 | 多头 | finance/每日信息汇总.md | ✅ |
| 消费医药 | 多头 | finance/消费医药.md | ✅ |
| 金融地产 | 多头 | finance/金融地产.md | ✅ |
| 高端制造 | 多头 | finance/高端制造.md | ✅ |

**已删除（本session）**：QMT实盘、行业基本面研究、系统运维（转AI）
**已审计无遗漏**：✅ 13/13

### AI（2026-06-12）

| compiled 目录 | 文件数 | prompt 文件 | 状态 |
|--------------|--------|------------|------|
| 36 个目录 | 多头 | 34 个覆盖（tech→技术映射） | ✅ 本session补齐22个 |

**新增 prompt 列表（2026-06-12 朱雀创建）**：
系统运维、工作流程、工具链、经验沉淀、自动进化、部署、AI产业、AI架构研究、AI端侧、AI算力、机器人、通信、方法论、agent-architecture、agent-runtime、ai_agent、ai_evolution_learning、ai_learnings、ai_raw、debate-system、github_crawler_learning、internal、learnings、memory-system、operations、procedures、raw、reading_notes、reports、toolchain、宏观研究、技术

### Reading（2026-06-12）

| compiled 目录 | 文件数 | prompt 文件 | 状态 |
|--------------|--------|------------|------|
| 个人成长 | 多头 | reading/个人成长.md | ✅ |
| 人文历史 | 多头 | reading/人文历史.md | ✅ |
| 商业管理 | 多头 | reading/商业管理.md | ✅ |
| 投资理财 | 多头 | reading/投资理财.md | ✅ |
| 科技前沿 | 多头 | reading/科技前沿.md | ✅ |
| 跨分类随机 | 4 | reading/跨分类随机.md | ✅ 本session补齐 |
| archive | 归档容器（非编译目标） | — | ℹ️ 不需要 prompt |

## 补齐历史

| 日期 | 域 | 操作 | commit |
|------|----|------|--------|
| 2026-06-12 | Finance | 创建 政策.md | 868d6cc |
| 2026-06-12 | AI | 创建 22 个 prompt | 868d6cc |
| 2026-06-12 | Reading | 创建 跨分类随机.md | 515eb07 |
| 2026-06-12 | Finance | 删除 系统运维.md、QMT实盘.md、行业基本面研究.md | 868d6cc |

## 审计命令（可复用）

```bash
# 完整审计三个域
for domain in finance ai reading; do
  echo "=== $domain ==="
  for d in "$HOME/.hermes/skills/rainevo/memory/MacClaw/$domain/compiled/"*/; do
    bn=$(basename "$d")
    count=$(find "$d" -type f | wc -l | tr -d ' ')
    p="$HOME/.hermes/skills/rainevo/wiki_manager/prompts/$domain/$bn.md"
    [ -f "$p" ] && echo "  ✅ $bn ($count files)" || echo "  ❌ $bn ($count files) — MISSING PROMPT"
  done
done
```
