# Wiki 编译写入合规审计方法论

> 2026-07-06 朱雀审查产出，大象整理归档。编译写入铁律已写入 `wiki_manager/SKILL.md` 和 `rules/wiki_compile_policy.md`。

## 审计标准

对每个编译脚本检查三项：
1. **先读已有 compiled**：写入前是否 `read_text()` / `open(path, 'r')` 目标文件
2. **写入方式**：是 AUTO 区域替换（合规）还是 `write_text()` / `open(w)` 直接覆盖（违规）
3. **丢失风险**：已有人工修正 / Manual Notes 是否被丢弃

## 写入模式分类

| 模式 | 特征 | 风险 |
|------|------|------|
| **AUTO 区域替换** | 用 `<!-- AUTO-GENERATED:WIKI-MANAGER START/END -->` 标记，只替换标记间内容 | 🟢 合规 |
| **逐章节追加** | `section_merge.py` 的 `apply_merge_plan()` / `_append_under_section()` | 🟢 合规 |
| **有限保留追加** | `preserve_append_sections()` 只保留特定 heading | 🟡 中（正文仍是全量覆盖） |
| **直接覆盖** | `write_text()` / `open(path, 'w')` 不读已有内容 | 🔴 高 |

## AUTO 区域替换模式（标准实现）

参照 `wiki_manager/compiler.py` 中 `_strip_old_generated()` + `_render_generated()`：

```python
AUTO_START = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->"
AUTO_END   = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"

existing = out_path.read_text(encoding='utf-8') if out_path.exists() else ""
if existing:
    if AUTO_START in existing and AUTO_END in existing:
        pre = existing.split(AUTO_START)[0]
        post = existing.split(AUTO_END)[1]
        new_content = pre + AUTO_START + "\n\n" + result + "\n\n" + AUTO_END + post
    elif AUTO_START in existing:
        pre = existing.split(AUTO_START)[0]
        new_content = pre + AUTO_START + "\n\n" + result + "\n\n" + AUTO_END
    else:
        # 无标记时保留已有内容，末尾追加 AUTO 包裹新内容
        new_content = existing.rstrip() + "\n\n" + AUTO_START + "\n\n" + result + "\n\n" + AUTO_END + "\n"
else:
    new_content = AUTO_START + "\n\n" + result + "\n\n" + AUTO_END + "\n"

out_path.write_text(new_content, encoding='utf-8')
```

## 已知合规状态（2026-07-06 审计）

| 文件 | 状态 |
|------|------|
| `wiki_manager/compiler.py` | 🟢 AUTO 区域替换 |
| `wiki_manager/stock_merge.py` | 🟢 逐章节追加 |
| `wiki_manager/section_merge.py` | 🟢 SectionTree 合并 |
| `scripts/compiled_recompile_full.py` | 🟢 先读再融入追加 |
| `scripts/wiki_compile_router.py` | 🟢 路由层不直接写 |
| `scripts/stock_compiler_v3.py` | 🔴→🟢 已修复（commit 2026-07-06） |
| `scripts/batch_recompile_v3.py` | 🔴→🟢 已修复（commit 2026-07-06） |
| `scripts/daily_info_compile.py` | 🟡 有限保留（日报按日新建，影响有限） |
| `wiki_manager/daily_info_compile.py` | 🟡 同上 |

## 审计快速命令

```bash
# 找出所有直接覆盖 compiled 的可疑写入点
rg "write_text|open\(.+[\"']w[\"']" ~/.hermes/skills/rainevo/ --type py -l
# 检查是否有先读逻辑
rg "read_text|open\(.+[\"']r[\"']" ~/.hermes/skills/rainevo/ --type py -l
```
