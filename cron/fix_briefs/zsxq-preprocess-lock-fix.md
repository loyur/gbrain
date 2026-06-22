# Fix Brief: zsxq cron preprocess_lock 串行等锁导致 420s 超时

你是 **青龙 qinglong** profile 的执行角色。请修复 zsxq 抓取 cron 抓取时 `preprocess_lock` 串行等锁导致 420s 超时被杀的问题，并**单独 commit**。

## 问题
- 现象：今天 (2026-06-22) 4 次 zsxq 抓取 cron 中 **2 次 420s 超时被 kill**（00:00:53, 08:00:05），2 次成功（11:40:57, 16:00:35）
- 业务后果：09:04 那条基业长青春风（特斯拉光伏设备海关通过 / 磷化铟衬底切割对接三家头部衬底厂商）**未被入库**
- 详细 cron 摘要：`/Users/loyuruan/.hermes/logs/system_crontab/crawl-01-midnight.log` + `crawl-02-morning.log` 末尾都显示：
  ```
  zsxq       degraded 420s
  jiuyan     degraded 420s
  eastmoney_news degraded 420s   (midnight)
  eastmoney_report/fxbaogao degraded 301s   (morning)
  jinfutou_zsxq ok 87-92s         ← 不依赖 preprocess_lock
  ```

## 根因（已确认）
1. **zsxq 抓取阶段 5 次串行获取 preprocess_lock**（每次一条 topic → 一次 lock），每次等锁 18.7+31.6+88.4+55.9+36.1 = **230.7 秒 ≈ 3.85 分钟**，加上抓取正好被 420s 杀掉
2. **wrapper 已升级但 lock 调用未 gate**：`/Users/loyuruan/.hermes/scripts/cron/no_agent/crawl-XX.sh` 已设 `SF_CRAWLER_PREPROCESS_ENABLED=0` 和 `SF_CRAWLER_PREPROCESS_BATCH_BACKEND=xunfei`，但 `data/crawlers/llm_preprocess.py:968 _preprocess_lock()` 的调用点（L515、L682）**没有被这个环境变量分流**
3. **全局锁路径** `/tmp/hermes-crawler-8b-preprocess.lock`（由 `SF_CRAWLER_PREPROCESS_LOCK_PATH` / `SF_8B_PREPROCESS_LOCK_PATH` 控制），单一 fcntl.flock，多进程/多 batch 串行排队
4. **错误现象**：`preprocess_lock acquired after wait pid=28771 wait_ms=88413.1`（88 秒）等锁日志反复出现，5 次加和 ~250s 已远超单次 zsxq 的 60s page timeout

## 任务步骤

### 1. 定位（已知入口，给出读源码路径）
- **主文件**：`/Users/loyuruan/.hermes/skills/SupremeFormless/data/crawlers/llm_preprocess.py`
  - L515、L682：`with _preprocess_lock():` 调用点
  - L968-1011：`_preprocess_lock()` 实现（fcntl.flock 全局锁）
  - L135-136：`LOCK_PATH` 默认 `/tmp/hermes-crawler-8b-preprocess.lock`
- **wrapper 路径**：`/Users/loyuruan/.hermes/scripts/cron/no_agent/crawl-0[1-5]-*.sh`
- **wrapper 已设 env**：`SF_CRAWLER_PREPROCESS_ENABLED=0 SF_CRAWLER_PREPROCESS_BATCH_BACKEND=xunfei`

### 2. 修复方案（推荐 A+B 组合，单 commit 内做）

#### 方案 A：让 `SF_CRAWLER_PREPROCESS_ENABLED=0` 真正生效（最关键）
- 修改 `_preprocess_lock()` 为 contextmanager 时，**先读 `os.environ.get("SF_CRAWLER_PREPROCESS_ENABLED", "1")`**：
  - 当值为 `"0"` / `"false"` / `"no"`：直接 yield，不获取文件锁（noop 锁）
  - 当值为 `"1"` / 默认：保持现有 flock 行为
- 调用点（L515、L682）无需改动，wrapper env 即可生效
- 验证：`SF_CRAWLER_PREPROCESS_ENABLED=0` 时 zsxq 抓取 log 中**不再出现 `preprocess_lock acquired after wait` 行**（或 wait_ms ≤ 1ms 的 debug 行）

#### 方案 B：per-batch 共享锁（彻底消除串行）
- 看 L515、L682 调用上下文：每次进入 `_preprocess_lock()` 是否对应一批 topic？还是一条 topic？
- 如果是 per-topic：把锁上移到 batch 边界（外层循环外加 `with _preprocess_lock():`），5 次锁合并为 1 次
- 如果是 per-batch：保持现状但增大 timeout
- 推荐做：A 优先（环境变量 gate），如果结构允许再叠加 B（batch 共享）

#### 方案 C（兜底，不推荐单独采用）：降低单锁等锁超时
- 当前 `_preprocess_lock()` 是阻塞锁（无 timeout），靠外层 420s 兜底
- 如果 A+B 都不做，可加 `fcntl.flock(LOCK_EX | LOCK_NB)` + 自旋重试 + 上限
- **不推荐**：与现有设计冲突大，且治标不治本

### 3. Fresh verification

跑以下命令验证（每条都期望 SUCCESS）：

```bash
# 1. 单元验证 lock gate 生效
cd ~/.hermes/skills/SupremeFormless
SF_CRAWLER_PREPROCESS_ENABLED=0 ./venv/bin/python -c "
from data.crawlers.llm_preprocess import _preprocess_lock
import time
with _preprocess_lock():
    print('OK: gate 生效（未获取真实文件锁）')
"
# 期望：wait_ms < 1ms，无 fcntl 调用

# 2. 默认行为不变（仍然有锁）
unset SF_CRAWLER_PREPROCESS_ENABLED
./venv/bin/python -c "
from data.crawlers.llm_preprocess import _preprocess_lock
import os, time
# 同时启两个进程抢锁验证
import multiprocessing as mp
def worker():
    with _preprocess_lock():
        time.sleep(2)
        print('worker got lock')
p = mp.Process(target=worker); p.start(); time.sleep(0.2)
t0=time.monotonic()
with _preprocess_lock():
    print(f'main waited {time.monotonic()-t0:.2f}s')
p.join()
"
# 期望：main 等 ~2s，证明锁仍然有效

# 3. 跑一次 zsxq 抓取（带 env）
SF_CRAWLER_PREPROCESS_ENABLED=0 ./venv/bin/python -m data.crawlers.zsxq_cli_crawler --group 15285211418852 --limit 5 --dry-run 2>&1 | grep -i 'preprocess_lock\|acquired\|TIMEOUT\|success'
# 期望：无 'acquired after wait'（或仅 debug 级）

# 4. 完整 wrapper 跑一次（推荐非 cron 时段）
SF_CRAWLER_PREPROCESS_ENABLED=0 SF_CRAWLER_PREPROCESS_BATCH_BACKEND=xunfei \
  CRAWLER_TIMEOUT_SEC=300 CRAWLER_TIMEOUT_ZSXQ_SEC=600 CRAWLER_BROWSER_TIMEOUT_SEC=600 \
  CRAWLER_SHELL_TIMEOUT_SEC=900 CRAWLER_FORWARD_TIMEOUT_SEC=300 \
  ./scripts/crawling/run_all_cron_launcher.sh crawl-01-midnight 2>&1 | tail -30
# 期望：zsxq status=ok，时长 < 60s（不再 420s）
```

### 4. 走门禁
跑 `~/.hermes/scripts/review_gate.sh`，**无阻断 findings 才继续**。

### 5. 单独 commit
- commit message: `fix(zsxq-cron): honor SF_CRAWLER_PREPROCESS_ENABLED gate in _preprocess_lock`
- 必须**单独一个 commit**，不要混入其他变更
- commit 后 `git status` 干净

## 边界与约束
- ✅ 只动 `data/crawlers/llm_preprocess.py`（必要时加 per-batch 共享锁）
- ❌ **不要改** `scripts/cron/no_agent/crawl-XX.sh` wrapper（env 已设好）
- ❌ **不要改** `jobs.json` / cron schedule
- ❌ **不要新增** env var（按 `rules/gates.md` 行为配置走 config）
- ❌ **不要动** zsxq_cli_crawler.py 业务抓取逻辑
- ✅ 最小改动：≤30 行 + ≤2 个函数
- ✅ 中文回复
- ✅ 默认静默

## 产出（精简回报，默认静默）

1. commit SHA（一行）
2. 状态关键词：`DONE` / `DONE_WITH_CONCERNS` / `BLOCKED`
3. 如 BLOCKED：阻塞原因 + 所需确认（精简）
4. 如 DONE_WITH_CONCERNS：concerns 1-3 行

**不要回报**：完整 diff、log 尾巴、命令输出——这些在 commit / 终端历史里。

如果遇到不显然根因 / 跨模块副作用（影响其他 5 个爬虫），升级朱雀方案，不要硬猜。
