---
name: file-structure-migration
version: 1.0.0
description: 大规模文件/目录结构迁移方案设计方法学 — 从抽样调查、模式识别、映射规则设计、引用影响评估到分批执行与回滚的完整工作流。适用于中文→英文 slug 迁移、目录扁平化、命名规范化等文件系统重构场景。
triggers:
  - 文件名迁移
  - 目录重命名
  - slug 规范化
  - 文件名改英文
  - 大规模 rename
  - 文件结构重构
  - 中文文件名
  - 文件名规则
  - 批量改名
  - 路径迁移方案
  - 文件归类调整
  - 目录结构调整
  - 文件名审计然后修改
  - 重命名计划
  - 文件系统重构
  - 代码中硬编码的路径字符串
  - category/domain 字符串替换
  - 双 vault 同步
---

# File Structure Migration — 大规模文件/目录结构迁移方案设计

## 定位

当需要大规模（1000+ 文件）重命名文件或目录时，不能直接 `mv` 了事。本 skill 提供端到端方案设计方法学：

1. **先采样评估** — 理解分布特征和模式
2. **再设计规则** — 分模式处理，避免一刀切
3. **评估影响面** — wikilink、引用、索引全部考虑
4. **分批执行+回滚** — 可审计、可恢复
5. **仅出方案不执行** — 本 skill 设计上只产出计划，不直接操作文件系统

> **重要**：方案设计阶段不执行任何 `mv` / `rename` / `sed -i`。方案输出后由执行角色（白虎/青龙）按计划执行。

## 工作流

### Phase 1: 抽样调查与模式识别

在动手前，先通过统计命令采集全量数据，理解文件名的分布特征。

```bash
# 核心统计
# 1. 文件总数
find <target_dir> -type f -not -name '.DS_Store' | wc -l

# 2. 含中文的文件/目录
find <target_dir> -type f | perl -ne 'print if /[^\x00-\x7F]/' | wc -l
find <target_dir> -type d | perl -ne 'print if /[^\x00-\x7F]/' | sort

# 3. 各模式正则统计
# 模式 A: YYYYMMDD_HHMMSS-xxx
find <target_dir> -type f -name '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9]*' | wc -l

# 模式 B: CODE.MARKET-name (stock code)
find <target_dir> -type f -name '[0-9][0-9][0-9][0-9][0-9][0-9].[A-Z][A-Z]*' | wc -l

# 模式 C: YYYY-MM-DD-xxx (dash date)
find <target_dir> -type f -name '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*' | wc -l

# 4. 来源前缀分布（模式 A 特有）
find . -type f -name '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9]*' | \
  perl -pe 's|.*/(\d{8}_\d{6})-([^-]+)-.*|$2|' | sort | uniq -c | sort -rn | head -20

# 5. 特殊字符统计
echo "--- parentheses ---"
find . -type f -name '*(*' | wc -l
echo "--- dots beyond extension ---"
find . -type f -name '*.*.*' | wc -l
echo "--- spaces ---"
find . -type f -name '* *' | wc -l
echo "--- ampersand ---"
find . -type f -name '*&*' | wc -l
```

**输出格式**：一个分类统计表，每类标明：
- 模式名、匹配正则、文件数、占比
- 典型示例（2-3 个）
- 特殊字符出现频率

### Phase 2: 映射规则设计

对每种模式分别设计映射规则，不要一刀切。

#### 规则框架

```
通用 Slugify 规则集:
  1. 全角→半角（Ａ→A，１→1，,→, 等）
  2. 中文字符 → pinyin 全拼
     例外：知名英文缩写保留（AI, PCB, MLCC, ETF 等）
  3. 空格 → 连字符 -
  4. 特殊字符：顿号/逗号→-，括号→删除，&→and，+→plus，%→pct
  5. 连续连字符缩并
  6. 首尾连字符修剪
  7. 全小写
  8. 超长截断（180 字符 + 尾部 hash 8 位）
```

#### 按模式的映射策略

| 文件名模式 | 推荐策略 | 原因 |
|---|---|---|
| YYYYMMDD_HHMMSS-source-中文title-ID.md | **简化**：保留日期+source+ID，去掉中文title | title 信息在文件内容中；文件名太长时有截断风险；source+ID 已保证唯一 |
| CODE.MARKET-中文公司名.md | **保留代码+拼音**：CODE.MARKET-pinyin-name.md | 股票代码唯一；拼音辅助人工阅读 |
| YYYY-MM-DD-中文标题.md | 完整转拼音 | 文件少、无 ID 后缀，拼音是唯一可读标识 |
| 纯数字文件名 | **跳过** | 已在英文目录下，无中文 |
| 纯英文文件名 | **跳过** | 已符合规范 |
| 自由命名（如 ai/ 板块） | 完整转拼音/翻译 | 文件少(~300)可逐条确认 |

#### 目录名称映射

预定义 1:1 映射表。不要用脚本自动转，因为目录名是导航主干，需要人工确认。

```yaml
# 示例格式
旧目录 → 新目录
股市分析 → stock-analysis
知识星球 → zsxq
宏观分析 → macro-analysis
```

#### 股票名称映射

对高频股票（TOP 50-100）预定义英文 slug，其余自动 pinyin 生成：

```python
# 伪代码
STOCK_SLUG_OVERRIDES = {
    "贵州茅台": "moutai",
    "宁德时代": "catl",
    "比亚迪": "byd",
    "药明康德": "wuxi-apptec",
    # ... TOP 50
}

def stock_slug(name):
    if name in STOCK_SLUG_OVERRIDES:
        return STOCK_SLUG_OVERRIDES[name]
    # fallback: pinyin
    slug = '-'.join(lazy_pinyin(name))
    return slug.lower()
```

### Phase 3: 引用影响评估

这是最关键也是容易被跳过的一步。大规模 rename 后，所有指向旧路径的引用都会断裂。

#### 3a: Wikilink 分析

```bash
# 1. 统计引用被迁移目录的 wikilink 总数
grep -roh '\[\[[^\]]*\]\]' <linked_docs_dir>/ --include='*.md' 2>/dev/null | \
  perl -ne 'while(/\[\[([^|\]]+)/g) { print "$1\n" }' | \
  grep '<target_dir_prefix>' | sort -u | wc -l

# 2. 统计含中文的 wikilink 总数
grep -roh '\[\[[^\]]*\]\]' <linked_docs_dir>/ --include='*.md' 2>/dev/null | \
  perl -ne 'while(/\[\[([^|\]]+)/g) { print "$1\n" }' | \
  perl -ne 'print if /\p{Han}/' | sort -u | wc -l
```

**需要统计的指标**：
- 唯一目标数（有多少个不同的文件被引用）
- 总引用次数（目标被引用了多少次）
- 按目录/板块分组统计（哪些板块受冲击最大）
- 引用的格式（纯路径还是 `[[path|display]]` 格式）

#### 3b: 代码中硬编码的 category/domain 字符串

这是最容易忽略、也是最难处理的一类引用。当目录名本身就是业务分类标识（如"个股分析"、"每日信息汇总"、"记忆系统"）时，它们会被大量硬编码在代码中：

```python
# 典型模式
STOCK_MERGE_CATEGORY = "个股分析"            # 常量赋值
if category == "个股分析" and reportish:      # 字符串比较
if "个股分析" in raw_path.parts:             # 路径部件检查
stock_dir = compiled / "个股分析"             # Path 拼接
RAW_DIR / "个股分析"                          # 路径引用
```

**分析方法**：

```bash
# 1. 统计硬编码的 category 字符串总量（不仅是路径，还有比较、常量）
grep -rn '"个股分析"\|"每日信息汇总"\|"记忆系统"' src/ --include='*.py' | \
  grep -v '\.pyc' | grep -v '__pycache__' | wc -l

# 2. 按上下文分类（常量/比较/路径/注释）
grep -rn '"个股分析"' src/ --include='*.py' | \
  perl -ne 'if(/=.*"个股分析"/){$ctx{constants}++}
            elsif(/==.*"个股分析"/ || /in.*"个股分析"/){$ctx{comparison}++}
            elsif(/\/.*"个股分析"/ || /Path.*"个股分析"/){$ctx{path}++}
            else{$ctx{other}++}
            END{printf "常量:%d 比较:%d 路径:%d 其他:%d\n", 
                $ctx{constants}//0,$ctx{comparison}//0,$ctx{path}//0,$ctx{other}//0}'

# 3. Test fixtures 中的预期路径
grep -rn '"个股分析"' tests/ --include='*.py' | wc -l
```

**为什么不能全局 sed**：同一个中文字符串在代码中扮演多种角色：
- `category == "个股分析"` — 字符串比较，必须精确匹配新值
- `"个股分析" in raw_path.parts` — 路径部件检查，`parts` 返回磁盘上的路径分段
- `stock_dir = compiled / "个股分析"` — Path 拼接，直接影响 mkdir
- docstring/comment 中的"个股分析" — 不应改（纯注释性内容）

**推荐策略**：

1. **A 类（yaml-driven）**：allow-list、category_rules 等从 yaml 读取的动态引用 → 改 yaml 即自动生效
2. **B 类（常量声明）**：顶层 `STOCK_MERGE_CATEGORY = "个股分析"` → 常量值替换
3. **C 类（路径拼接）**：`compiled / "个股分析"` → 路径字符串替换
4. **D 类（内联比较）**：`if category == "个股分析"` → 比较字面量替换（最好也改用常量以避免重复）
5. **E 类（路径 parts 检查）**：`"个股分析" in raw_path.parts` → 路径字符串替换
6. **F 类（test fixtures）**：测试中的预期路径字面量 → 替换

**建议在 Phase 2（映射规则设计）时就做好分类统计**，以便按优先级分批次替换。macwiki 实战中，**40 个 Python 文件有 277 处硬编码中文目录名引用**，其中 ~200 处在编译主路径（编译器、分类器、普通化器），~60 处在 test fixtures — 处理耗时约 60 分钟，是整场迁移最耗时的阶段。详见 `references/macwiki-english-migration-2026-07-05.md`。

#### 3c: 其他引用源

- **g brain 索引**：如果使用 gbrain，rename 后需要重建嵌入索引
- **Git 历史**：批量 rename 会断裂 `git blame` 连续性（需 `--follow` 追踪）
- **外部脚本/配置**：硬编码文件路径的 cron 任务、shell 脚本
- **符号链接**：如果有 symlink 指向被迁移路径

### Phase 4: 分批执行计划

按以下维度切分批次：

1. **风险等级**：低风险（目录 rename）→ 中风险（少量文件 rename）→ 高风险（大量文件 rename）
2. **依赖关系**：先替换引用，再重命名文件
3. **验证节点**：每批完成后做完整性检查和功能验证

#### 推荐执行顺序

```
Phase 4a — 备份（必须）
├── 备份 macraw: cp -a src dst.bak.$(date +%Y%m%d_%H%M%S)
└── 备份引用目录: cp -a linked_docs linked_docs.bak.$(date +%Y%m%d_%H%M%S)

Phase 4b — 引用替换（先改引用，后改文件名）
├── 生成映射表（脚本输出 old_path|new_path）
└── 对引用目录做全量 sed 替换

Phase 4c — 目录重命名（低风险先验证）
├── 依赖关系最少的目录先做
└── 每批做完验证路径可达

Phase 4d — 文件重命名（按模式分批次）
├── 模式 A (大批量，高确定性) → 脚本批量
├── 模式 B (股票代码保唯一) → 脚本批量
└── 模式 F (自由命名，需人工校对) → 逐条或小批量

Phase 4e — 验证
├── 文件数不变
├── 检查是否仍有中文文件名残留
├── 检查引用是否全部更新
├── 随机抽样验证内容完整性
└── 触发索引重建（如 gbrain reindex）
```

### Phase 5: 回滚方案

#### 回滚方法 A: 全量备份恢复

```bash
# 适合完全回滚
rm -rf <target_dir>
cp -a <target_dir>.bak.20260705_XXXXXX <target_dir>
```

#### 回滚方法 B: 反向映射表

```bash
# 适合部分回滚
# 从正向映射表生成反向映射表
awk -F'|' '{print $2 "|" $1}' mapping.txt > reversed_mapping.txt
# 逐条反向 rename
while IFS='|' read -r new old; do
  mv "$new" "$old"
done < reversed_mapping.txt
```

#### 回滚方法 C: 符号链接过渡

```bash
# 不删除旧文件，创建 symlink 让新路径指向旧路径
# 观察一段时间后再删除旧文件
for old in $(find <target_dir> -name '*.md'); do
  new=$(echo "$old" | sed 's/旧模式/新模式/')
  if [ "$old" != "$new" ] && [ ! -e "$new" ]; then
    ln -s "$old" "$new"
  fi
done
```

**推荐策略**：方法 A（全量备份）+ 方法 B（反向映射做精确回滚）

## 验证清单

在每个 Phase 之后执行：

```bash
# 1. 文件总数不变
[ $(find $TARGET_DIR -type f | wc -l) -eq $PRE_MIGRATION_COUNT ] || echo "COUNT MISMATCH"

# 2. 无中文文件名残留（可选目标）
[ $(find $TARGET_DIR -type f | perl -ne 'print if /[^\x00-\x7F]/' | wc -l) -eq 0 ] || echo "CJK REMAIN"

# 3. 引用目录中无断裂引用（含旧路径的 wikilink）
grep -ro '\[\[[^\]]*\]\]' $LINKED_DIR/ | perl -ne 'print if /[\x{4e00}-\x{9fff}]/' | wc -l

# 4. 抽样 20 个文件用 sha256sum 对比备份前后内容是否一致
# 5. 业务侧验证（如 gbrain doctor）

# 6. git log --follow 验证是否可追溯
```

## 风险清单

| # | 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|---|
| R1 | **文件名冲突**（多个文件映射到同一新名） | 中 | 高 | 验证映射表的唯一性；对模式 A 保留 ID 后缀保证唯一 |
| R2 | **引用替换遗漏** | 中 | 高 | 全量 grep 验证；先替换再 rename |
| R3 | **macOS APFS case-insensitive** | 低 | 中 | 确保新名大小写一致，避免同名大小写覆盖 |
| R4 | **pinyin 歧义**（多音字） | 中 | 中 | 建立异常映射表；保留股票代码/ID 保证可恢复 |
| R5 | **并发写入**（迁移过程中有爬虫/cron 写入） | 低 | 中 | 迁移前暂停写入服务 |
| R6 | **Git 历史断裂** | 高 | 高 | rename 前先 commit snapshot；之后 `git log --follow` |
| R7 | **索引过期**（gbrain/搜索引擎） | 高 | 中 | 迁移后重建索引 |

## Pitfalls

1. **不要一次性 mv 所有文件**：35K 文件的 `mv *` 可能在 macOS 上遇到 `Argument list too long`。用 `find ... -exec mv` 或分批。
2. **不要边 rename 边查引用**：旧文件被 rename 后，引用文件中的链接就彻底断了。先替换引用再 rename。
3. **不要跳过备份**：36K 文件的 rename 没有 undo 命令。至少保留一个全量备份。
4. **不要同时做多个目录**：测试流程在小目录（ai/ 板块 ~600 文件）验证，通过后再动金融数据（36K 文件）。
5. **macOS `sed -i ''` 在替换含中文的 wikilink 时要指定 `LC_ALL=C`**：macOS sed 对 UTF-8 多字节字符的 `.` 匹配处理与 GNU sed 不同。用 `LC_ALL=C sed -i '' 's/.../.../g'` 或改用 `perl -pi -e '...'`。
6. **避开业务高峰期执行**：迁移需要暂停写入，选择低活跃时段（如周末凌晨）执行。
7. **验证上游 vault（如 raw→compiled）独立核实，不信任 subagent 的"0 个问题"报告**：2026-07-05 实战中，macraw 迁移后，subagent 报告"macwiki 0 个中文 wikilink，无需替换"。但独立检查发现：macwiki 仍有 **34 个中文目录名 + 3,705 个中文文件名 + 9,852 个中文 wikilink**。subagent 可能只检查了 wikilink 格式而漏掉了目录名和文件名本身。正确做法：subagent 报告后，大象独立验证至少 2 项：文件名/目录名 grepping + 引用目录全量 wikilink 扫描。
8. **dual-vault 迁移：raw vault 改名 ≠ compiled vault 自动同步**：当系统有 raw（原始素材）和 compiled（编译成品）两个并行 vault 时，只迁 raw 不动 compiled 会导致两者不同步。compiled vault 的目录名/文件名是独立的编译产物，不会因 raw 的 rename 而自动更新。迁移完 raw 后，compiled vault 需要重新编译（从新 raw 路径生成）或独立手动迁移（同样做 rename + 引用替换）。2026-07-05 实战：macraw 全部迁移为英文 slug 后，macwiki 仍然 100% 中文目录名/文件名。详见 `references/dual-vault-migration-sync-2026-07-05.md`。
9. **不要遗漏代码中的硬编码 category 字符串**：目录名迁移 → wikilink 替换 → 路径替换，这三步容易覆盖几乎所有引用面。但当目录名被用作**业务分类标识**（如"个股分析"、"每日信息汇总"、"记忆系统"）时，它们会在 Python/JS 代码中以常量、字符串比较、路径拼接等多种形式硬编码出现。全局 sed 不可行（同一字符串在不同语境下扮演不同角色）。必须在 Phase 2 映射规则设计时就分类统计代码引用，按 A→F 类优先级分批次逐个文件处理。macwiki 实战中 40 个 Python 文件的 277 处引用花了 ~60 分钟处理 — 是整场迁移最耗时的阶段。详见 `references/macwiki-english-migration-2026-07-05.md`。

## 参考案例

- **macraw 中文文件名迁移** (~37K 文件, 165 MB)：见 `content-to-wiki` skill 的 `references/macraw-filename-conventions.md`（文件名模式速查）和 `~/.hermes/plans/macraw-slug-migration-plan.md`（完整方案）。本 skill 的方法论即从该案例萃取。
- **macwiki 中文目录名→英文迁移**（32 目录, 3,805 文件, 277 处代码引用）：见 `references/macwiki-english-migration-2026-07-05.md`。该案例展示了当目录名同时是业务分类标识时，硬编码代码字符串引用的处理量会超过目录迁移本身 — 是 dual-vault 迁移的 compiled vault 侧完整记录。
