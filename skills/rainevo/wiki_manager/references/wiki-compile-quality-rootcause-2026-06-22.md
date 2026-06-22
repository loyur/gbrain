# 个股 Wiki 编译质量根因分析（2026-06-22）

## 问题规模
- 3300 个个股 compiled 文件，其中 2921 个 AUTO-GENERATED（WIKI-MANAGER），379 个手写
- 用户翻阅发现大量质量问题

## 灌水类型
1. cross_references.same_sector 混入完全无关股票（平安银行 wiki 混入泸州老窖、五粮液）
2. 时间线混入无关事件（次新股 IPO、地缘政治分析）
3. "冲突与待核实"章节灌入其他公司完整招股书/分析
4. Manual Notes "素材不足"占位符重复 3-6 次
5. 产业链全行业分析大量灌入（光通信、6G、算力网）
6. 错误板块交叉链接（平安银行被标为"化学制品"、"新能源板块"）

## 根因定位

### 根因 A：Quality Gate 默认 shadow 模式
- **文件**：`compile_config.py:123`
- **代码**：`quality_gate_mode: str = "shadow"`
- **机制**：shadow 模式下 quality gate 只记日志不阻断。即使检测到 `cross_stock_pollution: confirmed`、`too_much_raw_copy`、`wrong_stock_target` 等，编译结果仍直接写入
- **证据**：`batch.py:443-449` 和 `stock_merge.py:1686-1726` — shadow 模式打印 `SHADOW FAIL` 后返回 gate_result（非 `_blocked`），调用方继续写入
- **结论**：Quality gate 的 10 个 blocking codes 在 2921 个编译期间从未真正阻断过任何写入

### 根因 B：Raw 归组不验证内容一致性
- **文件**：`stock_merge.py:1186-1227` — `_process_stock_raw_group()`
- **机制**：`_stock_identity_from_raw_content()` 的 P0 级别匹配只看文件名中的显式代码（如 `sz000001-平安银行.md`），不验证正文是否关于该股票
- **案例**：`sz000001-平安银行.md` 正文是"天海电子 IPO 招股书"和"维通利 IPO 分析"，被归入平安银行的 raw 组
- **缺失**：无 body 内容一致性校验步骤

### 根因 C：反向板块链接无验证
- **文件**：`stock_merge.py:430-445` — `_related_sector_pages()`
- **机制**：遍历所有 compiled 页检查 frontmatter `related_stocks` 是否包含目标 code。概念页（如化学制品.md）的 `related_stocks` 可能被错误标记
- **叠加**：概念页 `related_stocks` 数据污染来自 `_stock_identities_from_raw_content()` 的 body matching 或 LLM 幻觉

## 修复方案（commit 8eb42f63）

### Fix 1（P0）：Quality Gate 切 hard
- `compile_config.py:123`: `quality_gate_mode: str = "hard"`

### Fix 2+4（P0+P1）：Raw 归组内容一致性校验
- `stock_merge.py:1212-1241`: 新增校验循环
- 构建 check_tokens = {code, code_prefix, name}
- 检查 body_has_token（body 中含任一 token）
- 检查 fm_has_target（frontmatter related_stocks 含目标 code）
- source-summary 类型豁免
- 不满足则 skip + 日志

### Fix 3（P0）：反向板块链接验证
- `stock_merge.py:443-462`: 验证 sector_page 的 provenance
- 只信任 `compile_stock_merge` in workflow / `wiki_manager` in generated_by / `final_compile == "llm"`

### Fix 5（P1）：消除重复占位
- `normalizers.py:832-839`: 合并为单个"## 待补充章节"

### Fix 6（P2）：Prompt 注入目标股票信息
- `normalizers.py:242-248`: 编译约束段注入 code/name

### 额外修复（commit 371159d0）
- `normalizers.py:1379`: `"pending"` → `("pending", FINANCE_PENDING_CATEGORY)`

## 模型路由架构

### Fallback Chain（`llm_config.py:542-546`）
```
_FALLBACK_CHAIN = [
    _DEFAULT_MODEL,           # xunfei/astron-code-latest
    _ZAI_GLM47_MODEL,        # zai/glm-4.7
    _DEEPSEEK_FALLBACK_MODEL, # deepseek/deepseek-v4-flash
]
```

### 路由控制
- `WIKI_COMPILE_MODEL_CHAIN` 环境变量覆盖默认 chain（逗号分隔）
- `call_with_fallback()` 通过 `get_llm_route_chain(route)` 获取

### 3-Tier 路由（主公 2026-06-22）
| Tier | 模型 | 环境变量 |
|------|------|----------|
| 简单 | xunfei | `WIKI_COMPILE_MODEL_CHAIN="xunfei/astron-code-latest"` |
| 中等 | glm-4.7 | `WIKI_COMPILE_MODEL_CHAIN="zai/glm-4.7"` |
| 困难 | deepseek | `WIKI_COMPILE_MODEL_CHAIN="deepseek/deepseek-v4-flash"` |

## Compile 命令行为限制

### 全量扫描瓶颈
- `compile --domain finance` 扫描全部 raw（finance 域 16503 个）
- `_source_needs_compile()` 逐个解析 frontmatter + 分类
- 仅扫描阶段 ~7 分钟，`--limit` 是后截断不跳过扫描
- compiled_state 覆盖率 < 20%（946/2921）

### 无法定向编译
- 无 `--target-stock` 选项
- `_process_stock_raw_group()` 需要 14 个 required params（含 4 个 callable）
- Raw→Compiled 映射非 1:1（个股分析/ 和 stock/ 两个 raw 目录都指向同一 compiled）

### 重编译 workaround
1. 删除 compiled 文件 → 全量 compile
2. 删除 compiled_state → force mtime fallback
3. 写 wrapper 直接调用底层函数（理想但复杂）

## 文件分布
- AUTO-GENERATED 个股大小分布：946 个 <10K / 1661 个 10-50K / 197 个 >50K
- Raw 目录：个股分析/（3627 文件）+ stock/（1899 子目录）
- compiled_state：`memory/.state/compiled_state_finance.json`（358K，946 条记录）
