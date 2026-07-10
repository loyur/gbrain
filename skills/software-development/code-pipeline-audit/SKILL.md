---
name: code-pipeline-audit
description: >-
  Systematic code pipeline audit: trace every code path through a pipeline
  to verify a specific invariant, with per-path compliance status, evidence
  (line numbers + code snippets), risk assessment, and actionable fix recommendations.
  Suitable for compiling pipelines, data processing chains, LLM call sites,
  or any multi-stage transformation pipeline.
triggers:
  - pipeline audit
  - 编译管道审计
  - 管道审查
  - invariant audit
  - invariant verification
  - 先读再编译
  - trace all code paths
  - audit LLM call sites
  - 审计 LLM 调用点
  - 全量编译路径审计
  - verify invariant
  - 序列化循环
  - dump load cycle
  - YAML 反斜杠爆炸
  - 反斜杠膨胀
  - 循环膨胀测试
tags:
  - audit
  - pipeline
  - code-review
  - verification
  - invariant
related_skills:
  - systematic-debugging
  - code-intelligence
  - requesting-code-review
---

# Code Pipeline Audit — 代码管道审计方法学

> 系统性地跟踪管道中的所有代码路径，验证特定不变量，输出按路径分列的合规报告。

## 触发场景

- 用户要求审查编译/处理管道的所有路径
- 需要验证某个不变量（"先读再编译"、"永不覆盖"、"始终检查权限"）是否在所有路径中成立
- 发生了数据丢失/覆盖事故，需要审计根因是否在其他路径也存在
- 需要对多个 LLM 调用点做统一的输入验证检查

## 核心方法论

### Step 1: 梳理所有入口和路径

找到管道的所有入口点，建立路径清单。每条路径记录：

| 路径 | 入口函数 | 文件 | 行范围 | 描述 |
|---|---|---|---|---|
| A. 单文件编译 | `_process_raw_file` | `batch.py` | 600→1145 | 单 raw → 单 compiled |

**方法：**
- 搜索 `def` 函数定义找到入口（`def action_compile`, `def rewrite`, `def process_` 等）
- 从 CLI action 注册或上层调度器开始，向下追踪所有分支
- 注意：一些路径是"子路径"（在主干函数内部通过 `if/else` 分支），需要在路径清单中标注

### Step 2: 对每条路径检查不变量

对于每条路径，问以下问题：

1. **是否读取了现有状态？**
   - 是否在 LLM/核心逻辑调用前读取了"现有内容"（文件 I/O）
   - 第几行读取的？（粘贴代码片段）

2. **读到的内容是否传递给了 LLM？**
   - 检查调用链：读到的变量 → 是否拼入 prompt？是否作为参数传入？
   - 特别警惕：读完后是否被"摘要化"（只取了片段而非全文）
   - 是否因为某个条件分支没有执行而丢失了内容传递？

3. **是否有条件分支跳过？**
   - 是否有 `if/else` 分支导致某个路径不读取/不传递现有内容？
   - 是否有异常 `except` 分支跳过了关键逻辑？

4. **写入前是否有保护？**
   - 空 body 是否被允许写入覆盖非空文件？
   - 写入 gate 是否校验内容完整性？

### Step 3: 审查 LLM 调用点

列出所有调用 LLM 的函数，检查：

| 函数 | 文件:行 | 用途 | 是否有 existing_body | 状态 |
|---|---|---|---|---|
| `llm_incremental_merge` | `llm_stages.py:536` | 增量合并 | ✅ 参数直接传入 | ✅ |

- 对于"路由/分类"类 LLM 调用（不涉及正文编译），标注 N/A
- 对于"编译/合并/生成"类 LLM 调用，必须验证现有内容是否传入

### Step 4: 审查写入逻辑

- 检查写入 gate 函数（如 `enforce_compiled_size`、`size_gate` 等）
- 确认写入前是否保护非空文件不被空/无效内容覆盖
- 检查写入链路中是否有"读 → 转换 → 写"过程中的静默丢失可能

### Step 5（针对编译管道）：序列化循环审计（dump→load→dump 循环分析）

> 当编译管道涉及 写文件 → 读文件 → 再写文件 的循环（如增量编译、cross-ref 写回 → 下次编译读取），需要检查中间的序列化/反序列化是否保真。

对于有循环写入的管道，额外检查：

**5a. 识别循环路径**

编译后的文件被写回，下次编译时读取：`dump(fm) → 磁盘 → load(fm) → merge(fm') → dump(fm') → ...`

标记所有涉及此循环的路径。典型场景：
- `crossrefs.py` 写入 cross_references 到 frontmatter → 下次 multi_target 编译读取 existing_fm → 合并 → 再次 dump

**5b. 对每条循环路径执行以下检查：**

| 检查项 | 方法 | 典型陷阱 |
|--------|------|---------|
| dump 格式 vs load 格式 | 确认 dump 格式是 YAML/JSON/code，load 用的是同一格式的解析器 | 用 YAML flow-style dump，但 load 后嵌套 dict 变成了 string |
| 类型保真 | 运行 `dump → load → type(loaded[key]) == type(original[key])` 测试 | 嵌套 dict 被 flow-YAML 序列化为 string，反序列化后变成 string 而非 dict |
| 引号/转义稳定性 | 运行 N 轮 `dump → load → dump`，确认长度不增长 | YAML flow-style 对含引号/特殊字符的 string 内引号加反斜杠，反序列化后 string 带 `\`，下次 dump 再加一层 |
| 体积阈值 | 设定合理上限，超限触发警告/拒绝写入 | 大文件从 10KB 增长到 4GB 而无声 |

**5c. 执行循环膨胀测试**

```python
# 构造典型 frontmatter（含嵌套 dict）
fm = {
    'cross_references': {
        'same_sector': ['A', 'B'],
        'same_theme': ['X', 'Y'],
    }
}
body = '正文内容'

sizes = []
for i in range(10):
    content = dump_markdown(fm, body)
    sizes.append(len(content))
    fm, body = load_markdown(Path(tempfile_path))

# 断言：所有轮次大小一致
assert max(sizes) - min(sizes) < 100, f"不稳定！大小序列: {sizes}"
```

**5d. 修复模式（三种选择）**

| 方案 | 描述 | 适用场景 |
|------|------|---------|
| A — 排除字段 | 编译合并前从 existing_fm 剥离特定字段（这些字段由其他模块维护，不应回流入编译循环） | 如 cross_references 由 crossrefs.py 管理 |
| B — 改用 block YAML | 对嵌套 dict 用 block 格式（每个 key-value 独立一行）而非 flow 格式（`{k: v}` inline），避免引号转义 | 通用方案，适用于所有嵌套 dict 序列化 |
| C — 过滤 + 双重防护 | 在 dump 前清洗 + 在 load 后修复，双重保障 | 高后果管道 |

### Step 6: 输出审计报告

每一条路径给出：
- **状态标记**：✅ 合规 / ❌ 不合规 / ⚠️ 存在风险 / N/A 不适用
- **代码证据**：关键行号的代码片段（粘贴实际代码，标注行号）
- **原因**：为什么合规/不合规
- **修复方案**（如果不合规）：具体的代码修改建议

风险分级：
- 🔴 **高风险**：与已知事故同类型，数据可能/已被覆盖
- 🟡 **中风险**：边界条件未覆盖，但当前数据可能安全
- 🟢 **低风险**：异常路径有防御，但可进一步加固

## 输出模板

```
# xxx编译管道审计报告

## 1. 编译路径总览

| 路径 | 入口函数 | 文件 | 行 | 描述 |
|---|---|---|---|---|

## 2. 每条路径的合规状态

### 路径 A：xxx ✅(或❌)

**代码路径：** `file.py:行`

```python
# 关键代码
```

**状态：** ✅/❌/⚠️。原因...

## 3. LLM 调用点清单

| 函数 | 位置 | 用途 | 是否有 existing_body | 合规 |
|---|---|---|---|---|

## 4. 写入逻辑审查

**状态：** ✅/❌。说明...

## 5. 风险汇总

### 🔴 高风险
### 🟡 中风险
### 🟢 低风险
```

## 陷阱与注意事项

1. **不要在单次调用中读完所有文件再一并分析。** 按路径逐个检查，每个路径完成后再进入下一个。可以并行读取不依赖的前置信息。
2. **特别警惕"摘要化"注入：** 有些路径虽然读取了 existing body，但在传递给 LLM 时只提取了摘要/前 N 字符/或写了"无现有内容"的占位符——这相当于没有传递。
3. **`_build_unified_prompt` 的 `existing_body=` 参数是布尔条件开关：** 这个参数不仅用于字符串拼接，还控制是否注入"增量更新模式"指令（第 418 行）。不传参 = LLM 不会收到"先读再编译"指示。
4. **异常分支通常不写文件，但会丢失读取的内容：** `except Exception` 分支通常 return error dict，不会执行写入。但如果异常发生在读取之后、写入之前，且异常不影响继续执行（`except: pass`），则读到的内容会被丢弃。
5. **`merged_body` vs `existing_body` 的区别：** 很多路径构建了一个 `merged_body`（raw 内容 + 一些已有信息），然后传给 `_build_unified_prompt`。但这不等于传了 `existing_body=` 参数——它们是两个不同的输入通道。`merged_body` 提供 raw 来源，`existing_body` 触发增量编译规则。
6. **注意 `stock_merge` 和 `recompile` 路径的特殊性：** 它们通常处理多个 raw 文件的合并，可能认为"全量从 raw 重建"是正确的行为。需要确认用户意图——如果意图是全量重建，则不应报告为违规。

7. **YAML flow-style 序列化嵌套 dict 是反斜杠爆炸的温床：** `_dump_yaml_item` 对 dict 值调用 `_yaml_dump_flow`（ruamel.yaml flow YAML），写入时为 `{key: [val1, val2]}`。下次 `yaml.safe_load` 解析后，嵌套 dict 可能变成 string 而非 dict（取决于解析器行为）。再序列化时，string 内的引号被转义加反斜杠。**每轮 dump→load→dump 循环加一层反斜杠，指数级膨胀。** 解决方案：对嵌套 dict 使用 block YAML（`_yaml_dump_block`）。
8. **循环膨胀测试必须用真实数据结构：** 不要用简单的 `{a: 1}` 测试。构造包含嵌套 dict + list[str] + 含中文/ASCII 引号的值进行多轮测试。5 轮以内应完全稳定。
