# finance_industry_sweep.py 并行化修复方案

- 作者：朱雀（zhuque，L4 研究/方案）
- 日期：2026-06-22
- 委托：大象（hermes main）
- 触发：青龙 Step 2A dry-run 连续 2 次 timeout（600s 硬上限）
- 根因：脚本顺序执行 7 维度 × 11 关键词 × N paragraph ≈ 30-40min
- 目标：把 sweep 压到 3-5min（远低于 600s），同时保留 6 重门 + append-only + MD5 去重

---

## 1. 并行化策略（ThreadPoolExecutor 两层嵌套）

### 1.1 推荐架构

```
main()
  └─ ThreadPoolExecutor(max_workers=7, name="industry")   # 顶层：维度并行
       └─ sweep_one_industry(...)
            └─ ThreadPoolExecutor(max_workers=5, name="keyword")  # 中层：关键词并行
                 └─ sweep_keyword(...)
                      └─ 顺序 for report in reports: fxbaogao_paragraph(...)  # 底层保持顺序
```

### 1.2 max_workers 调优

| 层级 | 建议值 | 依据 |
|---|---|---|
| industry 顶层 | **7** | 与维度数对齐，全 sweep 时刚好一路一维度；不会超额 |
| keyword 中层 | **5** | 单维度平均 11 关键词；并发 5 路 ≈ 2.2 轮 batch；不会爆 thread |
| report 底层 | **不并行**（顺序） | 单 keyword 命中报告数通常 1-10，IO 已并发在外层，再嵌套收益低、复杂度高 |

**实际并发路数**：7 × 5 = **35 路 keyword 并发**，单 keyword 内 report 串行。

### 1.3 全局并发协调（必加）

| 资源 | 保护方式 | 用途 |
|---|---|---|
| `PRINT_LOCK = threading.Lock()` | `with PRINT_LOCK: print(...)` | 防止 stdout/stderr 多行交叉 |
| `MD5_LOCK = threading.Lock()` | 保护 `md5_history.add(md5)` | Set add 在 CPython GIL 下基本安全，但显式 Lock 避免边界 + 未来兼容 |
| `WRITE_LOCK = threading.Lock()` | 保护 `write_candidate()` 内的 exists/write | append-only 兜底（同 keyword 重复 / 同 reportId 跨 keyword 冲突极小概率但要防） |
| `RATE_LIMIT_LOCK = threading.Lock()` | 保护 `time.sleep(rate_limit_ms/1000)` | **强制 rate-limit sleep 串行化**：所有 keyword 共享 200ms 节奏，避免瞬时打爆 fxbaogao |

> Rate-limit 串行化的语义：35 路并发跑 fxbaogao 调用本身并行，但每次调用后那 200ms sleep 是全局串行的——等效"全脚本每秒 ~5 次 fxbaogao 调用"，对 server 友好。

### 1.4 fxbaogao server 500 / 超时的额外保护

- `run_fxbaogao()` 增加**指数退避重试**：`timeout` 30s 内 + retry 1 次（仅对 `subprocess.TimeoutExpired` 和 `RuntimeError`），失败抛出
- 整段 sweep_keyword 已有 try/except 保留
- 若仍失败，单 keyword 直接返回空 list（不致命）

---

## 2. 错误处理（三层 try/except + 进度锁）

### 2.1 维度级（main → sweep_one_industry）

```python
futures = {executor.submit(safe_sweep_industry, ind, ...): ind for ind in target_industries}
for fut in as_completed(futures):
    ind = futures[fut]
    try:
        written = fut.result(timeout=540)  # 单维度硬超时 540s，留 60s 给汇总
        all_written.extend(written)
    except Exception as e:
        log(f"INDUSTRY FAILED [{ind}]: {type(e).__name__}: {e}", lock=PRINT_LOCK)
        continue   # 一个维度失败不影响其他维度
```

### 2.2 关键词级（sweep_one_industry → sweep_keyword）

```python
with ThreadPoolExecutor(max_workers=5, name=f"kw-{industry}") as kw_ex:
    kw_futs = [kw_ex.submit(safe_sweep_keyword, industry, kw, ...) for kw in all_keywords]
    for fut in as_completed(kw_futs):
        try:
            written.extend(fut.result(timeout=120))   # 单关键词硬超时 120s
        except Exception as e:
            log(f"KEYWORD FAILED [{industry}/{kw}]: {e}", lock=PRINT_LOCK)
```

### 2.3 报告级（sweep_keyword 内部）— 已有 try/except 保留

`for report in reports` 内的 `fxbaogao_paragraph` try/except（行 571-575）和 `write_candidate`（无异常，靠 exists 检查）保留不动。

### 2.4 进度输出锁

```python
def log(msg: str, lock: threading.Lock = PRINT_LOCK):
    with lock:
        ts = datetime.now().strftime("%H:%M:%S")
        print(f"[{ts}] {msg}", flush=True)
```

所有 `print(...)` 改为 `log(...)`，多线程不交叉。

---

## 3. 修改函数清单 + diff 概要

### 3.1 文件头 imports（行 33-51）

新增：

```python
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
```

模块级全局（紧跟 imports）：

```python
PRINT_LOCK = threading.Lock()
MD5_LOCK = threading.Lock()
WRITE_LOCK = threading.Lock()
RATE_LIMIT_LOCK = threading.Lock()
```

### 3.2 `run_fxbaogao()` 行 209-239 — 增加 retry + JSON 校验加固

伪代码：

```python
def run_fxbaogao(cmd_args, timeout=30, max_retries=1):
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            proc = subprocess.run([FXBAOGAO_BIN, *cmd_args, "--json"],
                                 capture_output=True, text=True,
                                 timeout=timeout, env=os.environ.copy())
            if proc.returncode != 0:
                raise RuntimeError(f"fxbaogao rc={proc.returncode}: {(proc.stderr or proc.stdout)[:200]}")
            return json.loads(proc.stdout)
        except (subprocess.TimeoutExpired, RuntimeError, json.JSONDecodeError) as e:
            last_err = e
            if attempt < max_retries:
                time.sleep(1.0 * (attempt + 1))   # 1s, 2s backoff
                continue
            raise RuntimeError(f"fxbaogao {' '.join(cmd_args)} failed after {max_retries+1} attempts: {last_err}") from last_err
```

### 3.3 `sweep_keyword()` 行 525-625 — 最小改动

- `md5_history.add(md5)` 行 611 改为 `with MD5_LOCK: md5_history.add(md5)`
- `write_candidate(...)` 调用 行 607 改为 `with WRITE_LOCK: written_path = write_candidate(...)`
- 行 620-623 的 rate-limit sleep 改为：

```python
if rate_limit_ms > 0:
    with RATE_LIMIT_LOCK:
        time.sleep(rate_limit_ms / 1000.0)
```

- 所有 `print(...)` 改为 `log(...)`

### 3.4 `sweep_one_industry()` 行 628-677 — 改为并行调度

```python
def sweep_one_industry(industry, industry_config, matrix_meta, args, gates_config,
                       org_whitelist, md5_history) -> List[Dict[str, Any]]:
    main_kw = industry_config.get("main_keywords", []) or []
    supp_kw = industry_config.get("supplement_keywords", []) or []
    all_keywords = main_kw + supp_kw
    tw_config = industry_config.get("time_window", {}) or {}
    time_window = tw_config.get("strengthen", "last6mon") if args.mode == "initial" else tw_config.get("incremental", "last7day")
    sub_tracks = industry_config.get("sub_tracks", []) or []
    subcategory = args.subcategory or (sub_tracks[0] if sub_tracks else "default")
    log(f"[{industry}] mode={args.mode} tw={time_window} kws={len(all_keywords)} sub={subcategory}")

    written: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=5, name=f"kw-{industry}") as kw_ex:
        futures = {kw_ex.submit(sweep_keyword, industry, subcategory, kw, time_window,
                                gates_config, org_whitelist, args.allow_all_orgs,
                                md5_history, args.dry_run, args.rate_limit_ms): kw
                   for kw in all_keywords}
        for fut in as_completed(futures):
            kw = futures[fut]
            try:
                kw_written = fut.result(timeout=120)
                written.extend(kw_written)
            except Exception as e:
                log(f"KEYWORD FAILED [{industry}/{kw}]: {type(e).__name__}: {e}")
    log(f"[{industry}] wrote {len(written)} candidates")
    return written
```

### 3.5 `main()` 行 723-786 — 维度并行 + 报告强制输出

```python
def main() -> int:
    args = parse_args()
    matrix = load_keyword_matrix(MATRIX_PATH)
    industries = matrix.get("industries", {}) or {}
    md5_history = load_md5_history(MD5_HISTORY_PATH)
    log(f"Loaded MD5 history: {len(md5_history)} hashes")
    # ... org_whitelist / gates_config 同原逻辑 ...

    if args.industry == "all":
        target_industries = list(industries.keys())
    elif args.industry in industries:
        target_industries = [args.industry]
    else:
        log(f"ERROR: unknown industry '{args.industry}'. Available: {list(industries.keys())}")
        return 2

    log(f"Target industries: {target_industries}")
    log(f"Mode: {args.mode} | Dry-run: {args.dry_run} | Rate-limit: {args.rate_limit_ms}ms")

    all_written: List[Dict[str, Any]] = []
    t0 = time.time()
    max_workers = 7 if args.industry == "all" else 1   # 单维度时不浪费线程
    with ThreadPoolExecutor(max_workers=max_workers, name="industry") as ex:
        futures = {ex.submit(sweep_one_industry, ind, industries[ind],
                             matrix.get("metadata", {}), args, gates_config,
                             org_whitelist, md5_history): ind
                   for ind in target_industries}
        for fut in as_completed(futures):
            ind = futures[fut]
            try:
                written = fut.result(timeout=540)
                all_written.extend(written)
            except Exception as e:
                log(f"INDUSTRY FAILED [{ind}]: {type(e).__name__}: {e}")
    elapsed = time.time() - t0

    save_md5_history(MD5_HISTORY_PATH, md5_history)

    # ====== 汇总（必须执行）======
    by_industry: Dict[str, int] = {}
    by_keyword: Dict[str, int] = {}
    for w in all_written:
        by_industry[w["industry"]] = by_industry.get(w["industry"], 0) + 1
        by_keyword[f"{w['industry']}/{w['keyword']}"] = by_keyword.get(f"{w['industry']}/{w['keyword']}", 0) + 1

    summary_lines = [
        f"=== Sweep Summary ===",
        f"Mode: {args.mode}",
        f"Industries swept: {len(target_industries)}",
        f"Candidates written: {len(all_written)}",
        f"MD5 history size: {len(md5_history)}",
        f"Elapsed: {elapsed:.1f}s",
        f"By industry:",
    ]
    for ind, n in sorted(by_industry.items()):
        summary_lines.append(f"  - {ind}: {n}")
    summary_lines.append("By keyword:")
    for k, n in sorted(by_keyword.items(), key=lambda x: -x[1])[:20]:
        summary_lines.append(f"  - {k}: {n}")

    summary_text = "\n".join(summary_lines)
    # 1) stdout（青龙 subagent 必抓）
    print(summary_text)
    # 2) tmp 文件（防止 stdout 丢失兜底）
    if os.environ.get("INDUSTRY_SWEEP_REPORT_PATH"):
        Path(os.environ["INDUSTRY_SWEEP_REPORT_PATH"]).write_text(summary_text + "\n", encoding="utf-8")
        log(f"Report also written to: {os.environ['INDUSTRY_SWEEP_REPORT_PATH']}")

    return 0
```

---

## 4. 性能估算

| 维度 | 顺序现状 | 并行后 |
|---|---|---|
| 7 维度 × 11 关键词 = 77 次 search | ~77 × 5s = 385s | 35 路并行 ≈ 11s |
| 77 次 search 后命中报告 ≈ 385 paragraph | ~385 × 5s = 1925s（32min） | 35 路并行 ≈ 55s |
| Rate-limit sleep (200ms × 385) | 77s | **77s（Lock 串行化，必须接受）** |
| write_candidate（CPU + 小 IO） | < 10s | < 5s |
| **总耗时** | **~2100s（35min）** | **~140-200s（2.3-3.3min）** |
| **保守估算（含重试 + 抖动）** | 30-40min（实测） | **3-5min** |

✅ 远低于 600s 硬上限，subagent timeout 不再触发。

---

## 5. 风险与边界

| # | 风险 | 缓解 |
|---|---|---|
| 1 | **fxbaogao server 限流 / 500 错误**（35 路并发远高于单线程） | RATE_LIMIT_LOCK 强制串行化 sleep；run_fxbaogao 加 1 次指数退避重试；`max_workers=5` 留余量 |
| 2 | **MD5 Set 并发 add** | CPython GIL 下 Set.add 原子安全，但显式 `MD5_LOCK` 避免边界（防 future GIL 移除 / 显式 GC pause 撕裂） |
| 3 | **append-only 文件冲突**（同 keyword 重复 / 跨 keyword 同 reportId） | `WRITE_LOCK` 串行化 exists 检查 + write；filename 含 reportId 保证唯一性兜底；冲突时第二个 task 看到 exists → 跳过 |
| 4 | **ThreadPoolExecutor 资源耗尽**（35 路 thread × subprocess × fd） | macOS 默认 fd 上限 256 / thread 栈 8MB = 280MB；35 路可控；subprocess 启动快（fxbaogao 是 CLI），无需担心 fd 泄漏 |
| 5 | **rate-limit 200ms × 35 路**（理论 QPS=175）实为串行 → 35 路并行优势只剩 IO 重叠 | 总耗时下限 ≈ 385 × 0.2s = 77s；与 fxbaogao 实际 5s 并行重叠后约 55-77s；总 3-5min 仍稳。若想更激进可把 `--rate-limit-ms` 默认降到 50ms（青龙 smoke test 时调） |

---

## 6. 青龙执行 Brief（可复制粘贴派工）

```markdown
# 青龙任务：finance_industry_sweep.py 并行化实施

## 背景
朱雀已出方案：~/.hermes/plans/finance-industry-sweep-parallelize-20260622.md
根因：脚本顺序执行 7×11×N ≈ 30-40min，超 subagent 600s 上限。
目标：改 ThreadPoolExecutor 两层嵌套 + 全局 Lock 协调，压到 3-5min。

## 边界（严格遵守）
1. **只改 finance_industry_sweep.py** 一个文件
2. **不动** industry_keyword_matrix.yaml / finance_manifest.py / finance_topic_report.py / 任何 finance_*.sh
3. **不入 wiki / 不挂 cron / 不跑真实 sweep**（Step 2A dry-run 边界）
4. **保留 6 重门 + append-only + MD5 去重**（方案已含 Lock 保护）
5. 任何改动走 review_gate + commit（按 rules/gates.md）

## 修改函数清单（按方案 §3 落地）
| 行号 | 函数 | 改动 |
|---|---|---|
| 33-51 | imports | 新增 `threading` + `concurrent.futures`；模块级 4 个 Lock |
| 209-239 | `run_fxbaogao` | 加 max_retries=1 + 指数退避（1s, 2s） |
| 525-625 | `sweep_keyword` | MD5_LOCK + WRITE_LOCK + RATE_LIMIT_LOCK 包裹；print→log |
| 628-677 | `sweep_one_industry` | 改为 ThreadPoolExecutor(max_workers=5) + as_completed + 关键词级 try/except |
| 723-786 | `main` | 改为 ThreadPoolExecutor(max_workers=7) 顶层；按 industry timeout=540；**强制写 stdout 汇总 + INDUSTRY_SWEEP_REPORT_PATH tmp 文件** |

## 测试命令

### 1) smoke test（必须先跑，~1min）
```bash
export FXBAOGAO_API_KEY=...
export INDUSTRY_SWEEP_REPORT_PATH=/tmp/qinglong_parallel_smoke_report.md
cd ~/.hermes/scripts/rainevo_reading
python3 finance_industry_sweep.py \
    --mode initial \
    --industry AI算力 \
    --subcategory AI产业 \
    --dry-run \
    --rate-limit-ms 200 2>&1 | tee /tmp/qinglong_parallel_smoke.log
echo "Exit code: $?"
ls -la /tmp/qinglong_parallel_smoke_report.md
cat /tmp/qinglong_parallel_smoke_report.md
```

预期：
- exit 0
- log 中出现 "AI算力" / "AI产业" / 关键词并行提示
- tmp 文件存在且含 "Sweep Summary" + "Elapsed: <Xs>"

### 2) 全跑 dry-run（必须，~3-5min）
```bash
export FXBAOGAO_API_KEY=...
export INDUSTRY_SWEEP_REPORT_PATH=/tmp/qinglong_parallel_fulldry_report.md
cd ~/.hermes/scripts/rainevo_reading
time python3 finance_industry_sweep.py \
    --mode initial \
    --industry all \
    --dry-run \
    --rate-limit-ms 200 2>&1 | tee /tmp/qinglong_parallel_fulldry.log
echo "Exit code: $?"
ls -la /tmp/qinglong_parallel_fulldry_report.md
cat /tmp/qinglong_parallel_fulldry_report.md
```

预期：
- exit 0
- elapsed < 360s（关键验收）
- 7 维度全部跑完，单维度失败不影响其他
- tmp 文件含完整 by_industry / by_keyword 汇总

## review_gate + commit
```bash
bash scripts/review_gate.sh finance_industry_sweep.py
git add scripts/rainevo_reading/finance_industry_sweep.py
git commit -m "finance_industry_sweep: 两层 ThreadPoolExecutor 并行化（朱雀方案 2026-06-22）

- industry 顶层 ThreadPoolExecutor(max_workers=7)
- keyword 中层 ThreadPoolExecutor(max_workers=5)
- 全局 PRINT/MD5/WRITE/RATE_LIMIT_LOCK 协调
- run_fxbaogao 加 1 次指数退避重试
- main() 强制输出汇总到 stdout + INDUSTRY_SWEEP_REPORT_PATH

性能：30-40min → 3-5min（远低于 600s subagent 上限）
6 重门 + append-only + MD5 去重保留。"
```

## 飞书回报模板（必须发）
```
[青龙 Step 2A 并行化 完成]
- 改动文件: finance_industry_sweep.py（commit <hash>）
- smoke test: PASS，elapsed <Xs
- 全跑 dry-run: PASS，elapsed <Xs（< 360s 验收）
- tmp 报告: /tmp/qinglong_parallel_fulldry_report.md
- review_gate: PASS
- 6 重门 + append-only + MD5 保护: 保留无回归
- 下一步: 主公裁决是否进入 Step 2B（真实 sweep / 写 wiki）
```

## 红线
- ❌ 不跑 `--industry all` 非 dry-run（除非主公额外裁决）
- ❌ 不挂 cron / 不入 wiki / 不修改其他 finance_* 模块
- ❌ 不跳过 review_gate 和 commit
- ❌ 不删 MD5 history 持久化文件
```

---

## 7. dry-run 报告强制写入改进

### 7.1 问题复盘

青龙上次 timeout 时 subagent stdout 被截断，/tmp/qinglong_step2a_dryrun_report.md 没生成。根因：
- 脚本只在 main() 末尾 `print()` 汇总
- 600s timeout 触发时脚本还在跑，main() 没到末尾 → 无 stdout → 无 tmp 文件
- 青龙尝试事后补写但无法恢复已丢失的运行结果

### 7.2 改进方案（已在 §3.5 main() 内实现）

1. **stdout + tmp 文件双写**：main() 末尾同时 `print(summary_text)` 和写 `INDUSTRY_SWEEP_REPORT_PATH` env var 指定的文件
2. **新增 CLI 参数** `--report-path PATH`（可覆盖 env var），默认 `None` → 不写文件
3. **青龙必须设 env**：`export INDUSTRY_SWEEP_REPORT_PATH=/tmp/qinglong_xxx_report.md` 在调用脚本前
4. **run start banner 也写入**（可选改进）：脚本启动后立刻 `Path(report_path).write_text("# Sweep started\n")`，确保文件存在 — 即使 timeout 也有部分内容

### 7.3 推荐新增 CLI flag（青龙顺手加）

```python
parser.add_argument(
    "--report-path",
    default=os.environ.get("INDUSTRY_SWEEP_REPORT_PATH"),
    help="把汇总报告同时写到这个文件（防止 stdout 丢失）",
)
```

main() 末尾：

```python
if args.report_path:
    try:
        Path(args.report_path).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report_path).write_text(summary_text + "\n", encoding="utf-8")
        log(f"Report written: {args.report_path}")
    except Exception as e:
        log(f"WARN: failed to write report to {args.report_path}: {e}")
```

---

## 附：未决问题（供主公裁决）

1. **`--rate-limit-ms` 默认值**：当前 200ms + 串行 Lock 下，理论下限 77s。可否下调到 50ms（实测 fxbaogao 是否有更激进 QPS）？建议青龙 smoke test 时试 `--rate-limit-ms 50` 看 server 500 频率。
2. **报告级并行是否开启**：单 keyword 命中报告数 1-10，再开 ThreadPoolExecutor 复杂度↑、收益小。**不建议启用**。若主公坚持，方案补在 sweep_keyword 内 `for report in reports` 包一个 `ThreadPoolExecutor(max_workers=3)`。
3. **是否替换为 `ProcessPoolExecutor`**：fxbaogao 是 subprocess（独立进程），ProcessPool 会双层进程嵌套，fd / 启动成本反而高。**不建议**。
4. **青龙是否需读 v2 方案**：`~/.hermes/plans/finance-industry-wiki-supplement-20260622.md` 含 6 重门 + append-only 设计意图。青龙执行前花 2min 过一遍 §6.1 即可，不需要重读全文。

---

## 回执

- **方案文件**：`/Users/loyuruan/.hermes/plans/finance-industry-sweep-parallelize-20260622.md`（本文档）
- **关键决策点**：
  1. 两层 ThreadPoolExecutor（industry=7 × keyword=5 = 35 路），report 底层保持顺序
  2. 全局 4 个 Lock（PRINT / MD5 / WRITE / RATE_LIMIT）协调并发安全；rate-limit sleep 串行化保 server 友好
  3. dry-run 报告双写 stdout + `--report-path` 文件，防止上次 timeout 丢报告
- **青龙 Brief 摘要**：见 §6（修改 5 个函数 + smoke test + 全跑 dry-run + review_gate + commit + 飞书回报模板）
- **未决问题**：见"附"——rate-limit-ms 默认是否下调、报告级并行是否启用、是否换 ProcessPool