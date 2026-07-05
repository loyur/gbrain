# wiki_manager 编译管道审计 — 实战参考例

> 2026-07-05 覆盖事故复盘。完整的审计方法论见 SKILL.md。

## 触发场景

批次全量编译覆盖了 127 个 existing compiled 页面。根因：全量编译路径没有把 existing compiled body 传给 LLM。

## 路径清单（7 条）

| 路径 | 入口 | 文件 | 关键行 | 结果 |
|---|---|---|---|---|
| 单文件编译 | `_process_raw_file` | `batch.py` | 828-902 | ✅ |
| 批量编译 | `_process_raw_batch` | `batch.py` | 1236-1303 | ✅ |
| **个股合并编译** | `_process_stock_raw_group` | `stock_merge.py` | 1433-1538 | ❌ |
| **二次编译** | `_compile_target_to_shadow` | `recompile.py` | 70-106 | ❌ |
| 概念编译 | `_append_stock_concept_targets` | `stock_merge.py` | 252-259 | ✅ |
| 质保修复 | `_run_quality_gate` | `batch.py` | 549-554 | ✅ |
| 陈旧标记 | `check_and_mark_stale_provenance` | `indexer.py` | 191-256 | N/A |

## 关键发现

### 已修复路径（单文件编译 `_process_raw_file`）

```python
# batch.py:828-831 — 正确读取
existing_fm = {}
existing_body = ""
if target_path.exists():
    existing_fm, existing_body = load_markdown(target_path)

# batch.py:889-902 — 全量路径注入
if not used_incremental:
    if existing_body:
        body = (
            f"### 已有 compiled 页面内容（必须完整保留...）\n"
            f"{existing_for_prompt}\n\n"
            f"### 新增 raw 素材...\n"
            f"{body}"
        )
    prompt = _build_unified_prompt(..., existing_body=existing_body)
```

### 未修复路径（个股合并 `stock_merge.py`）

```python
# stock_merge.py:1433-1436 — 正确读取 ✅
existing_fm = {}
existing_body = ""
if target_path.exists():
    existing_fm, existing_body = load_markdown(target_path)

# stock_merge.py:1498-1501 — 摘要化陷阱 ⚠️
# 只提取了摘要和关键信息的摘要，不是全文
existing_summary = _norm_extract(existing_body, "摘要", "summary")
existing_key_info = _norm_extract(existing_body, "关键信息", "key_info")
existing_block = "\n\n".join(existing_summary_parts)  # "无现有编译内容。" 当 ≤5 raw 时

# stock_merge.py:1536-1538 — existing_body 未传入 ❌
prompt = _build_unified_prompt(
    config.domain, title, resolved_category, merged_body, raw_sources, manual_notes
    # 缺少 existing_body=existing_body ！
)
```

### 未修复路径（二次编译 `recompile.py`）

```python
# recompile.py:100 — merged_body 只含 raw，不含 existing body ❌
merged_body = "\n\n---\n\n".join(parts)  # 全是 raw 内容

# recompile.py:106 — existing_body 未传入 ❌
prompt = _build_unified_prompt(
    config.domain, title, job.target_category, merged_body, raw_sources, manual_notes
    # 缺少 existing_body=existing_body ！
)
```

## 两类未修复的共有模式

1. **`existing_body` 被读取了但未传给 `_build_unified_prompt`**
2. **`merged_body` 构建只包含 raw 素材，不包含完整的 existing body**
3. **`_build_unified_prompt` 的 `existing_body=` 参数同时控制"增量编译指令"注入** — 不传则 LLM 不会收到"必须保留已有内容"的提示

## 修复方案格式

```python
# 在调用 _build_unified_prompt 时添加参数
prompt = _build_unified_prompt(
    config.domain, title, resolved_category, merged_body, raw_sources, manual_notes,
    existing_body=existing_body,  # 添加这一行
)
# 且在 merged_body 构建时注入 existing body 到 raw 素材的前端
```

## 检查清单（复用点）

- [ ] 所有编译路径都已枚举
- [ ] 每条路径在 LLM 调用前读取了 existing body（`if target_path.exists(): load_markdown(target_path)`）
- [ ] existing body 是**全文**传递给 LLM 的，不是摘要
- [ ] `_build_unified_prompt` 调用传了 `existing_body=` 参数
- [ ] merged_body 构建包含了 existing body（不仅仅是在 prompt 指令中提及）
- [ ] 写入 gate 阻止空 body 覆盖非空文件
