# macOS 大小写路径审计工作流

## 背景

macOS APFS 默认 case-insensitive，意味着 `AI技术与模型` 和 `ai技术与模型` 指向**同一个 inode**。但 Hermes 技能文档中的路径引用（`ai/AI技术与模型/` vs `ai/ai技术与模型/`）是纯文本字符串——不跟着 inode 走。不一致的引用会导致：
- 新 agent 按小写路径生成 wikilink，指向实际不存在的 slug
- 跨平台（Linux）克隆时断裂
- 搜索/路由逻辑的分歧

## 审计步骤

### Phase 1: 确认物理目录状态

```bash
# 用 -iname 扫出所有变体
find <wiki_root> -maxdepth 3 -type d -iname '*技术与模型*'

# 用 ls -di 对比 inode（APFS case-insensitive 下同一 inode = 同一目录）
ls -di "<wiki_root>/ai/AI技术与模型"
ls -di "<wiki_root>/ai/ai技术与模型"
```

典型结果：
```
26111875 <wiki_root>/ai/AI技术与模型
26111875 <wiki_root>/ai/ai技术与模型    # 同 inode → 物理上只有一个目录
```

### Phase 2: 扫描 wikilink 引用

```bash
# 搜索 [[...]] 格式的 wikilink（大小写敏感）
grep -rn '\[\[AI技术与模型' <wiki_root>/   # 大写
grep -rn '\[\[ai技术与模型' <wiki_root>/   # 小写
```

当 wikilink = 0 时跳过，无需修改 wiki 页面内容。

### Phase 3: 扫描纯文本路径引用

纯文本路径引用存在于 **Hermes skill 文件**（skills/ 下）、**prompt 文件**、**reference 文件**中，不一定是 wikilink 格式。

```bash
# 在 skills/ 目录下搜索路径引用（大小写敏感模式）
grep -rn 'ai/ai技术与模型/' ~/.hermes/skills/
grep -rn 'ai/AI技术与模型/' ~/.hermes/skills/   # 确认正确引用
```

**关键区别**：
- wikilink 引用 → 在 `.md` 正文中，影响 wiki 渲染和导航
- 纯文本路径引用 → 在 skill 文档中，影响 agent 的知识和路由

### Phase 4: 修复（patch）

用 `patch` 工具逐个替换，每次只改一个文件，验证唯一性后提交：

```bash
# 对每个文件执行 find-and-replace
# old: ai/ai技术与模型/
# new: ai/AI技术与模型/
```

**不要用 `sed -i` 全局替换**——可能误伤不相关的路径。

## 常见变体

| 目录 | 常见错误拼法 | 正确拼法 |
|------|-------------|---------|
| AI技术与模型 | `ai/ai技术与模型/` | `ai/AI技术与模型/` |
| AI算力 | `ai/ai算力/` | `ai/AI算力/` |
| 个股分析 | `finance/gegu/` | `finance/个股分析/` |

## 缘起

2026-07-05 P0-wiki-03 排障中发现 5 个 skill 文件使用了小写 `ai/ai技术与模型/`，但物理目录只存在大写 `AI技术与模型/`。macOS 不报错但 Linux 会断裂。修复了 5 个文件中的引用。
