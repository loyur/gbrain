# 方案：Wiki 编译完成后自动更新知识库域 index.md 编译摘要

> 创建时间：2026-06-13
> 状态：待评审
> 推荐执行角色：青蛇（青蛇落地，朱雀可选 review）

---

## 1. 现状调研

### 1.1 编译流水线完整流程

编译有 **两条主入口**：

| 入口 | 文件 | 触发方式 | 处理内容 |
|------|------|----------|----------|
| 批量编译 | `compiler.compile_domain()` | cron（玄武） / 手动 | raw → 分类路由 → LLM 编译 → quality gate → 写入 compiled → hot/index 更新 |
| 个股增量合并 | `stock_merge` 模块 | 被 `compile_domain` 内部调度或独立调用 | 个股 raw → 增量合并到 canonical stock 页面 |

**编译完成后已有后置步骤**：
- `compiler.py:L1185` 和 `compiler.py:L1684` — `maybe_update_hot_index_after_compile()` 已在每个编译路径的末尾被调用
- 该函数调用 `update_hot_index.update_domain()` → 更新 `hot.md` + `index.md`
- `_attach_run_report()` 生成 `RunReport` 并保存到 `state/run_reports/{run_id}.json`

**关键拦截点**：`maybe_update_hot_index_after_compile()` 已经是编译完成后的最佳拦截点。它：
1. 已在 `compiler.py` 的两个编译路径末尾被调用（`_compile_domain_with_plan` 和 `compile_domain`）
2. 已包含 dry-run 判断和"有实际变更"判断
3. 已调用 `update_hot_index.update_domain()` 更新 hot.md 和 index.md

### 1.2 各域 index.md 现状

| 域 | 路径 | 存在 | 格式 | 内容 |
|----|------|------|------|------|
| finance | `MacClaw/finance/index.md` | ✅ | frontmatter + 编译板块链接列表 + raw 目录链接 | 13 个子目录，共 ~3905 篇 |
| ai | `MacClaw/ai/index.md` | ✅ | 同上 | 31 个子目录 |
| reading | `MacClaw/reading/index.md` | ✅ | 同上 | 7 个子目录 |
| 全局 | `MacClaw/index.md` | ✅ | 旧格式（vault_index.py 生成），按域 + 分类 + 页面级索引 | 已过时（2026-05-07），引用量级远低于实际 |

**额外 index.md**：
- `finance/compiled/index.md` — 旧格式，板块导航（2026-05-26，已过时）
- `ai/compiled/index.md` — 未查看，结构同上
- 各 `compiled/{子目录}/index.md` — 子目录级索引

**当前 `update_hot_index.py` 的 `generate_index_md()` 生成的 index.md 内容**：纯目录索引（板块名 + 文件数），无编译历史、无当次编译摘要。

### 1.3 RunReport 数据结构（已有可用数据）

```python
@dataclass
class RunReport:
    run_id: str
    domain: str
    started_at: str          # ISO 时间
    finished_at: str         # ISO 时间
    duration_seconds: float
    total_sources: int
    compiled_count: int
    failed_count: int
    skipped_count: int
    fallback_summary: dict   # LLM provider 统计
    quality_summary: dict    # 质量统计（passed/failed/avg_score/failed_files）
    compiled_files: list[str]
    failed_files: list[dict]
```

`RunReport` 已保存到 `~/.hermes/state/run_reports/{run_id}.json`，可被后续步骤读取。

---

## 2. 设计方案

### 2.1 核心思路

**在现有 `update_hot_index.py` 中扩展 `generate_index_md()` 函数**，追加"最近编译记录"章节。不新建独立脚本，不新增 cron job。

### 2.2 index.md 更新格式设计

在现有板块目录索引之后，追加 `## 📋 最近编译记录` 章节：

```markdown
---
title: "金融 知识库索引"
type: "index"
domain: "finance"
created: "2026-06-13"
updated: "2026-06-13"
status: "published"
generated_by: "wiki_compile"
---
# 金融 知识库索引

## 编译板块

- [[finance/compiled/AI算力/README.md|AI算力]]（208篇）
- [[finance/compiled/个股分析/README.md|个股分析]]（3333篇）
...（保持现有格式不变）

## 原始素材

- [[finance/raw/|金融 raw 目录]]

## 📋 最近编译记录

> 保留最近 N 条编译摘要（默认 N=10），按时间倒序排列

### 2026-06-13 14:32 CST · `run_20260613_143201`

| 指标 | 值 |
|------|------|
| 触发来源 | cron / 手动 / stock_merge |
| 耗时 | 42.3s |
| 新增 | 5 |
| 修改 | 3 |
| 跳过 | 2 |
| 失败 | 0 |
| LLM 成功率 | deepseek: 100% |
| 质量通过率 | 7/8 (87.5%) |

**更新页面**：
- `finance/compiled/AI算力/xxx.md`
- `finance/compiled/个股分析/yyy.md`
- ...

**失败/跳过项**：（仅在有失败/跳过时展示）
- `finance/raw/zzz.md` → 跳过：finance_category_unresolved
- `finance/raw/aaa.md` → 失败：llm_empty_output

---

### 2026-06-13 10:15 CST · `run_20260613_101501`

（同上格式）

...（更早的记录）
```

### 2.3 实现方案选择

| 方案 | 描述 | 优点 | 缺点 |
|------|------|------|------|
| **A. 流水线内嵌（推荐）** | 扩展 `update_hot_index.py` 的 `generate_index_md()` 和 `update_domain()`，在编译后置步骤中自动追加编译摘要 | 已有调用链，零侵入；与 hot.md 更新同步；RunReport 数据已就绪 | 需传入当次编译结果数据 |
| B. 独立后置脚本 | 新脚本读取最新 RunReport 后更新 index.md | 解耦 | 需额外调度；多一步骤；RunReport 写入时序需确保 |
| C. cron 独立调用 | 定时脚本扫描 run_reports 目录 | 完全异步 | 有延迟；可能与编译时间不同步 |

**推荐方案 A**：在 `maybe_update_hot_index_after_compile()` 调用链中扩展。

### 2.4 实现步骤

#### 步骤 1：扩展 `update_hot_index.py`

**修改 `update_domain()` 签名**：
```python
def update_domain(
    domain: str,
    dry_run: bool = False,
    run_report: RunReport | None = None,    # 新增
    compile_trigger: str = "unknown",        # 新增：cron / manual / stock_merge / batch
    compiled_items: list[dict] | None = None, # 新增：当次编译详细结果
) -> int:
```

**修改 `generate_index_md()` 签名**：
```python
def generate_index_md(
    domain: str,
    compiled_stats: dict[str, int],
    recent_reports: list[dict] | None = None,  # 新增：最近 N 条编译摘要
) -> str:
```

**新增辅助函数**：
```python
def _load_recent_reports(domain: str, limit: int = 10) -> list[dict]:
    """从 state/run_reports/ 加载该域最近 N 条 RunReport。"""
    ...

def _format_compile_record(report_data: dict, trigger: str, compiled_items: list[dict] | None) -> str:
    """将单条 RunReport 格式化为 Markdown 摘要段落。"""
    ...

def _classify_items(items: list[dict]) -> dict[str, list[str]]:
    """将 compiled_items 分为 new/modified/skipped/failed 四组。"""
    ...
```

#### 步骤 2：扩展 `maybe_update_hot_index_after_compile()`

在 `compiler.py` 中修改函数签名，将 `run_report`、`compile_trigger` 和 `compiled_items` 传递给 `update_domain()`：

```python
def maybe_update_hot_index_after_compile(
    *,
    domain: str,
    target_root: Path,
    canonical_compiled_dir: Path,
    dry_run: bool,
    compiled_items: list[dict[str, Any]],
    run_report: RunReport | None = None,     # 新增
    compile_trigger: str = "unknown",         # 新增
) -> dict[str, Any] | None:
```

调用 `update_domain()` 时传入：
```python
updated = update_domain(
    domain,
    dry_run=False,
    run_report=run_report,
    compile_trigger=compile_trigger,
    compiled_items=compiled_items,
)
```

#### 步骤 3：在 `compiler.py` 调用点传入 RunReport

`_attach_run_report()` 在 `maybe_update_hot_index_after_compile()` 之后调用（L1200），所以当次 RunReport 在 hot/index 更新时**还未生成**。

**解决方案**：将 `maybe_update_hot_index_after_compile()` 的调用移动到 `_attach_run_report()` 之后，或者先构建 RunReport 对象再同时传给两个函数。

具体实现：

```python
# 在 _compile_domain_with_plan() 中（约 L1184-L1211）：
# 1. 先构建 RunReport（复用 _attach_run_report 的逻辑）
# 2. 调用 maybe_update_hot_index_after_compile()，传入 run_report
# 3. 再 _attach_run_report() 正常保存
```

**替代方案（更简单）**：在 `generate_index_md()` 中，只读取已保存的历史 RunReport（`_load_recent_reports()`），不依赖当次运行实时传入。当次编译的摘要将在**下一次编译**时自动出现在 index.md 中（因为 RunReport 已在 L1200 保存）。但这样会导致当次编译的 index.md 不包含当次摘要。

**推荐采用方案**：将 `maybe_update_hot_index_after_compile()` 移到 `_attach_run_report()` 之后。因为 `_attach_run_report()` 同时返回 `result` dict（不做副作用写入以外的操作），可以先调用它生成报告，再调用 hot/index 更新。

#### 步骤 4：compile_trigger 识别

在各调用入口传入 trigger：

| 调用路径 | trigger 值 | 来源 |
|----------|-----------|------|
| `_compile_domain_with_plan()` | `"batch"` | 默认 |
| `compile_domain()` 传入 `plan_only=True` | 不触发 | - |
| cron 调用（玄武） | `"cron"` | cron prompt 可传参 |
| 手动编译 | `"manual"` | CLI 传参 |
| stock_merge 内部 | `"stock_merge"` | stock_merge 内部标记 |

由于 `maybe_update_hot_index_after_compile` 目前不知道 trigger 来源，需在 compiler.py 的调用链中增加参数传递。**最小化方案**：先在 RunReport 的 `fallback_summary` 中添加 `trigger` 字段，或直接作为参数传递。

#### 步骤 5：macOS provenance 处理

`update_hot_index.py` 已有 `_strip_provenance()` + `_write_with_fallback()` 三级 fallback：

1. `xattr -d com.apple.provenance` 重试 3 次
2. 验证 provenance 已移除
3. tmp + rename 终极 fallback

**index.md 写入已走此路径**，无需额外处理。新增的编译摘要章节写入同一文件，复用现有防护。

#### 步骤 6：compiled_items 分类逻辑

将 `compiled_items` 分为四类：

```python
def _classify_items(items: list[dict]) -> dict[str, list[str]]:
    new = []      # compiled 文件不存在（首次写入）
    modified = [] # compiled 文件已存在（覆盖写入）
    skipped = []  # skipped=True
    failed = []   # 有 error 字段
    for item in items:
        if item.get("error"):
            failed.append(item)
        elif item.get("skipped"):
            skipped.append(item)
        elif item.get("compiled"):
            # 区分 new vs modified 需要检查 compiled 是否已有内容
            # 简化：统一归为 updated
            modified.append(item)
    return {"new": new, "modified": modified, "skipped": skipped, "failed": failed}
```

**注意**：目前 `_process_raw_file` 返回的 item dict 不包含 "is_new" 标记。需要新增此字段或通过 `target_path.exists()` 在处理前判断。建议在 `batch.py:_process_raw_file()` 返回 item 中增加 `"is_new": not target_path.exists()` 字段。

---

## 3. 改动范围

| 文件 | 改动 | 行数估计 |
|------|------|----------|
| `update_hot_index.py` | 扩展 `generate_index_md()`、`update_domain()`；新增 `_load_recent_reports()`、`_format_compile_record()`、`_classify_items()` | +80~100 行 |
| `compiler.py` | 修改 `maybe_update_hot_index_after_compile()` 签名和调用位置；调整 `_compile_domain_with_plan()` 中的调用顺序 | +15~20 行 |
| `batch.py` | `_process_raw_file()` 返回 item 中增加 `"is_new"` 字段 | +2 行 |

**总计**：约 100~120 行新增/修改代码。

---

## 4. 执行计划

| 子任务 | 描述 | 角色 | 难度 | 依赖 |
|--------|------|------|------|------|
| T1 | 扩展 `update_hot_index.py`：新增 `_load_recent_reports()`、`_format_compile_record()`、`_classify_items()` | 青蛇 | 中低 | 无 |
| T2 | 扩展 `generate_index_md()`：在现有板块目录后追加"最近编译记录"章节 | 青蛇 | 低 | T1 |
| T3 | 扩展 `update_domain()` 签名：接收 `run_report`、`compile_trigger`、`compiled_items` | 青蛇 | 低 | T1 |
| T4 | 修改 `compiler.py`：调整 `maybe_update_hot_index_after_compile()` 调用位置和参数传递 | 青蛇 | 中 | T3 |
| T5 | 在 `batch.py:_process_raw_file()` 返回值中增加 `"is_new"` 字段 | 青蛇 | 低 | 无 |
| T6 | 手动测试：编译一个域后检查 index.md 摘要是否正确生成 | 青蛇 | 低 | T1-T5 |

**可并行子任务**：T1/T2/T3 可并行开发；T4 需等 T3；T5 独立可并行。

---

## 5. 风险与注意事项

### 5.1 macOS provenance
已通过 `_write_with_fallback()` 处理，无需额外操作。但需确认 `_load_recent_reports()` 读取 RunReport JSON 文件时不受 provenance 影响（JSON 文件不在 vault 目录内，无此问题）。

### 5.2 index.md 体积控制
保留最近 10 条编译摘要。每条约 20~30 行，总计 ~300 行。加上目录索引 ~30 行，总约 ~330 行，远低于 50KB 上限。如需控制可在超过 N 条时截断。

### 5.3 编译摘要的"新增 vs 修改"区分
当前 `_process_raw_file` 不返回 `is_new` 标记。T5 增加后即可区分。若暂不区分，可将新增+修改合并为"更新"，简化首版实现。

### 5.4 向后兼容
现有 index.md 格式（frontmatter + 板块列表 + raw 链接）完全保留，新增内容追加在末尾。Obsidian 可正常渲染。

### 5.5 首版简化建议
如果希望快速落地，首版可以：
- 不区分新增/修改，统一标为"更新 N 页"
- 不传 `compile_trigger`，从 RunReport.run_id 前缀推断（如 `cron_` 开头为 cron 触发）
- 不传 `compiled_items`，仅展示 RunReport 已有字段（compiled_count/failed_count/skipped_count/compiled_files/failed_files）

这样只需改动 `update_hot_index.py` 一个文件（~50 行），无需改 `compiler.py` 和 `batch.py`。

---

## 6. 推荐实施路径

**分两阶段**：

### 阶段 1（最小可用，青蛇 1~2 小时）
- 仅修改 `update_hot_index.py`
- `_load_recent_reports()` 从磁盘读取最近 10 条 RunReport
- `generate_index_md()` 追加编译记录章节
- `update_domain()` 自动触发（无需改 compiler.py）
- **效果**：index.md 会展示到**上一次**编译的摘要（当次编译的摘要在下一次编译后出现）

### 阶段 2（完整版，青蛇 2~3 小时）
- 修改 `compiler.py` 调用链，将当次 RunReport 传入 `update_domain()`
- 在 `batch.py` 增加 `is_new` 标记
- 传入 `compile_trigger`
- **效果**：当次编译完成后立即展示当次摘要

阶段 1 可独立交付、独立测试，不影响现有功能。
