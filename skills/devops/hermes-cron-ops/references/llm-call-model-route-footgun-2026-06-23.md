# call_llm(model=X, route=Y) 隐性 footgun — zai TimeoutError 误判为"无 fallback"

> 关联：cron `97ed15dc-c3c7-4617-84ed-433c7228e8aa` 每日信息汇总-20:30 2026-06-23 失败案例
> 主仓 commit（青龙落地后）：`fix(daily-info-evening): add deepseek fallback to structure audit + fix wiki path`

## 0. 一句话

`skills/rainevo/core/llm_config.py:652` 的 `chain = [model] if model else get_llm_route_chain(route)` 决定了：**显式 `model=` 参数会完全覆盖 `route=` 派生的 fallback chain**。在 rainevo 模块里看代码"应该走 fallback"前，先 grep 是否硬编码了 `model=`。

## 1. 指纹（看到就触发本 recipe 排查）

| 现象 | 含义 |
|---|---|
| cron fail 日志反复出现 `zai transient error (attempt N/M): TimeoutError` **且** 累计 N×M 远超 `_AUDIT_MAX_RETRIES` | 大概率调用方硬编码了 `model="zai/glm-4.7"`，内层 4× + 外层 3 = 12 次全失败 |
| 文档串（如 "glm-4.7 primary, deepseek fallback"）说应有 fallback | **不能信**——文档和实现是两回事 |
| `chain = ["zai/glm-4.7"]` 单元素 | `call_llm(model="X", route="Y")` 必然 collapse 到单模型 |
| `last_error` 一直是 zai 的错误（如 TimeoutError / 429 / HTTP 5xx），**看不到 deepseek 任何日志** | fallback 根本没启动 |

## 2. 根因（rainevo `llm_config.py:652`）

```python
# skills/rainevo/core/llm_config.py
def call_llm(
    prompt: str,
    system_prompt: str = "",
    max_tokens: int = 2048,
    temperature: float = 0.3,
    model: Optional[str] = None,
    timeout: Optional[int] = None,
    route: Optional[str] = None,
) -> Dict[str, Any]:
    chain = [model] if model else get_llm_route_chain(route)  # ← footgun
    ...
```

**真意**：
- `model` 给了 → chain = `[model]`（**route 完全失效**）
- `model` 没给 → chain = `get_llm_route_chain(route)`（按 route 派生，比如 `finality` 默认是 `[deepseek/deepseek-v4-flash]`）

**最易踩坑场景**：开发者看到 `_run_structure_audit` 里写了 `route="finality"`，以为 route 派生的 deepseek fallback 会生效；又写 `model="zai/glm-4.7"` 显式指定 primary——结果是 **chain 被 collapse 到只有 zai**，route 完全失效。

## 3. 修复模式（三种，按场景选）

### 模式 A — 显式迭代 chain（推荐，用于 audit 类硬要求 primary+fallback 的场景）

适用：primary + 强 fallback 语义（比如审计、强结构化输出）

```python
_AUDIT_FALLBACK_CHAIN = ("zai/glm-4.7", "deepseek/deepseek-v4-flash")

for model in _AUDIT_FALLBACK_CHAIN:
    result = call_llm(
        prompt=..., system_prompt=..., max_tokens=..., temperature=...,
        model=model,            # ← 显式给一个
        route=None,             # ← 关键：显式 model 时别再给 route
        timeout=120,
    )
    if not result.get("ok"):
        print(f"audit: {model} failed ({result.get('error')}); trying next", file=sys.stderr)
        continue
    parsed = _parse_audit_json(result["content"])
    if parsed is not None:
        return {"ok": True, "model": model, ...}
    # JSON 解析失败也算"换下一个模型"
```

**关键**：
- 每个 model 走一次**完整** call（`call_llm` 内部已有 4× retry）
- 不要在 caller 外面再套外层重试（避免 12 次无效 zai）
- `route=None` 必须显式写（防御性，避免后续 caller 改动时 route 误传）

### 模式 B — 让 route 派生 chain（适用：可接受 route 默认值的场景）

适用：希望走 `_FALLBACK_CHAIN` / `get_llm_route_chain(route)` 默认链

```python
result = call_llm(
    prompt=..., system_prompt=...,
    # model 不给
    route="finality",          # ← 让 llm_config 自己派 chain
    timeout=120,
)
```

注意：route=`finality` 的默认 chain 是 `[deepseek/deepseek-v4-flash]`（不是 zai-first！见 `llm_config.py:525-529`）。如果业务希望 zai primary，要走模式 A。

### 模式 C — 改 env 配 chain（适用：全局偏好调整）

```bash
# 在 cron wrapper / 启动脚本里 export
export RAINEVO_FINAL_COMPILE_MODEL_CHAIN="zai/glm-4.7,deepseek/deepseek-v4-flash"
```

适用：所有走 `route="finality"` 的调用点统一改 chain。`llm_config.py:498-500` 读 `WIKI_COMPILE_MODEL_CHAIN` 等 env vars。

## 4. 排查 5 步（看到 zai 反复 TimeoutError 时跑一遍）

```bash
# 1. 锁定失败调用方
grep -rn "zai transient error\|zai/glm-4.7 failed" ~/.hermes/logs/cron/ | tail -20

# 2. 找到 wrapper 调用的 Python 脚本（从 wrapper log 反推）
grep -rn 'python.*scripts/' ~/.hermes/scripts/cron/no_agent/ | head

# 3. 搜硬编码 model= 的调用点
grep -rn 'call_llm.*model=' ~/.hermes/skills/ | grep -v 'def call_llm'

# 4. 检查 docstring 和实际实现是否一致
# 比如 grep "_run_structure_audit\|fallback" 看承诺
grep -rn "fallback" ~/.hermes/skills/rainevo/wiki_manager/ | head

# 5. 验证 chain 实际是什么
python3 -c "from skills.rainevo.core.llm_config import call_llm; \
  import inspect; src=inspect.getsource(call_llm); print(src[:500])"
# 看是不是 'chain = [model] if model else get_llm_route_chain(route)'
```

## 5. 真实案例对照（2026-06-23 20:30 evening cron）

| 项 | 实际值 |
|---|---|
| Job ID | `97ed15dc-c3c7-4617-84ed-433c7228e8aa` |
| 失败步骤 | `deepseek_audit` (rc=1) + `important_report` (rc=1) |
| 失败根因 1 | `_run_structure_audit` (daily_info_compile.py:1245) 显式 `model="zai/glm-4.7"` → chain collapse，zai 12 次全 TimeoutError |
| 失败根因 2 | `daily_info_important_report.py:33-42` `DAILY_INFO_WIKI_DIR` 路径多 `/compiled/`，该目录不存在 |
| 修复 commit | `fix(daily-info-evening): add deepseek fallback to structure audit + fix wiki path` |
| 修复模式 | 模式 A（audit 显式 chain）+ 直接改路径（重要报告） |
| 验证方式 | dry-run 跑全 evening cron 看 6 步全 ✅；单独跑 important_report rc=0 |

**关键教训**：
- docstring 写"glm-4.7 primary, deepseek fallback"≠ 实现有 fallback
- 修复时**只改 chain iteration**，**不要**改 `get_llm_route_chain` 默认值（影响其他调用点）
- 重要：写 fix brief 时，命令"git status"先确认只改目标文件（本案例 5 个 modified 中只有 2 个是 brief 范围）

## 6. 反模式信号（命中其一 = 大概率踩了同款坑）

- 文档/注释里说"primary + fallback"或"chain"或"多模型" → 实际 `call_llm(model="X")` 单模型
- rainevo 模块看到 `model=` 显式给 + `route=` 同时给 → 必然 collapse，route 是 dead code
- 修复时改 `get_llm_route_chain` 默认值或 `_FALLBACK_CHAIN` 全局 → 影响面太大，违反最小改动原则
- 把 caller 外层 3 次 retry + `call_llm` 内层 4 次 retry = 12 次同模型硬磕 → 浪费时间且无法 fallback

## 7. 联动 / 相关引用

- `hermes-cron-ops/SKILL.md` 首要诊断步骤（两层日志读取）
- `hermes-cron-ops/SKILL.md` 反模式警示（不要派 subagent 补跑）
- `hermes-routing-brain/SKILL.md` 修复 brief 模板（`templates/fix_brief.md`）
- `skills/rainevo/core/llm_config.py:630-663`（`call_llm` 实现）
- `skills/rainevo/core/llm_config.py:498-546`（`_FALLBACK_CHAIN` / `get_llm_route_chain`）
- `skills/rainevo/wiki_manager/daily_info_compile.py:1245-1325`（`_run_structure_audit` 原 buggy 实现 + 修复后版本）
- `rainevo` memory entry: "zai 持续 429 降级（2026-06-23 实战）" — 同模式，先在 6-23 record_trade 场景发现

## 8. 经验不变量（这条坑未来不重复犯）

1. **看到"fallback"字样先 grep `model=`**：硬编码 `model=` = 没有 fallback（不管 docstring 怎么写）
2. **`call_llm(model=X, route=Y)` 是 footgun**：二选一，要么不传 model（让 route 派），要么显式 chain iteration（不传 route）
3. **改 chain 行为优先于改 `_FALLBACK_CHAIN` 默认**：影响面最小
4. **同一 job 跑挂时第一步先看 chain**：2 行 grep (`grep "zai.*failed\|call_llm.*model="`) 能省 1 小时诊断
5. **写 fix brief 前先 `git status`**：避免其他工作遗留文件混进 commit
