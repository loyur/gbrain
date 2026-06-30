# 研报/研究文章 → macraw + macwiki 入库工作流

> 适用场景：用户分享/发送一篇研报、研究文章、调研纪要、深度分析 → 保存原始稿到 macraw → 提炼核心逻辑进 macwiki。
> 不走 `news_data` DB 入库（那是批量爬虫和结构化数据的通道）。深度研究是知识沉淀场景，归 macraw/macwiki。

## 分支判断

收到文章后先判类型：

| 文章类型 | 入库路径 | 目标位置 |
|----------|---------|----------|
| **个股深度** | 更新个股 wiki | `macwiki/finance/个股分析/<code>-<名称>.md` |
| **行业/产业研究** | 新建概念 wiki | `macwiki/finance/<分类>/<主题>.md`（如 AI算力/MLCC.md） |
| **宏观/市场研报（非个股）** | 更新当日汇总（追加章节） | `macwiki/finance/每日信息汇总/` |
| **群聊/情绪观察** | 散户情绪 wiki | `macwiki/finance/散户情绪/` |
| **每日信息汇总** | 更新当日汇总 | `macwiki/finance/每日信息汇总/` |

### 重要：finance domain vs reading domain 的分界线

**核心原则：任何与 A 股投资直接或间接相关的研报/分析/市场文章，归 `finance` domain，不归 `reading` domain。**

判断标准：
- **finance domain**：内容涉及 A 股/港股/美股与中国资产相关的宏观、市场、行业、个股、风险分析、策略报告；即使以"阅读/知识分享"形式呈现（如中金公众号研报），只要核心内容是金融市场的分析判断，就走 `finance/每日信息汇总/` 或对应分类。
- **reading domain**：纯知识/方法论/书籍/商业/人文类内容，与 A 股投资无直接关联。如"我从达尔文那里学到的投资知识"是 investment philosophy（reading），"韩股杠杆风险有多大"是 market risk analysis（finance）。

**Pitfall：** 不要因为来源是"微信公众号/中金/券商公众号"或形式是"一篇文章/研报"就默认归 `reading/投资理财/`。判据是**内容主体**——讲的是"这个市场现在怎么样了/有什么风险/有哪些标的"（finance），还是"这个投资理念/方法论是什么"（reading）。不确定时问主公。

## 前置检查

个股类执行入库前先确认该股票在持仓或股票池中的状态：

```sql
-- 查持仓
SELECT ts_code, name, shares, cost_price, current_price
FROM public.portfolio_holding
WHERE shares > 0
  AND ts_code LIKE '%<code>%'
ORDER BY (shares * current_price) DESC NULLS LAST;

-- 查股票池
SELECT pool_type, ts_code, name, add_date, reason
FROM public.stock_pool
WHERE ts_code LIKE '%<code>%';
```

## 步骤

### Step 1: 保存原始稿到 macraw

**优先方案：gbrain capture inline**

```bash
cd ~/.hermes/skills/rainevo/gbrain
bun run src/cli.ts capture "文章内容..." --slug "raw-YYYY-MM-DD-topic" --quiet
```

验证：
```bash
bun run src/cli.ts get "raw-YYYY-MM-DD-topic"
```

**备选方案（gbrain capture --slug 反复失败时）：直接写文件 + git commit**

如果 gbrain capture 带 `--slug` 反复报 `put_page failed: Page not found`（v0.42.x 已知不稳定），走文件系统路径：

```bash
# 1. 直接写 markdown 文件到 macwiki/raw/
#    文件路径：~/.hermes/skills/rainevo/memory/macwiki/raw/YYYY-MM-DD-topic.md
#    必须含 YAML frontmatter（title, date, source, type=raw）

# 2. git add + commit
cd ~/.hermes/skills/rainevo/memory/macwiki
git add raw/YYYY-MM-DD-topic.md
git commit -m "feat(macwiki): raw/YYYY-MM-DD-topic"

# 3. gbrain sync 必须看到新 commit 才会检测到变化
cd ~/.hermes/skills/rainevo/gbrain
bun run src/cli.ts sync --source default --no-pull
```

> ⚠️ gbrain sync 依赖 git commit 检测新文件。仅 git add（未提交）或直接写文件但未 add 不会被 sync 识别——会显示 "0 changed source(s)"。

### Step 2: 更新/新建 wiki 知识页

#### 个股类

个股 wiki 文件路径：`~/.hermes/skills/rainevo/memory/macwiki/finance/个股分析/<code>.<后缀>-股票名.md`

直接修改该 markdown 文件，更新的典型内容：
- **§一 业务表**：新增业务线/逻辑行
- **§三 增长曲线**：新增增长点及确定性评级
- **§三 催化剂**：新增催化事件
- **§四 风险**：新增风险项
- **§五 核心矛盾**：更新核心矛盾描述
- **§五 支持理由/警惕点**：更新观察点
- **§五 一句话总结**：刷新
- **附录**：新增来源锚点引用

#### 行业/产业类

新建概念 wiki 页，路径按所属分类（如 `AI算力/`、`高端制造/`）。

推荐结构：

```
---
title: "XXX — 行业概览"
date: YYYY-MM-DD
type: concept
tags: [tag1, tag2, ...]
---

# XXX 行业概览

> 编译自：<来源> | 日期

## 一句话

50字内核心判断。

## 供需核心矛盾

- 需求端关键数据
- 供给端约束
- 最新变化信号

## 主要标的（A股）

| 标的 | 代码 | 角色 | 核心逻辑 |
|------|------|------|----------|

## 风险

## 交叉引用

- raw:[链接](raw/XXX.md)
- 个股:[链接](个股分析/XXX.md)
```

### Step 3: 触发 brain sync

```bash
cd ~/.hermes/skills/rainevo/gbrain
bun run src/cli.ts sync --source default
```

### Step 4: 汇报

向主公汇报已落地的两部分（macraw 原始稿 + wiki 更新要点）。持仓相关需给出对该新信息的判断。

## 坑

1. **gbrain capture --slug 不稳定**（v0.42.x）：`capture --file PATH --slug NAME` 和 `capture "content" --slug NAME` 都可能报 `put_page failed: Page not found`。有时成功有时失败，无法预测。**长文本或重要内容优先走文件系统写 + git commit 备选方案**。
2. **gbrain sync 依赖 git commit**：新文件仅 git add 不 commit 不会被 sync 检测到。需要 commit 后 sync 才会看到 "+2 added"。
3. **长文本 inline 注意事项**：shell 传参对特殊字符敏感（中文引号、长破折号、反引号等）。文件系统写入不受此限制。
4. **wiki markdown 表格格式**：文件中的表格可能含 `||`（双竖线开头）表示首列为空。修改时保持一致性，不要引入 `|||`（三竖线）导致渲染错乱。
5. **追加来源锚点**：附录新增来源时，编号顺延（[S5]、[S6]...），内容注明 raw slug 以便溯源。
6. **不得新建目录**：不论 macraw 还是 macwiki，slug 必须使用 index 中已存在的分类目录（如 `个股分析/`、`AI算力/`、`每日信息汇总/`、`新能源/`、`金融地产/`），禁止创建 `research/` 等 index 中不存在的顶层分类。方法论/金工类研报若无对应分类，归入 `macraw/finance/` 作为原始素材，不上 `wiki/analysis/` 或 `finance/research/` 等新目录。判断依据：看 macwiki/finance/ 下已有哪些一级子目录。
7. **Slug 禁用中文**：`put_page` 的 slug 含中文会导致 `addTag failed: page not found` 错误。slug 统一用英文/拼音 kebab-case（如 `ht-self-evolving-skill-2026-0527`）。前端的 `title` 字段正常写中文，不受影响。
8. **macraw 页面统一 type: media**：原始文章/研报存入 macraw 时，frontmatter type 固定为 `media`（不是 `analysis`、`compiled`、`note`）。`analysis` 类型的 schema 要求前缀为 `wiki/analysis/` 或 `analysis/`，与 macraw 目录不兼容。

## 群聊/情绪观察类文章 → 散户情绪 wiki 编译

群聊汇总类文章（「25个炒股群围观记录」「盘后复盘」「龙虎榜」「情绪观察」）不走个股 wiki 更新路径，走独立的散户情绪 wiki。

### 输出格式

散户情绪 insight 页采用以下结构：

```
# 散户情绪扫描 YYYY-MM-DD

> 编译自：<来源> | 日期

## 总览
盘面主线概括、资金流向特征

## 板块情绪热力图
| 板块 | 情绪热度 | 核心关注 | 分歧焦点 |
|------|---------|---------|---------|

## <个股名>相关情绪（如有持仓相关个股）
**出现频次**：提及的板块和上下文
**方向A**：摘要
**方向B**：摘要  
**情绪信号**：兴奋/分歧/观望等定性判断

## 关键分歧汇总

## 机会前瞻（群聊共识）
```

### 交叉引用到个股 wiki

若群聊中持仓个股（如利元亨）有新方向/新逻辑出现（如 TGV），在个股 wiki 的"催化剂事件"或"支持理由"中追加一条情绪催化信号，标注日期和来源 slug。

### 存储路径

- macraw slug：`raw-groupchat-YYYY-MM-DD-<序列>`
- 散户情绪 wiki：`macwiki/finance/compiled/散户情绪/YYYY-MM-DD-散户情绪扫描.md`
- 个股 wiki 交叉引用：`macwiki/finance/个股分析/<code>.<后缀>-<股票名>.md`

### 执行时机

- 用户发来群聊/情绪观察 URL 说"爬取并入库" → 按此流程处理
- 不派玄武（用户指令直接要求入库，大象直接完成；如用户说"编译"再派玄武）
- 不写入 news_data 表
