# rainevo-sync-stock-themes cron 优化方案

## 0. 调研依据

本方案基于只读检查：
- cron 定义：`/Users/loyuruan/.hermes/cron/jobs.json`
- shell wrapper：`/Users/loyuruan/.hermes/skills/rainevo/cron/sync_stock_themes.sh`
- 薄包装：`/Users/loyuruan/.hermes/scripts/cron/rainevo_sync_stock_themes.sh`
- Python 核心逻辑：`/Users/loyuruan/.hermes/skills/rainevo/wiki_manager/sync_stock_themes.py`
- 运行日志：`/Users/loyuruan/.hermes/logs/rainevo_sync_themes.log`
- cron 输出：`/Users/loyuruan/.hermes/cron/output/3af2012c1e87/*.md`
- Hermes no_agent 实现：`/Users/loyuruan/hermes-agent/cron/scheduler.py`
- macOS unified log 在 `2026-06-25 16:20-16:31` 窗口的只读查询

未修改代码，未运行同步脚本，未触发 cron job。

---

## 1. 根因评估

### 1.1 依赖与执行环境

现状：

- `sync_stock_themes.sh` 默认：
  - `PYTHON="${SYNC_THEMES_PYTHON:-$WORKSPACE/skills/SupremeFormless/venv/bin/python3}"`
  - 即默认绑定 SupremeFormless venv。
- 当前只读验证结果：
  - `skills/SupremeFormless/venv/bin/python3`：Python 3.14.5，当前能找到 `tushare`
  - `skills/rainevo/venv/bin/python3`：不存在
  - `hermes-agent/venv/bin/python3`：无 `tushare`
  - `/opt/homebrew/bin/python3`：当前能找到 `tushare`

判断：

- 16:18 的直接失败是 `ModuleNotFoundError: No module named 'tushare'`。
- 但“SupremeFormless venv 永久没有 tushare”在当前状态下不成立：当前该 venv 已能 import tushare。
- 更准确的根因是：脚本对“业务依赖安装在哪个 Python”没有所有权边界，依赖了 SupremeFormless venv 这个跨 skill 环境；一旦 venv 被重建、pip 操作并发、pycache/site-packages 瞬态不一致、或用户临时切 Python，就会出现不可预期导入失败。
- 已存在的 `venv-transient-import-failure.md` 也把本案例记录为“tushare 当前可导入，但 cron 曾瞬态 import 失败”。

结论：依赖根因不是 Python 代码逻辑，而是运行环境归属错误 + 无预检/无重试。`sync_stock_themes.py` 属于 `skills/rainevo/`，长期不应默认绑到 `skills/SupremeFormless/venv/`。

### 1.2 SIGTERM 根因

证据：

- cron output `2026-06-25_16-30-18.md`：
  - `/Users/loyuruan/.hermes/skills/rainevo/cron/sync_stock_themes.sh: line 45: 4348 Terminated: 15 "$PYTHON" -m skills.rainevo.wiki_manager sync-themes --apply --refresh-cache --json ...`
- Hermes no_agent 当前实现：`scheduler.py` 使用 `subprocess.run(..., timeout=_get_script_timeout())`。
- 当前配置：`~/.hermes/config.yaml` 中 `cron.script_timeout_seconds: 14400`。
- 只读导入验证 `_get_script_timeout()` 解析结果：14400 秒。
- job 自身 `payload.timeoutSeconds: 1200` 存在于 `jobs.json`，但当前 `scheduler.py` 不读取 job payload 的 timeout；真正生效的是全局 `cron.script_timeout_seconds`。
- 若是 `subprocess.run` timeout，Hermes 应输出 `Script timed out after 14400s: ...`；实际是 bash 报子进程收到 `SIGTERM(15)`，然后 wrapper 按非零退出记录 FAILED。
- macOS unified log 16:29:30-16:30:18 显示 PID 4348 持续发 DNS 查询，16:30:18 XPC/DNS 连接因进程退出而失效；未查到 jetsam/OOM 记录。
- 同窗口有 `amfid/syspolicyd` 对 SupremeFormless venv / psycopg dylib 的签名评估日志，但没有明确“阻止/杀死 PID 4348”的记录，且这些日志更像是 16:30 附近另一个 Python 进程启动触发的 Gatekeeper 评估。

判断：

- 可以排除“当前 Hermes no_agent timeout 导致 8 分钟杀进程”。当前有效 timeout 是 14400 秒，不是 8 分钟，也不是默认 120 秒。
- 可以基本排除 OOM/jetsam：未见对应日志。
- launchd 没有直接显示对 PID 4348 的 kill 事件。
- syspolicyd/amfid 在窗口内有噪声，但未证明是 SIGTERM 发送方；更可能是并发 Python 进程启动时的签名扫描噪声。
- 精确 SIGTERM 发送方无法从现有日志完全追溯；建议后续加 wrapper 级 instrumentation 捕获 `TERM` trap、父进程、时间点、子 PID。

结论：SIGTERM 是外部信号，不是当前 cron no_agent 超时；最可靠的工程修复不是猜 sender，而是让 refresh 阶段可恢复、缓存原子且可校验、并把长任务拆出 apply 路径。

### 1.3 缓存写入时序

证据：

当前缓存文件：

- `state/rainevo/tushare_ths_members.json`
  - 概念数：303
  - 结构异常：0
  - mtime：2026-06-25 16:12:58 +0800
- `state/rainevo/tushare_ths_members.json.tmp`
  - 概念数：250
  - mtime：2026-06-25 16:28:58

判断：

- 第三次 16:41 复用的 303 完整缓存并不是 16:22 那次 SIGTERM 前 replace 出来的；它更可能来自 16:10 那次手动/前次运行，虽然日志只显示到 150/303，但缓存文件 mtime 与内容表明它已经成功写出了 303 个概念。
- 16:22 那次 refresh 在 `.tmp` 写到 250/303 后被 SIGTERM，留下了部分 tmp 文件，但没有 replace 正式缓存。
- 当前实现 refresh 时每 50 个写 tmp，最后 `write_target.replace(CACHE_FILE)`。这比直接写正式文件好，但缺少：
  - `.tmp` 清理
  - 完整性 manifest
  - “303 是否等于当次 ths_index 总数”的校验
  - 写入完成前被 SIGTERM 时的明确状态文件

结论：本次正式缓存未被污染，但当前机制无法证明未来不会复用不完整缓存；需要引入 cache schema/metadata/complete 标志和校验。

### 1.4 锁/并发

现有锁：

- `mkdir "$LOCK_PATH"` 获取锁。
- mkdir 是 POSIX 原子操作；并发抢锁时可靠。
- 失败则输出 `skipped, another run is active` 并 `exit 0`。

判断：

- 16:22:56 的“another run is active”说明同一脚本有第二个入口同时被调用；不等价于证明同一个 scheduler tick 重复调度。
- 由于没有对应的 `cron/output/3af2012c1e87/2026-06-25_16-22-56.md`，该次 skip 也可能来自手动触发/其他 wrapper，而非正式 cron 输出。
- 锁本身可靠；问题是：
  - skip 用 exit 0，容易让上层把重叠调用当成功；
  - 锁目录没有 owner/pid/start_time 元信息；
  - 如果进程崩溃留下 stale lock，当前只会永远 skip，除非人工清理；
  - 没有“同一 job 已在运行则不触发下一次”的调度层互斥，只有业务脚本层互斥。

结论：锁机制底层可靠，但可观测性与 stale/skip 语义不足。

### 1.5 性能瓶颈

核心瓶颈是 refresh：

- `pro.ths_index()` 一次获取 303 个概念。
- 每个概念串行调用 `pro.ths_member(ts_code=tc)`。
- `CALL_INTERVAL=0.12`，理论 sleep 约 36 秒；实际 8 分钟主要来自网络/API延迟、重试和 tushare 服务端响应。
- apply 阶段遍历 2851 个 wiki 文件，本次 16:41 no-refresh 秒级完成，说明 apply 不是主要瓶颈。

结论：优先优化 refresh，而不是先并行化 frontmatter apply。

---

## 2. 优化选项 A/B/C

### 选项 A：小修稳态化（低风险补丁）

内容：

1. `sync_stock_themes.sh` 加 Python 依赖预检：`import tushare`、打印 Python 路径和 tushare 路径。
2. 加 3 次有限重试，专门覆盖 transient import/network failure。
3. 对 `TERM/INT` 加 trap，记录收到信号、子 PID、锁状态、tmp 状态。
4. 锁目录写入 `pid`、`started_at`、`cmd`，skip 时打印 owner。
5. skip 是否仍 exit 0 需决策；建议 cron 正式运行中保持 0，但写清 `skipped` JSON，手动运行可设 `STRICT_LOCK=1` 返回 75。
6. refresh 前清理过旧 `.tmp`；完成后删除 `.tmp`。
7. Python 缓存写 metadata：`concept_total`、`fetched_count`、`completed: true`、`created_at`、`source`。

优点：

- 改动小，最快降低告警和误判。
- 不改变 job 结构和调度方式。
- 对现有周一 02:30 兼容。

缺点：

- 仍然每 7 天在调度窗口做长 refresh。
- SIGTERM 如果再次发生，仍可能当周无法更新，只是更容易诊断。
- 依赖归属问题没有彻底解决，除非同时指定稳定 Python。

适用：立即止血。

### 选项 B：拆分 refresh / apply（推荐）

内容：

拆成两个阶段/两个脚本/两个 cron：

1. refresh job：只拉 tushare 概念成员，写入新缓存版本。
   - 输出：`state/rainevo/tushare_ths_members.<timestamp>.json`
   - 通过校验后，原子更新 `tushare_ths_members.json` symlink 或 replace 正式文件。
   - 失败不触碰正式缓存。
2. apply job：只读取最后一个 `completed=true` 的缓存，回填 wiki frontmatter。
   - 默认不访问 tushare。
   - 若缓存过旧，输出告警，但不在 apply 内临时 refresh。
3. 调度建议：
   - refresh：周日 23:30 或周一 01:30，或每日低频检查但只有过期才刷新。
   - apply：周一 02:30，要求缓存完整；如果 refresh 失败，则复用上次完整缓存并告警。
4. 手动补偿：提供 `SYNC_THEMES_STAGE=refresh|apply|both` 或两个脚本。

优点：

- 把长网络任务与短文件写入解耦。
- refresh 失败不影响 apply 的幂等执行。
- 缓存完整性可以独立验证。
- 符合“缓存是正式输入，不是中间副作用”的设计。

缺点：

- 需要新增一个 cron job 或改现有 job 的调度关系。
- 多一个状态文件/manifest，需要维护。
- 首次落地要设计清楚告警语义。

适用：生产级稳定方案。

### 选项 C：换数据/并行加速 refresh（性能优先）

内容：

1. 使用 tushare 批量接口替代 303 次 `ths_member`（若有可用接口）。
2. 或以小并发（如 3-5 worker）并行拉取 `ths_member`，全局限速 + 指数退避。
3. 增量刷新：比较 `ths_index()` 列表，只拉新增/变更概念；保留旧概念成员。
4. 对失败概念保留上次成功值，记录 `stale_concepts`。

优点：

- refresh 可从 8 分钟降到更短。
- 减少 SIGTERM 暴露窗口。
- 对每年 52 次全量刷新更友好。

缺点：

- 并发可能触发 tushare 限流或封禁。
- 批量接口可用性需确认。
- 增量判断概念成员是否变更并不天然可靠，可能漏更新。

适用：B 稳定后再做的性能优化。

### 选项 D：后台长任务/外部队列

内容：refresh 由后台进程或持久队列运行，cron 只检查 refresh 结果。

优点：长任务不会阻塞 cron tick。

缺点：复杂度高，引入进程生命周期、日志、失败恢复、重复任务去重等问题。对本场景过重。

结论：不建议作为第一阶段。

---

## 3. 推荐方案

推荐采用“B 拆分 refresh/apply + A 的稳态化保护”，C 作为后续性能优化。

核心原则：

- apply 永远不临时访问 tushare。
- refresh 永远不直接污染正式缓存。
- 正式缓存必须带 `completed=true` 和数量校验。
- cron 超时不是本次根因，不要用“单纯拉长 timeout”当修复。
- Python 环境归属必须固定，不再隐式依赖 SupremeFormless venv。

### 3.1 修改清单

#### 文件 1：`skills/rainevo/cron/sync_stock_themes.sh`

建议修改：

1. 增加模式：
   - `SYNC_THEMES_MODE=apply` 默认
   - `SYNC_THEMES_MODE=refresh`
   - `SYNC_THEMES_MODE=both` 仅手动使用，不建议 cron 默认
2. Python 解释器：
   - 优先 `SYNC_THEMES_PYTHON`
   - 其次使用一个明确的 rainevo 运行时，例如 `skills/rainevo/.venv/bin/python3` 或 `/opt/homebrew/bin/python3`
   - 不再默认 SupremeFormless venv
3. 增加预检：
   - 打印 `python executable`
   - 打印 `tushare.__version__` 和 `tushare.__file__`
   - import 失败时明确退出，并进入有限重试
4. 增加 `trap TERM INT`：
   - 日志写：信号、父 PID、子 PID、运行耗时、tmp cache path、lock owner
5. 锁目录写元信息：
   - `$LOCK_PATH/pid`
   - `$LOCK_PATH/started_at`
   - `$LOCK_PATH/mode`
   - `$LOCK_PATH/python`
6. stale lock 处理：
   - 如果锁中 pid 不存在且锁超过阈值，例如 6 小时，清理并继续
   - 如果 pid 存在，skip 并输出 owner 信息
7. refresh/apply 分支：
   - refresh 模式调用 Python `--refresh-cache --cache-only --json`
   - apply 模式调用 Python `--apply --no-refresh --json`

#### 文件 2：`skills/rainevo/wiki_manager/sync_stock_themes.py`

建议修改：

1. CLI 参数新增：
   - `--cache-only`：只刷新缓存，不 process wiki
   - `--no-refresh`：禁止访问 tushare；缓存不存在/不完整直接失败
   - `--cache-max-age-days N`
   - `--allow-stale-cache`：apply 可用过期但完整缓存，并标注 warning
2. 缓存格式升级：
   - 当前是 `{ts_code: {name, members}}`
   - 建议改为 envelope：
     - `schema_version: 2`
     - `created_at`
     - `concept_total`
     - `fetched_count`
     - `completed: true`
     - `errors`
     - `data: {...}`
   - 兼容读取旧 schema v1。
3. 写入策略：
   - refresh 写 `tushare_ths_members.json.tmp.<pid>`，不要复用固定 `.tmp`
   - 完成校验后 `os.replace(tmp, cache)`
   - finally/trap 尽量清理本次 tmp；遗留 tmp 可按 mtime 清理
4. 完整性校验：
   - `completed == true`
   - `fetched_count == concept_total`
   - `len(data) == concept_total`
   - 每个 entry 有 `name` 和 `members: list`
5. 失败策略：
   - 单个概念失败：记录 errors；是否允许完成需要配置。推荐默认“有错误则 refresh 失败，不替换正式缓存”。
   - 如果要容忍错误，则必须把 `errors` 写进 metadata，并在 apply 输出 warning。
6. process 优化：
   - 当前不是主瓶颈，先不做并发写。
   - 可小优化为只读匹配到 mapping 的文件；但保持简单优先。

#### 文件 3：`scripts/cron/rainevo_sync_stock_themes.sh`

建议修改：

- 保持薄包装，只转发。
- 可增加注释说明：正式 cron 默认 apply，不负责 refresh。

#### cron job 修改

现有 job `3af2012c1e87`：

- 保留 name：`rainevo-sync-stock-themes`
- schedule 仍 `30 2 * * 1`
- mode 改为 apply-only：环境变量或脚本默认 `SYNC_THEMES_MODE=apply`
- delivery errors 或有输出时投递均可；建议 apply 输出 JSON summary。

新增 job：

- name：`rainevo-refresh-stock-themes-cache`
- schedule：建议 `30 1 * * 1` 或 `30 23 * * 0`
- script：可复用同一个薄包装，但环境变量 `SYNC_THEMES_MODE=refresh`
- timeout：无需改全局；当前全局 14400 秒足够
- delivery：errors；成功可 silent 或输出简短 summary

#### Python 环境

推荐两步：

1. 短期：显式使用当前能 import tushare 的 `/opt/homebrew/bin/python3` 或 SupremeFormless venv，并加预检日志。
2. 长期：创建/维护 `skills/rainevo/.venv/`，把 `tushare` 和该脚本所需依赖安装在 rainevo 自己的 venv，脚本默认指向它。

不建议长期依赖 `hermes-agent/venv`，因为 agent venv 是 Hermes 自身运行环境，不应混业务依赖。

---

## 4. 验证方式

### 4.1 静态验证

1. 检查 Python 环境：
   - `SYNC_THEMES_PYTHON -c 'import tushare, sys; print(sys.executable, tushare.__version__, tushare.__file__)'`
2. 检查脚本默认 Python 不再指向 SupremeFormless venv。
3. 检查 `sync_stock_themes.py --help` 出现：
   - `--cache-only`
   - `--no-refresh`
   - `--cache-max-age-days`
4. 检查 cron 定义：
   - apply job：周一 02:30
   - refresh job：早于 apply
   - 二者不共用“refresh+apply”模式

### 4.2 缓存验证

1. refresh 后检查正式缓存：
   - `schema_version == 2`
   - `completed == true`
   - `fetched_count == concept_total`
   - `len(data) == concept_total`
   - `errors == []` 或 warning 可解释
2. 检查无固定残留：
   - 不应长期存在 `tushare_ths_members.json.tmp`
   - 若存在 `*.tmp.<pid>`，mtime 超过阈值可清理
3. 模拟中断：
   - 在 refresh 中途发送 TERM
   - 预期正式缓存不变，tmp 留下或被清理，日志写明收到 TERM

### 4.3 cron 验证

1. 手动触发 refresh job 一次：
   - 预期只生成缓存，不写 wiki。
2. 手动触发 apply job 一次：
   - 预期不访问 tushare，只读缓存；输出覆盖率和变更数。
3. 并发触发 apply 两次：
   - 第二次应输出 lock owner 信息。
   - 根据决策返回 0 或 75，但 cron 文档要明确。
4. 查看 cron output：
   - 失败时包含 stderr/stdout 和脚本日志路径。
   - 成功时有 JSON summary。

### 4.4 性能验证

记录三项耗时：

- refresh 总耗时
- apply 总耗时
- 读取/写入 wiki 文件数量

验收阈值建议：

- apply-only：目标 < 30 秒。
- refresh：允许 10-15 分钟，但必须可恢复且不污染正式缓存。
- refresh SIGTERM 后下一次 refresh 可重新开始或断点续传，正式缓存仍完整。

---

## 5. 风险与回滚

### 风险 1：拆分 cron 后 refresh 没跑，apply 使用旧缓存

影响：题材 tags 一周未更新，但不会写坏 wiki。

缓解：apply 输出 cache age；超过阈值时 Feishu 告警。

回滚：把现有 job 恢复为 `SYNC_THEMES_MODE=both` 或恢复旧脚本版本。

### 风险 2：缓存 schema v2 引入兼容问题

影响：旧缓存无法读取，apply 失败。

缓解：Python 读取层兼容 v1 `{ts_code: ...}` 格式。

回滚：删除 v2 envelope 读取逻辑，恢复直接读取 v1；或保留 `--legacy-cache`。

### 风险 3：改 Python 环境导致新依赖缺失

影响：`skills.rainevo.wiki_manager` 或 tushare import 失败。

缓解：shell 预检一次性验证 `tushare`、`skills.rainevo.wiki_manager`。

回滚：设置 `SYNC_THEMES_PYTHON=/Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python3` 临时恢复。

### 风险 4：TERM trap 处理不当导致锁未释放

影响：后续运行一直 skip。

缓解：trap 中只做日志和清理；stale lock 以 pid 存活 + mtime 双条件判断。

回滚：删除增强锁逻辑，恢复原 `mkdir/rmdir`。

### 风险 5：并发 refresh/apply 读写冲突

影响：apply 读到正在写的缓存。

缓解：refresh 永远写 tmp + `os.replace`；apply 只读正式缓存；不要读 tmp。

回滚：apply 强制使用上一个备份缓存版本。

### 风险 6：并行/增量优化触发 tushare 限流

影响：refresh 失败或 token 被限。

缓解：第一阶段不并行；并行作为第二阶段，默认 worker=1，逐步增加。

回滚：把 worker 改回 1，恢复串行。

---

## 6. 最终建议

执行顺序建议：

1. 先做 A 的稳态化：预检、重试、TERM trap、锁元信息、tmp 清理。
2. 同步做 B 的拆分：新增 refresh-only job，现有 job 改 apply-only。
3. 缓存 schema 升级并兼容旧缓存。
4. 稳定一周后，再评估 C：小并发或增量 refresh。

不建议的做法：

- 不建议只把 timeout 拉长：当前有效 timeout 已是 14400 秒，本次不是 no_agent timeout。
- 不建议把 refresh 放后台让 cron 立即返回：会失去可观测性，且更难处理锁和失败。
- 不建议长期使用 SupremeFormless venv：跨 skill 依赖边界不清。
- 不建议 apply 阶段在缓存过期时自动 refresh：这正是本次风险耦合点。
