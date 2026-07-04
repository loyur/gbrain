# Wiki Health Audit — 巡查检查清单

> 当主公要求「巡查 macwiki」或定期的 wiki 健康检查时使用的 6 点检查清单。
> 本 skill 侧重 **编译后的 compiled 内容检查**（raw→compiled 质量已在 content-to-wiki 覆盖）。

## 检查项（按优先级）

### 1️⃣ 索引一致性

检查 index.md 声明的板块目录与实际文件数是否匹配。

```bash
# 自动对比（AI 板块为例）
# index.md 声明的篇数 vs 实际 ls 计数
cd ~/.hermes/skills/rainevo/memory/macwiki/ai

# 查看板块目录实际篇数
for d in */; do echo "$d: $(ls "$d"*.md 2>/dev/null | wc -l)"; done
```

**常见发现**：
- 空板块（声明 0 篇，目录存在但为空）→ ✅ 正常
- 个股分析的大计数需展开子目录（根目录 + 北交所/港股/美股等）

### 2️⃣ 孤立页面

检查 compiled 目录下是否有文件未被 index.md 登记。

**方法**：
- index.md 中列出所有板块目录 → 对每个目录统计文件数
- 再 grep index.md 对照 count
- 检查每个 domain 根目录下是否有松散文件（应在板块子目录内）

### 3️⃣ Frontmatter 质量

抽样检查 frontmatter 完整性：

| 字段 | 期望值 | 常见问题 |
|------|--------|---------|
| `status` | `published` / `draft` / `archive` | 出现 `active`、`raw`、`compiled`、中文值、无引号等 |
| `confidence` | `"high"` / `"medium"` / `"low"`（字符串） | 数值 0.95、无引号 `high` 等 |
| `type` | 按 domain 定义的 type | 缺失 |
| `domain` | 应匹配所在领域 | 缺失或错误 |
| `provenance` | 应有 workflow/source 等 | 缺失或不完整 |

**规范化规则**（frontmatter 批量修复时用）：
- status: `active` → `published`；`raw`/`compiled` → compiled 目录下为 `published`，其他 `draft`；`"待分析"` → `draft`；`"superseded"` 或 `archived` → `archive`
- confidence: 数值 0.95 → `"high"`；0.8-0.94 → `"medium"`；< 0.8 → `"low"`；无引号 `high` → `"high"`
- 缺失 frontmatter 且是内容型页面的，补充 `type: note, status: draft, confidence: medium`
- **不修**日期日志文件（如 `ai/自动进化/YYYY-MM-DD.md` 类的设计性文件）

**工具链**：
- 用 Python `ruamel.yaml` 解析/写回，保留 frontmatter 格式
- 先 dry-run 统计，再批量修改
- 修改后随机抽 20-30 篇验证

### 4️⃣ 时间戳新鲜度

```bash
# 每个 domain 的最新/最旧 mtime
cd ~/.hermes/skills/rainevo/memory/macwiki
echo "=== AI ===" && find ai -name '*.md' -type f -exec stat -f '%Sm' {} \; | sort | tail -1 && echo "最旧" && find ai -name '*.md' -type f -exec stat -f '%Sm' {} \; | sort | head -1
echo "=== Finance ===" && find finance -name '*.md' -type f -exec stat -f '%Sm' {} \; | sort | tail -1 && echo "最旧" && find finance -name '*.md' -type f -exec stat -f '%Sm' {} \; | sort | head -1
```

- 超 30 天未更新 → ⚠️ 需关注
- 注意区分别 frontmatter `created`（内容首次创建）和文件系统 `mtime`（最近编译）

### 5️⃣ Broken Wikilinks

- `[[板块/页面]]` 形式的 wikilink 是否能在本仓库内解析
- **特别关注**：compiled 页中的 `[[raw/...]]` wikilink — raw 文件在同级 `macraw/` 仓库中，在 macwiki 仓库内无法解析，属于设计使然（跨仓库 Obsidian vault 场景）
- 跨板块链接（如 finance/消费医药 → finance/个股分析）需实际验证目标文件存在

### 6️⃣ Log 检查

读取 `macwiki/<domain>/log.md` 中的编译记录：

**重点标记**：
- `quality_gate_hard_blocked` — 质量门禁拦截
- 编译失败条目
- LLM 使用率异常（如 zai: 100% 可能消耗较多 credits）

**Quality Gate 拦截诊断**：

| 情景 | 判断 | 操作 |
|------|------|------|
| 空 cron session（0 input token, 0 output token） | ✅ 正确拦截 | 忽略 |
| 含 URL 编码标题、category 为空 | ⚠️ 边界 case — 内容有实质价值但元数据不完整 | 修复 frontmatter 后重跑编译 |
| 过短/乱码/重复内容 | ✅ 正确拦截 | 检查 raw 来源质量 |
| 看起来正常的内容被拦截 | ⚠️ 可能是 quality gate 阈值过严 | 检查 quality_gates.md 配置 |

## 巡查报告产出

每项给结论（✅ 正常 / ⚠️ 需关注 / ❌ 异常），2 段式汇报：
1. **结论综述** — 总体健康状态 + 关键问题表格
2. **逐项细节** — 每项结论 + 关键证据 + 修复建议

## 修复优先级

| 层级 | 修复内容 | 派工 |
|------|---------|------|
| 自动修复 | frontmatter 规范化（status/confidence） | 玄武写脚本批量修 |
| 自动修复 | index.md raw 章节补充 | 玄武直修 |
| 人工判断 | quality_gate_hard_blocked 的 raw 文件重跑 | 检查 raw 内容后派玄武重编译 |
| 人工决策 | 是否需要让 macwiki 内 wikilink 不依赖 macraw | 主公决定 |

## 参考

- macwiki 路径：`~/.hermes/skills/rainevo/memory/macwiki/`
- macraw 路径：`~/.hermes/skills/rainevo/memory/macraw/`
- 巡查后修复派工：玄武（Wiki 维护）/ 青龙（脚本编写）/ 朱雀（质量门禁评估）
