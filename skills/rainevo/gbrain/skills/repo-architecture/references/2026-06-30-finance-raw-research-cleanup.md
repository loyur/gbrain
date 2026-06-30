# 2026-06-30: 清理 `finance/raw/` 和 `finance/research/` 违规目录

## 背景

macwiki `finance/` 目录下出现两个不在 index 中的目录：

| 目录 | 时间 | 内容 |
|---|---|---|
| `finance/research/` | 12:37 | `ht-self-evolving-skill-2026-05.md`（华泰自进化研报） |
| `finance/raw/方法论/` | 12:43 | `ht-self-evolving-skill-2026-0527.md`（同一篇研报） |

## 根因链

1. 首次入库错误：subagent 创建了 `finance/research/`（不在 index）
2. 主公纠正后，二次入库到 `finance/raw/方法论/`——但 `raw/` 本身也不在 index
3. repo-architecture skill 之前错误地把 `finance/raw/方法论/` 列为了合规路径（已修正）

## 清理步骤

```bash
cd ~/.hermes/skills/rainevo/memory/macwiki

# 1. 确认两个文件是同一篇研报（内容重复）
diff finance/research/ht-self-evolving-skill-2026-05.md \
     finance/raw/方法论/ht-self-evolving-skill-2026-0527.md

# 2. 移文件到合规目录（finance/方法论/ 已在 index 中）
mv finance/raw/方法论/ht-self-evolving-skill-2026-0527.md \
   finance/方法论/ht-self-evolving-skill-2026-0527.md

# 3. 删除重复文件
rm finance/research/ht-self-evolving-skill-2026-05.md

# 4. 删除空目录（从里到外）
rmdir finance/research/
rmdir finance/raw/方法论/ finance/raw/

# 5. 验证
ls finance/
# → 应不再显示 raw/ 和 research/
```

## 验证结果

```text
finance/ 下已无 raw/ 和 research/
finance/方法论/ht-self-evolving-skill-2026-0527.md 存在（5754 bytes）
```

## 教训（应嵌入 filing 决策流程）

1. **目录存在 ≠ 在 index 中。** 验证目标目录合规的正确方法是查 index（`ls finance/` 对比 index 页），不是查"这个目录在磁盘上是否已存在"。
2. **修正错误时不能只移文件。** 空目录会误导后续 agent 认为该目录是合法的。移动文件后必须 **删除空源目录**。
3. **skill 表不是合规依据。** `repo-architecture` 和 `brain-taxonomist` 的表格是**描述性**的（已存在的结构），不是**规范性**的（合规目录列表）。最终的合规依据是 index 目录结构 + schema pack `path_prefixes`。
4. **清理后检查相关 skill。** 如果有 skill 错误地将违规目录列为了合规路径，必须同步修正。
