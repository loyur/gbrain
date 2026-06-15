# daily_info DeepSeek 兜底审查案例（2026-06-15）

## 案例背景

主公 2026-06-15 指示：**每次 daily_info 编译都让 DeepSeek 模型兜底审查一次**。

本案例详细记录：朱雀出方案、主公选 D、青龙执行、最终落地的完整链路。

## 主公指令链（先朱雀建议后选项）

1. 大象派朱雀研究"DeepSeek 兜底审查"方案（明确只出方案，不执行）
2. 朱雀出方案：推荐选项 D（审查失败阻塞 deliver，本地文件保留）
3. 大象给主公呈现朱雀建议 + 3 个可选策略（A 仅 warning / B auto-repair / **D 阻塞**）
4. **主公选 D**

按主公 2026-06-15 强化偏好"给选项前必先派朱雀给建议" + "朱雀方案默认落地" 边界执行。

## 朱雀方案核心决策点

| 决策点 | 朱雀推荐 | 理由 |
|---|---|---|
| 审查时机 | compile → finality_scan → **DeepSeek audit** → deliver | finality 是确定性本地规则（先快失败），audit 是语义判断（后做兜底） |
| 三窗口覆盖 | morning / midday / evening **全部加** | 每个窗口都可能重新编译并覆盖当日页面 |
| 历史回溯 | 06-10~14 **只读**审查报告 | 不批量修复、不覆盖 |
| 模型 | `deepseek/deepseek-v4-flash` 走 `route="finality"` 路由 | fast + 便宜，够用；pro 留给二期升级 |
| 失败策略 | **D：阻塞 deliver + 本地保留** | 失败还推送 = 审查形同虚设 |
| 与 finality 关系 | **保留** finality_scan，**新增** audit stage | 串行不替换 |
| DeepSeek 角色 | **只审不改**——只输出短 `suggested_fix`，不输出完整正文 | auto-repair 让审查变二次生成，不可控 |
| 失败兜底 | 非 dry-run fail-closed + summary JSON `audit.error` 记录 | 静默比显式失败更危险 |
| 执行角色 | **青龙**（中等复杂度：cron wrapper + LLM gate + summary + 单测 + dry-run 验证） | — |

## 完整方案文档

`/tmp/zhuque_deepseek_audit_plan.md`（728 行 / 30KB）

## 青龙执行结果（commit `a4f6219` 2026-06-15 21:16）

```
fix(wiki): add deepseek fallback audit for daily_info compile
22 files changed, 1279 insertions(+), 93 deletions(-)
```

**核心改动**：

- `daily_info_compile.py` +188 行：
  - 新增 `_run_deepseek_audit(day, compiled_page_text) → dict`
  - 审查 prompt：角色"daily_info 结构审查员"，要求严格 JSON 输出（`{pass, severity, issues, checks, section_headings, suggested_fix}`）
  - timeout 120s + retry 3 次指数退避
  - JSON 解析失败视为 `pass=False, severity=high, issues=["llm_parse_error"]`
- `daily_info_daily_cron.py` +67 行：
  - 在 `_run_finality_scan` 之后调用 audit stage
  - summary JSON 顶层加 `audit_blocked: bool` + `audit: dict`
  - `steps[]` 加 `{name: "deepseek_audit", ...}` 阶段
- `tests/test_daily_info_template.py` +208 行（4 个新测试 + 2 个 sample 页面）

**测试覆盖**（51/51 全 PASS）：

| 测试 | 断言 |
|---|---|
| `test_deepseek_audit_blocks_on_artifact_drift` | 模拟含 ` ``` ` + 板块归类 的产物，mock DeepSeek `pass=False` → `audit_blocked=True` |
| `test_deepseek_audit_passes_on_clean_compile` | 06-07 风格产物，mock `pass=True` → `audit_blocked=False` |
| `test_deepseek_audit_fail_closed_on_api_error` | mock DeepSeek 超时 3 次 → 非 dry-run 模式 `audit_blocked=True` + `audit.error` 有内容 |
| `test_deepseek_audit_dry_run_does_not_block` | dry-run 模式下即使 audit fail 也不阻塞 |

**dry-run 三窗口验证**：

| 窗口 | 结果 |
|---|---|
| morning | ✅ 5 步骤含 `deepseek_audit: ok=True`，`audit_blocked=False` |
| midday | ✅ 5 步骤含 `deepseek_audit: ok=True`，`audit_fields` 全部 11 字段齐全 |
| evening | ✅ 5 步骤含 `deepseek_audit: ok=False`（合理问题：END 后内容），`audit_blocked=False`（dry-run 不阻塞） |

**回溯审查 06-10~14**：

`/tmp/deepseek_audit_history_2026-06-10_to_2026-06-14.md`（5/5 文件已审查）。**不**自动修复，**不**覆盖历史。

**真实发现**：evening dry-run 审计检出 `no_content_after_end_marker: False`（END 后有"当日编译记录"），dry-run 模式正确不阻塞；非 dry-run 模式会阻塞飞书推送。

## 06-15 dry-run midday audit 字段样例

```json
{
  "ok": true,
  "pass": true,
  "severity": "none",
  "issues": [],
  "checks": {
    "has_exactly_10_h2_sections": true,
    "h2_numbering_is_chinese_one_to_ten": true,
    "h2_heading_format_ok": true,
    "forbidden_sections_absent": true,
    "no_code_fence_wrapper": true,
    "frontmatter_tags_clean": true,
    "frontmatter_owner_absent": true,
    "no_content_after_end_marker": true,
    "topic_clustering_financially_coherent": true
  },
  "section_headings": ["## 一、...", ..., "## 十、..."],
  "model": "deepseek/deepseek-v4-flash",
  "retries": 0,
  "error": null
}
```

## 教训 / 复用指南

### class-level 价值

**双 LLM 架构（生成 LLM 写 + 审查 LLM 审）**是对单 LLM 自由发挥风险的工程化防御。任何走 LLM 编译的链路（不仅是 daily_info），如果涉及"模板必须严格"或"结构必须合规"的诉求，都应考虑这套模式。

### 复用时 5 项决策清单

1. **审查 LLM 与生成 LLM 必须不同**（同模型审查同模型没意义）
2. **审查只读不改**（不要 auto-repair；让审查变二次生成不可控）
3. **失败策略：fail-closed**（审查形同虚设 = 失败还推送 = 无意义）
4. **保留原 finality_scan**（确定性本地规则做快失败，LLM audit 做语义判断）
5. **dry-run 模式不阻塞**（dry-run 本来就不发飞书，audit fail 也不影响 dry-run 产出）

### 复用时的扩展方向

- 路由 `route="finality"` 复用 `skills.rainevo.core.llm_config.call_llm` 已注册的 DeepSeek 路由（**不**用 `direct=True`）
- 审查 prompt 模板可参数化（不同 wiki 类别传入不同 `target_template` 描述）
- 跨日 history audit 可挂 cron：每周一审查上周所有日产物，生成结构漂移报告

### 不复用的反例

- LLM 生成本身就是"软"输出（无明确模板要求，如 `text-generation` 自由写作）→ 双 LLM 成本高于收益
- 实时性要求 < 5s 的链路 → DeepSeek audit 120s timeout 不适用
- 已经有强约束的纯本地正则检查 → 加 LLM audit 是 over-engineering
