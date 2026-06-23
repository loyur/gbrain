# finance_industry_sweep.py fxbaogao 300013 限速绕过方案

- 作者：朱雀（zhuque，L4 研究/方案）
- 日期：2026-06-22
- 委托：大象（hermes main）
- 触发：并行化方案（commit dc50c597）实跑触发 fxbaogao code 300013 fast-fail，0 候选入库
- 目标：保持并行化红利的同时把 paragraph 接口 QPS 降到 server 容忍线以下

---

## 1. 限速根因分析（≤5 行）

1. **触发条件**：35 路 keyword 并发起跑（7 维度 × 5 关键词）→ 35 个 fxbaogao paragraph 子进程几乎同时打 server → 触发 `code: 300013` "请求超速" fast-fail（0.23s 返回）。
2. **关键代码缺陷**：`sweep_keyword` 行 650-652 的 `with RATE_LIMIT_LOCK: time.sleep(0.5)` **只锁 sleep，不锁 subprocess.run 本身** → sleep 串行化 0.5s/次，但 35 个 paragraph 调用（0.23s/次）实际完全并发。
3. **search 不触发 300013**：search 接口 QPS bucket 比 paragraph 宽松得多（实测 0.4s/code 0 正常）。paragraph 是核心限流对象。
4. **server QPS 上限估算**：根据 35 路并发 100% 失败、35 路串行 0.5s 节奏仍 fail 反推，**paragraph 接口真实容忍上限约 1 QPS / IP / 滑动窗口**。
5. **run_fxbaogao 无 retry**（行 233-263）：一次 fast-fail 直接抛 RuntimeError → `sweep_keyword` continue → 0 候选入库。
6. **结论**：rate-limit Lock 设计理念正确（"全脚本共享同一节奏"），但 sleep 节奏（500ms）和锁范围（不含 subprocess）都太宽。

---

## 2. 三套方案对比

### 方案 A：调参 + 修 Lock 范围 + 加 retry（**推荐**）

**改动点**（仅 3 处，全部在 `finance_industry_sweep.py`）：

| # | 位置 | 现状 | 改为 |
|---|---|---|---|
| 1 | 行 696 `kw_ex` max_workers | 5 | **3**（每维度 keyword 并发降到 3） |
| 2 | 行 813 `industry` max_workers | 7 | **2**（维度并发降到 2） |
| 3 | 行 650-652 rate-limit 范围 | `with LOCK: sleep(rate_ms/1000)` | `with LOCK: subprocess.run(...)`（**锁整个 paragraph 调用**，不再仅锁 sleep） |
| 4 | 行 233-263 `run_fxbaogao` | 无 retry | 新增 `max_retries=3, 300013 触发 2/4/8s 指数退避` |
| 5 | CLI 默认 `--rate-limit-ms` | 500 | **1000**（保留 CLI 可调） |

**核心机制**：
- max_workers 2×3 = 6 路：35 路降到 6 路，瞬时并发从 35 降到 6
- rate-limit 1000ms + Lock 范围扩展到整个 `subprocess.run` → 6 路准备就绪但实际 QPS = 1/1.0s = **1 QPS**（server 容忍线内）
- 300013 retry 3 次：偶尔 spike 兜底

**性能估算**：
- search：77 × 0.4s ÷ 6 路 ≈ 6s（6 路并行启动后被 paragraph Lock 阻塞，但 6 路 search 内仍并行）
- paragraph：385 × (0.23s + 1.0s) = **473s ≈ 7.9min**（6 路准备就绪，1 QPS 串行发）
- 缓冲：+30s
- **总 ≈ 8.5min**，**远低于 600s**

**风险**：
- 仍可能 server 调严到 < 1 QPS → 3 次 retry 兜底（约 2/4/8s sleep）
- 性能比原目标 3-5min 长 ~5min，主公需要接受
- Lock 范围扩展后 6 路 keyword 几乎串行，并行收益主要来自 search 阶段

### 方案 B：分批跑（维度分 2-3 批错峰）

**设计**：把 7 维度拆成 2 批（4 + 3），批间 sleep 30s 让 server token bucket 恢复。

**性能估算**：
- 单批 elapsed ≈ 4min（与方案 A 单维度一致）
- 总 elapsed ≈ 4min + 30s + 4min = **8.5min**
- 缓冲 + retry 1 次

**风险**：
- 总耗时与方案 A 几乎相同
- 改动更大（main() 加 batch loop）
- 错峰间隔需要试错：30s 不够可能仍 300013，太长没意义
- 5 重门失败时需 batch 重跑更复杂
- **不推荐**（不如方案 A 简单可调）

### 方案 C：完全串行（关掉 ThreadPoolExecutor）

**设计**：去掉两层 ThreadPoolExecutor，回到 7 维度 × 11 关键词 × ~5 paragraph = 385 全部顺序执行。

**性能估算**：
- 385 × (0.23s + 0.8s) + 77 × 0.4s = 396 + 31 = **427s ≈ 7.1min**
- + retry 缓冲 ≈ 8min

**风险**：
- ✅ 改动最简单（删除两层 executor）
- ❌ 失去并行化所有红利
- ❌ 与朱雀原并行化方案方向冲突（虽然原 30-40min 实际跑到 3-5min 是基于错误 QPS 假设）
- ❌ 单 keyword / 维度失败阻塞后续
- **保留为备选**：若方案 A 实跑仍 300013，降级到方案 C（rate-limit 800ms）

---

## 3. 推荐方案（朱雀建议）

**选 A**。理由：
1. 改动最小（4 行常量 + 1 个 Lock 范围 + 1 个 retry 包装），保留并行化骨架
2. 性能仍可控（~8.5min < 600s），主公可接受
3. rate-limit CLI flag 保留可调，必要时降到方案 C
4. 300013 retry 3 次兜底 server 偶发抖动

**具体参数**：

| 参数 | 推荐值 | 依据 |
|---|---|---|
| `--rate-limit-ms`（CLI 默认） | **1000** | QPS=1，server 容忍线内 |
| industry max_workers | **2** | 维度从 7 降到 2，瞬时并发从 35 降到 6 |
| keyword max_workers | **3** | 单维度内 keyword 从 5 降到 3 |
| rate-limit Lock 范围 | **整个 paragraph 调用**（含 subprocess.run） | 真正串行化，server 端只见 1 QPS |
| run_fxbaogao max_retries | **3** | 300013 触发后 2s/4s/8s 指数退避 |
| retry 仅针对 code 300013 | 是 | 其他 error code 仍 fast-fail |

**性能估算**（与方案 A 一致）：
- 7 维度 × 11 关键词 × 5 paragraph = 385 paragraph + 77 search
- search 阶段：6 路并行 ~6s
- paragraph 阶段：6 路准备就绪后 1 QPS 串行 385 × 1.0s = 385s
- retry 缓冲：~30s（预计 5% 段落 1 次 retry）
- 汇总：~5s
- **总 ≈ 7-8min**

**风险评估**：
| # | 风险 | 缓解 |
|---|---|---|
| 1 | server 调严到 < 1 QPS | 3 次 retry 2/4/8s 兜底；最坏 4 次总耗时翻倍到 14min（仍 < 600s × 1.5） |
| 2 | 单 keyword 0 候选时 1.0s sleep 浪费 | 接受；总耗时仍可控 |
| 3 | Lock 范围扩展后 6 路 keyword 几乎串行 | 接受；search 阶段仍并行，paragraph 阶段 QPS 限制本身就是瓶颈 |
| 4 | 改 max_workers 后 7×5=35 调度逻辑残留 | 改完彻底，rate-limit Lock 范围扩展保证 1 QPS |

---

## 4. 派执行 Brief（可复制粘贴）

### 派工对象

**白虎**（推荐）。原因：
- 改动小（4 行常量 + 1 处 Lock 范围 + 1 个 retry 包装），无需 Wiki 协作
- 白虎是简单 repo-contained 执行首选（AGENTS.md L1 直派）
- 玄武正忙 Wiki 维护（finance-topic-report 队列）
- 风险点已由朱雀方案覆盖，白虎只需按 brief 落地

### 测试步骤

#### 1) smoke test（必须先跑，~1-2min）

```bash
export FXBAOGAO_API_KEY=...
export INDUSTRY_SWEEP_REPORT_PATH=/tmp/baihu_ratelimit_smoke_report.md
cd ~/.hermes/scripts/rainevo_reading

# 单关键词级别（最严苛验收：300013 必须 0 出现）
python3 finance_industry_sweep.py \
    --mode initial \
    --industry AI算力 \
    --subcategory AI产业 \
    --dry-run \
    --rate-limit-ms 1000 2>&1 | tee /tmp/baihu_ratelimit_smoke.log

echo "Exit code: $?"
ls -la /tmp/baihu_ratelimit_smoke_report.md
cat /tmp/baihu_ratelimit_smoke_report.md
```

**验收线**：
- exit 0
- log 中 "0 候选" 不代表失败；关键是 **没有 `paragraph returned code=300013`**（grep `300013` 必须 0 命中）
- "Candidates written" > 0（dry-run 也算）
- Elapsed < 120s

#### 2) 全 7 维度 dry-run（必须，~7-8min）

```bash
export FXBAOGAO_API_KEY=...
export INDUSTRY_SWEEP_REPORT_PATH=/tmp/baihu_ratelimit_fulldry_report.md
cd ~/.hermes/scripts/rainevo_reading

time python3 finance_industry_sweep.py \
    --mode initial \
    --industry all \
    --dry-run \
    --rate-limit-ms 1000 2>&1 | tee /tmp/baihu_ratelimit_fulldry.log

echo "Exit code: $?"
ls -la /tmp/baihu_ratelimit_fulldry_report.md
cat /tmp/baihu_ratelimit_fulldry_report.md

# 验收 1：300013 0 出现
grep -c "300013" /tmp/baihu_ratelimit_fulldry.log || echo "300013 count: 0"
# 验收 2：retry 出现次数合理（< 5%）
grep -c "paragraph retry" /tmp/baihu_ratelimit_fulldry.log || echo "retry count: 0"
# 验收 3：实跑 elapsed < 540s（留 60s 缓冲）
grep "Elapsed:" /tmp/baihu_ratelimit_fulldry_report.md
```

**验收线**：
- exit 0
- 300013 出现 0 次（极严格，允许 1-2 次瞬时 spike 但需 retry 成功）
- Candidates written > 0（dry-run）
- Elapsed < 540s
- 7 维度全部跑完（by_industry 含 7 项）

#### 3) review_gate + commit

```bash
bash scripts/review_gate.sh finance_industry_sweep.py
git add scripts/rainevo_reading/finance_industry_sweep.py
git commit -m "fix(rainevo_reading): 修 fxbaogao 300013 限速 — rate-limit Lock 范围扩展 + 调参 + retry（朱雀方案 2026-06-22）

根因：35 路 keyword 并发，rate-limit Lock 仅锁 sleep（0.5s）不锁 subprocess.run，
35 个 fxbaogao paragraph 子进程同时打 server → code 300013 fast-fail。

修复：
- max_workers industry 7→2 / keyword 5→3（35 路 → 6 路）
- rate-limit 500ms → 1000ms（CLI 默认；QPS 1.0）
- RATE_LIMIT_LOCK 范围扩展到整个 fxbaogao_paragraph 调用（不再仅锁 sleep）
- run_fxbaogao 加 300013 指数退避 retry（3 次：2s/4s/8s）

性能：实跑 ~7-8min（远低于 600s subagent 上限），预期 0 个 300013 fast-fail。
6 重门 + append-only + MD5 去重 + 双层 ThreadPoolExecutor 骨架保留。"
```

### 飞书回报模板（必须发）

```
[白虎 限速修复 完成]
- 改动文件: finance_industry_sweep.py（commit <hash>）
- smoke test: PASS，elapsed <Xs, 300013 出现 0 次
- 全 7 维度 dry-run: PASS，elapsed <Xs (< 540s 验收)
- tmp 报告: /tmp/baihu_ratelimit_fulldry_report.md
- review_gate: PASS
- 改动点: max_workers 7×5 → 2×3 / rate-limit 500ms → 1000ms / Lock 范围扩展 / run_fxbaogao 300013 retry
- Candidates written: <N>
- 下一步: 主公裁决是否进入实跑（非 dry-run）
```

### 边界（严格遵守）

1. ❌ **不动** `industry_keyword_matrix.yaml` / `finance_manifest.py` / `finance_topic_report.py` / 任何 `finance_*.sh` / `brief/push cron`
2. ❌ **不挂 cron** / 不入 wiki / 不跑真实 sweep（非 dry-run）
3. ❌ **不删 MD5 history 持久化文件**
4. ❌ **不删 6 重门 / append-only / MD5 去重逻辑**
5. ❌ **不替换** ThreadPoolExecutor 为 ProcessPoolExecutor
6. ✅ **只改** `finance_industry_sweep.py` 一个文件的 4 个常量 + 1 处 Lock 范围 + 1 个 retry 包装

---

## 5. 性能与成本

### 5.1 性能估算（方案 A 详细推导）

**输入量**：
- 维度数：7
- 平均关键词/维度：11
- 平均报告/关键词：5
- 总 search 调用：7 × 11 = **77 次**
- 总 paragraph 调用：7 × 11 × 5 = **385 次**

**实测单次耗时**：
- search 0.4s / code 0（正常）
- paragraph 0.23s / code 300013（fast-fail，server 拒答）

**Lock 串行化后耗时**（QPS = 1/1000ms = 1 QPS）：
- search 阶段：6 路并行（不再 Lock 串行化 search，因为 search 不触发 300013），77 × 0.4s ÷ 6 ≈ **6s**
- paragraph 阶段：6 路准备就绪后 Lock 串行化，385 × (0.23s + 1.0s) = **473s**
- retry 缓冲（按 5% 触发率）：~30s
- 汇总：~5s
- **总 elapsed ≈ 514s ≈ 8.6min**

**主公可接受度**：
- 600s subagent 上限：✅ 8.6min < 10min
- 原目标 3-5min：⚠️ 超 ~3min，**主公需接受**（或选方案 C 7.1min 也类似）
- 朱雀原顺序 30-40min：✅ 仍快 4-5 倍

### 5.2 API 限额预估

| 接口 | 文档 | 实测行为 | 限额 |
|---|---|---|---|
| fxbaogao search | 未明确 | 35 路并发无 300013 | 高（推测 > 5 QPS） |
| fxbaogao paragraph | 未明确 | 35 路并发 100% 300013 | **低（实测 < 1 QPS 容许多并发）** |
| fxbaogao download | SKILL 提"不稳定" | 偶尔空响应 | 推测低 |

**无 daily quota 文档**，仅瞬时 QPS 限制。**每天 sweep 一次安全**；若一天内多次 sweep（cron 跑 + 手动跑），需自行错峰 > 5min。

### 5.3 三套方案性能对比表

| 方案 | 实跑预估 | 改动复杂度 | 风险 | 推荐度 |
|---|---|---|---|---|
| A 调参+Lock+retry | 7-8min | 低（4+1+1 处） | 中（server 调严需重测） | ⭐⭐⭐ |
| B 分批错峰 | 8-9min | 中（main 加 batch） | 中（错峰间隔需试错） | ⭐ |
| C 完全串行 | 7-8min | 极低（删 executor） | 低（确定性 1 QPS） | ⭐⭐ 备选 |

---

## 附：未决问题（供主公裁决）

1. **是否接受 ~8min 实跑时长**（vs 原目标 3-5min）？若不能接受，需选方案 C 串行（同样 ~7-8min）但失去并行骨架。
2. **是否需要 daily/weekly 自动 sweep**（cron 化）？目前是手动触发；若 cron 化需考虑多次跑时间隔避免 300013 复发（建议 5min+）。
3. **fxbaogao paragraph 接口的真实 QPS 上限**？建议主公向 fxbaogao 客服问询，或白虎 smoke test 时用 `for i in {1..20}; do fxbaogao paragraph ...; done` 实测拐点（这超出本次 brief 边界）。
4. **是否需要给段落接口加缓存**（同 reportId + keyword 不变 → 复用 summary）？这能省 ~30% 重复 paragraph 调用，但改动大（需新缓存层），不在本次方案范围。

---

## 回执

- **方案文件**：`/Users/loyuruan/.hermes/plans/finance-industry-sweep-rate-limit-20260622.md`（本文档）
- **朱雀建议**：
  - **推荐方案 A**（调参 + Lock 范围扩展 + 300013 retry）
  - **参数**：`--rate-limit-ms 1000` / industry max_workers 2 / keyword max_workers 3 / Lock 包裹整个 `fxbaogao_paragraph` 调用 / run_fxbaogao `max_retries=3` 300013 指数退避 2/4/8s
  - **性能**：~7-8min（远低于 600s）
  - **风险**：server 调严需 3 次 retry 兜底
- **派执行 Brief 摘要**：
  - **派白虎**（简单 repo-contained 执行）
  - smoke test 单关键词 → 全 7 维度 dry-run → review_gate + commit
  - 验收线：300013 出现 0 次 / elapsed < 540s / Candidates > 0
  - 边界：只改 `finance_industry_sweep.py`，不动 matrix.yaml / 其他 reading 模块 / brief-push cron
- **未决问题**：
  1. 主公是否接受 ~8min 实跑时长（vs 原目标 3-5min）？
  2. 是否需要 daily/weekly cron 化（需考虑多次跑时间隔）？
  3. fxbaogao paragraph 接口真实 QPS 上限未知（建议向客服问询）
  4. 是否需要段落缓存层（防重复 paragraph 调用）？不在本次范围
