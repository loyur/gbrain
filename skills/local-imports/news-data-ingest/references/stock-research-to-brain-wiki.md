# 个股研报/研究文章 → macraw + macwiki 入库工作流

> 适用场景：用户分享/发送一篇个股研报、研究文章、调研纪要、深度分析 → 先核查持仓/股票池状态 → 保存原始稿到 macraw → 提炼核心逻辑进 macwiki 个股 wiki。
> 不走 `news_data` DB 入库（那是批量爬虫和结构化数据的通道）。个股深度研究是知识沉淀场景，归 macraw/macwiki。

## 前置检查

执行入库前先确认该股票在持仓或股票池中的状态：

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

使用 gbrain CLI 的 inline capture（**不要用 `--file` + `--slug` 组合**——gbrain 在该模式有 bug，会导致 `put_page failed: Page not found`。用 inline capture 传内容字符串）：

```bash
cd ~/.hermes/skills/rainevo/gbrain
bun run src/cli.ts capture "文章内容..." --slug "raw-YYYY-MM-DD-stockname-topic" --quiet
```

验证：
```bash
bun run src/cli.ts get "raw-YYYY-MM-DD-stockname-topic"
```

### Step 2: 更新个股 wiki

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

### Step 3: 触发 brain sync

```bash
cd ~/.hermes/skills/rainevo/gbrain
bun run src/cli.ts sync --source default
```

### Step 4: 汇报

向主公汇报已落地的两部分（macraw 原始稿 + wiki 更新要点），给出持仓状态和对该新信息的判断。

## 坑

1. **gbrain capture --file 不兼容自定义 slug**：`capture --file PATH --slug NAME` 会报 `put_page failed: Page not found`。必须用 inline capture：`capture "content" --slug NAME`。
2. **gbrain capture --stdin 同样有问题**：`--stdin` + 自定义 slug 在某些 gbrain 版本也失败。用 inline 传字符串是最稳定的方式。
3. **长文本 inline 注意事项**：shell 传参对特殊字符敏感（中文引号、长破折号、反引号等）。用 `cat <<'EOT'` 管道方式写入时不要同时用 `--stdin` + `--slug`。直接 `capture "$(cat file.md)" --slug NAME` 是最可靠的方式。
4. **wiki markdown 表格格式**：文件中的表格可能含 `||`（双竖线开头）表示首列为空。修改时保持一致性，不要引入 `|||`（三竖线）导致渲染错乱。
5. **追加来源锚点**：附录新增来源时，编号顺延（[S5]、[S6]...），内容注明 raw slug 以便溯源。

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
