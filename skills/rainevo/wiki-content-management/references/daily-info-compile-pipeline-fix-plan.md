# daily_info_compile 管线 3 个修复方案

> 研究时间：2026-07-04 | 研究角色：朱雀 | 已验证：源码确认

---

## 方案 1: 内容污染修复（P0）

### 根因

`preserve_append_sections()`（`daily_info_compile.py:261-328`）在每次编译后，从**已存在的页面**提取两段内容追加到新编译结果：

1. **PRESERVED_APPEND_HEADINGS（`当日编译记录`）**：通过 `_extract_h2_section()` 提取追加
2. **AUTO-END 后保留内容**：提取 `<!-- AUTO-GENERATED:WIKI-MANAGER END -->` 之后的全部文本

**污染螺旋机制**：AUTO-END 逻辑（第 312-324 行）会将上一轮 END marker 之后的内容追加到新页面末尾。下一轮编译时，这些内容成为 `existing` 页面的一部分，又被 END-after 逻辑重新提取——形成自增螺旋。

**额外问题**：`_contains_pollution()` 只检查 pytest/tmp 污染路径，不检查 `板块归类`、`免责声明` 等被 SYSTEM_PROMPT 禁止的章节标题。

### 建议改动

**文件**: `skills/rainevo/wiki_manager/daily_info_compile.py`

1. **添加禁止章节列表**（行 205 附近）
2. **在 `preserve_append_sections()` 的 preserved 写入前添加 forbidden-section 过滤**
3. **在 AUTO-END after_end 逻辑中插入同样的过滤**

### 风险

- 需在 cron 部署前手动清理已污染的 `.md` 文件
- `板块归类` 章节可能含有用正文 → 扫描评估影响范围

---

## 方案 2: `_run_structure_audit` 重新定位（P0）

### 根因（朱雀验证纠正）

`_run_structure_audit()` 定义于 `daily_info_compile.py:1278`。**它不是完全死代码**——在 `daily_info_daily_cron.py:396-397` 被调用，但跑在 **post-write** 阶段（文件已写入后才审计），且结果仅 informational-only（`daily_info_daily_cron.py:421-427` 明确 `not blocking — delivery continues`）。

**真正的流程问题**：

```
main_batched (daily_info_compile.py)
  → compile_shard (LLM) → reduce_source_batch → reduce_final_batches (LLM)
  → preserve_append_sections() (纯 Python 追加)
  → atomic_write_text() (写文件完成)
  [控制权回到 daily_info_daily_cron.py]
  → _run_structure_audit() (读已写入的文件做审计，但为时已晚)
```

### 建议改动

#### 方案 A（推荐）：将 `_run_structure_audit()` 移到 `main_batched()` 内部、`atomic_write_text()` 之前

在 `daily_info_compile.py:1017` 和 `1039` 之间插入审计调用，阻断写入前的污染内容。

**风险**：
- 增加编译延迟（每次多一次 LLM 调用，~10-30 秒）
- 需配置 graceful degradation：API 异常时不阻断，只打日志

#### 方案 B（最小改动）：在 `preserve_append_sections()` 中增强过滤

同方案 1，不引入额外 LLM 调用。

---

## 方案 3: Hardcoded SYSTEM_PROMPT 迁移到 prompts 目录（P1）

### 根因

`daily_info_compile.py:1063-1142` 定义近 120 行 `SYSTEM_PROMPT` 字符串常量，绕过 overlay 系统。所有 3 个 LLM 调用点（`compile_shard`、`reduce_final_batches`、`compile_with_llm`）都直接引用它。

### 关键发现

`prompts/finance/每日信息汇总.md` **已存在**（24 行），但它定义的是 frontmatter 规范/字段约定，与 SYSTEM_PROMPT 的编译指令不重叠，可以共存。

### 建议改动

1. 新建 `prompts/daily_info_compile/system.md`（复制当前 SYSTEM_PROMPT 内容）
2. 添加 `_load_system_prompt()` 函数（带文件 fallback 到硬编码常量）
3. 替换所有 `system_prompt=SYSTEM_PROMPT` 引用为 `system_prompt=_load_system_prompt()`
4. 保留 `SYSTEM_PROMPT` 常量作为兜底

### 风险

低风险——`_load_system_prompt()` 返回字符串与当前硬编码内容完全相同；文件不存在时自动 fallback。

---

## 执行顺序建议

1. **P0 方案 1（内容污染过滤）→ 先部署**
2. **P0 方案 2A（审计挂入 atomic_write_text 前）→ 次优先级**
3. **P1 方案 3（SYSTEM_PROMPT 迁移）→ 最后**
