# refine 管道根因研究 + 优化方案（2026-06-27）

终态：ROOT_CAUSE_FOUND

## 0. 取证范围与约束

本次按朱雀边界只读排查，未修改 provider/key/cron/system crontab/wiki/memory/runtime record，未 commit，未执行修复。

已核对：
- `/Users/loyuruan/.hermes/scripts/postcrawl_refine.py`
- `/Users/loyuruan/.hermes/cron/jobs.json`
- `/Users/loyuruan/.hermes/cron/jobs.runtime.json`（旧/非权威，仅参考）
- `/Users/loyuruan/.hermes/scripts/cron/no_agent/postcrawl-refine-crawl-01.sh` ~ `05.sh`
- `/Users/loyuruan/.hermes/state/refine/marker.json`
- `/Users/loyuruan/.hermes/logs/cron/no_agent/postcrawl-refine-03_20260626_120008.log`
- `/Users/loyuruan/.hermes/logs/cron/no_agent/postcrawl-refine-04_20260626_162046.log`
- `/Users/loyuruan/.hermes/logs/cron/no_agent/postcrawl-refine-05_20260626_202523.log`
- `/tmp/postcrawl_refine_run.log`
- `/tmp/hermes-postcrawl-refine.lock`
- `.env` / `profiles/zhuque/.env` / `skills/SupremeFormless/.env` 的 key 存在性（只输出 present/absent/长度/sha8，不泄露值）
- `/Users/loyuruan/.hermes/auth.json` 中 `credential_pool.zai` 的 base_url/token 结构（不泄露 token）
- DB `news_data` 只读统计与路径复现

注意：本机 live `date` 显示 `2026-06-27 00:11:29 CST +0800`，与 brief 标题的 `08:30 CST` 不一致。以下结论以 live 取证状态 + 用户给定日志为准。

## 1. 根因（每条带证据）

### 1.1 LLM 不可用根因

结论：不是“key 全部缺失”。实际是：key/token 存在，provider/API 被调用后没有产生可用 content，导致摘要函数返回 None；glm-4.7 还存在超时/HTTP 400。当前脚本没有 provider healthcheck / circuit breaker，所有失败会在每条 item 上重复发生。

证据：

1. key/token 存在性：
   - `/Users/loyuruan/.hermes/.env`：`XUNFEI_API_KEY` present，`DEEPSEEK_API_KEY` present，`GLM_API_KEY` present，`ZHIPU_API_KEY` present。
   - `/Users/loyuruan/.hermes/profiles/zhuque/.env`：同样 present。
   - `/Users/loyuruan/.hermes/skills/SupremeFormless/.env`：只有 `ZHIPU_API_KEY` present；但脚本 `_load_env_var()` 会再读 workspace root `.env`，所以 XUNFEI/DEEPSEEK 不缺。
   - `/Users/loyuruan/.hermes/auth.json`：`credential_pool.zai[0].base_url == https://open.bigmodel.cn/api/coding/paas/v4`，`access_token` present，长度 49。

2. `postcrawl_refine.py` 调用逻辑：
   - `classify_difficulty()`：`skip_llm` 仅在 `_preprocess.summary` 存在；否则 `<200 easy`，`<1000 medium`，`>=1000 hard`。
   - `call_llm_summary()`：
     - easy -> 讯飞 `astron-code-latest`
     - medium -> zai coding endpoint `glm-4.7`
     - hard/fallback -> `deepseek-v4-flash`
   - `_urllib_chat_completion()` 只接受 `choices[0].message.content.strip()`；空字符串即返回 None。

3. 日志证据：
   - 讯飞：大量 `model=astron-code-latest returned no content`，随后 `讯飞 call returned no result, falling back`。
   - deepseek：大量 `model=deepseek-v4-flash returned no content`。
   - glm-4.7：多次 `glm-4.7 call failed: The read operation timed out, falling back`，且出现 `HTTP Error 400: Bad Request`。

模型级归因：

- 讯飞 `astron-code-latest`：key 缺失/401 不是主因；API 返回 chat completion 对象但 `message.content == ""`。根因是该模型/endpoint 对当前短摘要请求实际产出空内容，或请求参数组合不兼容但未以错误码暴露。
- deepseek `deepseek-v4-flash`：同样不是 key 缺失/401；API 返回 completion 对象但 content 为空。作为 fallback 也不可用。
- glm-4.7 via zai coding plan：token/base_url 存在；失败形态是 60s read timeout 与 HTTP 400。更像 endpoint/model/请求体兼容性问题（例如 coding endpoint 对 `glm-4.7`、`reasoning_effort: none`、或当前参数不稳定），不是单纯 token 缺失。

影响：

- LLM 全部不可用不会阻止写文件，因为 `write_macraw_file()` 会用 `llm_summary or lp.summary or "(无摘要)"`。
- 但会极大拖慢处理速度，并产生大量空摘要/无摘要内容。
- 更严重的是脚本先调 LLM 再检查目标文件是否重复，重复文件也会浪费 LLM 调用。

### 1.2 refine-01/02 从未运行的调度层根因

结论：当前配置不是 disabled/script missing；两个 job 是 enabled/no_agent 且 script 路径正确。它们“从未运行”的直接原因是 cron 状态里 `last_run_at=null` 且 `next_run_at` 被设为未来时间，scheduler 当前不会补跑历史 missed run；Hermes recurring cron 对超过 grace 的 missed run 会 fast-forward 到下一次，而不会执行补偿，也不会写 last_run_at。

证据：

- `jobs.json` 当前状态：
  - `refine-crawl-01-midnight`：enabled True，`schedule.expr=35 3 * * *`，`tz=Asia/Shanghai`，`no_agent=true`，script `cron/no_agent/postcrawl-refine-crawl-01.sh`，`next_run_at=2026-06-27T03:35:00+08:00`，`last_run_at=null`。
  - `refine-crawl-02-morning`：enabled True，`schedule.expr=20 8 * * *`，script `cron/no_agent/postcrawl-refine-crawl-02.sh`，`next_run_at=2026-06-27T08:20:00+08:00`，`last_run_at=null`。
- `scripts/cron/no_agent/postcrawl-refine-crawl-01.sh` / `02.sh` 存在，结构与 03/04/05 同类，非缺文件。
- `/Users/loyuruan/.hermes/logs/cron/no_agent` 未找到 01/02 日志，`cron/output/refine-crawl-01-midnight` 与 `cron/output/refine-crawl-02-morning` 目录不存在，说明确实未被 `run_one_job -> save_job_output` 处理。
- Hermes scheduler 代码：`cron/jobs.py::_get_due_jobs_locked()` 对 recurring jobs 若 `now - next_run_at > grace`，会 `compute_next_run(schedule, now)` 并 `continue`，即跳过这次 stale run、只推进下一次；不会执行、不会更新 `last_run_at`。

因此：

- 01/02 的 job 定义本身看起来正确。
- 问题在运行状态/调度语义：missed windows 不补跑，且 job 状态已经被推进到未来但 last_run 仍为空。
- 若需要“创建/修复后立刻确认可运行”，必须手动触发一次或临时设置一次性验证 job；不能仅等待 daily cron 状态自证。

### 1.3 refine-04 500 条全 skipped 的根因

结论：不是文件名生成异常，也不是 LLM 挂死导致 `write_macraw_file()` 不返回 Path；根因是这 500 条对应的 macraw 文件已经存在。脚本仍然对每条重复 item 先跑 LLM，再在 `write_macraw_file()` 中发现 `filepath.exists()` 返回 None，于是 500 skipped；最后 marker 仍按 `max_processed_id` 推进到 4347。

证据：

- 复现 refine-04 fetch：`id > 3001 ORDER BY id LIMIT 500`，得到 500 条，id 范围 `3002..4347`。
- 复用 `route_category()`、`_clean_filename()` 和 filename 规则计算目标路径，500/500 目标文件已存在，missing=0。
- 500 条难度分布：easy 47，medium 389，hard 64；source 分布：知识星球 416，cls 84。
- `write_macraw_file()` line 453-454：`if filepath.exists(): return None`。
- 主循环 line 649-663：先 `call_llm_summary(item, difficulty)`，再 `write_macraw_file(...)`。
- 主循环 line 672-677：无论 written 还是 skipped，只要 fetched item 的 id 更大，最后都会 `marker.last_processed_id = max_processed_id`。

解释 17 分钟静默：

- 日志没有 `Written:` 是因为所有文件都重复。
- 17 分钟不是“写文件阶段挂死”，而是 500 条重复 item 仍在逐条做 LLM routing/fallback/timeout/rate lease，最后才全部判重 skipped。
- 这是顺序错误：duplicate check 应该在 LLM 前完成。

### 1.4 lock 残留 / refine-05 lock_held 根因

结论：lock 不是稳健的 OS advisory lock，而是 `/tmp/hermes-postcrawl-refine.lock` 的 `O_EXCL` 文件锁；没有 PID/heartbeat/owner 信息。长时间 LLM 处理 + wiki compile 都在锁内，任一长跑/崩溃/手动 backlog 都会阻塞后续 cron。`lock_held` 返回 exit 0，又让 cron last_status 显示 ok，掩盖了未运行。

证据：

- `postcrawl_refine.py`：
  - `LOCK_FILE = /tmp/hermes-postcrawl-refine.lock`
  - `acquire_lock()` 用 `os.O_CREAT | os.O_EXCL` 创建文件。
  - 若文件存在且 mtime > 7200s，直接 unlink 后递归 acquire；没有检查 PID 是否仍活着。
  - `release_lock()` 仅 unlink。
  - lock acquisition 失败时打印 JSON、`return 0`。
- `/tmp/hermes-postcrawl-refine.lock` 内容只有 `locked at ...`，无 PID/command。
- live `ps` 显示有两个 `postcrawl_refine.py --window manual-backlog --limit 30000` 进程仍在跑，说明当前 lock 并非一定是 refine-04 残留；它可能被手动 backlog 持有，或由 unsafe stale-unlink 造成多实例。
- 用户给定 refine-05 日志是 `another instance is running (lock held)`；这与 20:25 前后 manual backlog/残留 lock 一致。

根因拆解：

1. 锁粒度过大：LLM 调用、写文件、marker 更新、wiki compile 都在同一锁内。
2. 锁缺少 owner：无法判断是活锁、死锁、还是手动 backlog。
3. stale 清理不安全：只看 mtime，可能删除仍活跃但超过 2h 的长任务锁，导致多实例并发。
4. `lock_held` 被当成功：脚本 return 0，cron 记录 ok，但实际没有处理任何 item。

## 2. 最小修复方案

### 2.1 修复 LLM 可用性

不要先改 key；先做 provider healthcheck 和请求体兼容确认。

最小动作：

1. 新增/临时执行只调用一次的 healthcheck：
   - 讯飞 `astron-code-latest`：必须返回非空 content。
   - zai `glm-4.7`：必须在 10-20s 内返回非空 content；若 400，记录响应 body。
   - deepseek `deepseek-v4-flash`：必须返回非空 content。
2. 若 healthcheck 失败：
   - 讯飞/deepseek：这不是缺 key，而是模型/endpoint不可用；临时从 routing 中摘除，避免每条 item 重试。
   - glm-4.7：检查 coding endpoint 是否支持该 model 与 `reasoning_effort=none`；若不支持，换到已验证的 `glm-5.2` 或调整请求体。
3. 在 `postcrawl_refine.py` 中加 circuit breaker：同一 provider 连续 N 次空 content/timeout 后，本轮直接禁用该 provider，避免 500 次重复失败。
4. LLM 全部不可用时：
   - 默认 fail-fast，不推进 marker；或
   - 显式 `--fallback-summary=content-prefix` 时，用标题+content 前 120-200 字生成本地摘要，再允许推进 marker。

### 2.2 修复 refine-01/02 cron 调度

最小动作：

1. 不重写脚本，先确认 job 定义：enabled/no_agent/script/schedule/tz 均正确。
2. 手动触发一次 01/02 的 no_agent 脚本（建议 `--dry-run` 或临时 `--limit 1` 验证），确认 cron output 目录生成。
3. 若手动 OK 但 daily 仍不触发，再重建 job 或修 `next_run_at`。
4. 给 `hermes_cron_lookup.py` 或监控增加检查：enabled 且 `last_run_at=null` 超过 1 个周期要告警。

### 2.3 修复 refine-04 skip/marker 问题

最小代码修复：

1. 在主循环中，在 `call_llm_summary()` 之前计算目标 filepath 并检查是否已存在。
2. 若存在：
   - `skipped += 1`
   - 不调 LLM
   - 允许 marker 随 duplicate 推进（因为这些 item 已有产物）。
3. 若不存在，才调 LLM 并写文件。
4. 日志中把 skip reason 区分为：`duplicate_existing_file`、`llm_failed_but_written_no_summary`、`write_error`。
5. 结果 JSON 增加：`duplicate_skipped`、`llm_attempted`、`llm_failed`、`fallback_summary_used`。

### 2.4 修复 lock 残留

最小代码修复：

1. lock 文件写入 JSON：`pid`、`started_at`、`hostname`、`cmdline`、`window`、`heartbeat_at`。
2. long loop 每 N item 更新 heartbeat。
3. stale 判断：
   - PID 不存在 -> 可清理；
   - PID 存在且 heartbeat 新 -> 不清理；
   - PID 存在但 heartbeat 超 TTL -> 只告警，不自动 unlink，除非显式 `--force-stale-lock`。
4. `lock_held` 对 cron 应返回非零或至少在 output 中明确 `Status: skipped_lock_held`，避免 last_status=ok 假阳性。
5. wiki compile 不应长期占用 ingest lock；可把 marker/write 完成后释放 ingest lock，再单独触发 compile lock，或延后批量 compile。

## 3. 优化方案 A/B/C

### A. 恢复 LLM 后自然追赶

适用条件：provider healthcheck 通过；积压新闻仍有价值；愿意支付 LLM 成本。

估算：

- refine-03 观测：约 500 fetched / 17.65 min，480 written，约 27-28 items/min。
- 5 个 cron window 全部正常：约 2500 items/day。
- 当前 pending `id > 53800`：live 取证为 22,448（用户给定 22,446，差 2 来自新入库）。
- 自然追赶：约 9 天；若只跑 3 个有效 window，则约 15 天。

优点：摘要质量最好，不改变数据策略。

缺点：成本高；provider 任一不稳会继续拖慢；旧数据时效衰减。

### B. 跳过 LLM 大积压批量追赶

适用条件：旧数据价值低，目标优先恢复 wiki 增量与 macraw 完整性。

方案：

1. 增加 `--fallback-summary=content-prefix` 或 `--no-llm` 模式。
2. 对积压数据：summary = `_preprocess.summary` 或 title + content 前 120-200 字。
3. 分批处理，例如每批 2000-5000 条，compile 延后到批次末尾或全量末尾。
4. 对 `created_at` 较旧的数据默认 no-llm；近 24-72h 新数据再走 LLM。

速率估算：

- 纯本地写文件瓶颈可到数百条/分钟；保守按 300 items/min，22,448 条约 75 分钟；按 120 items/min 约 3.1 小时。
- 加上 wiki compile 和 IO，建议按 2-4 小时规划。

优点：最快清 backlog，成本最低，provider 不可用也能跑。

缺点：摘要质量下降；需要在 frontmatter 或字段中标明 `summary_mode=content_prefix`，后续可补 LLM 摘要。

### C. LLM 降级链优化（长期防呆）

必须做，独立于 A/B：

1. 开始处理前做 provider healthcheck；失败 provider 本轮禁用。
2. 每 provider circuit breaker：连续 N 次空 content/timeout 后禁用。
3. duplicate check 前置到 LLM 前。
4. 所有 LLM 不可用时：
   - 默认 fail-fast，不推进 marker；或
   - 显式策略下自动 local summary fallback。
5. marker 推进策略更细：
   - duplicate existing -> 可推进；
   - written with local fallback -> 可推进但标注；
   - write failed -> 不推进到失败 item 之后。
6. 监控输出必须包含 `llm_attempted/llm_success/llm_empty/llm_timeout/duplicate_skipped`。

## 4. 验证设计

### 4.1 验证 LLM 模型是否可用

不要打印 key。只用环境变量或 auth.json 读取 token。

讯飞示例：

```bash
cd /Users/loyuruan/.hermes
set -a; source .env; set +a
python3 - <<'PY'
import os, json, urllib.request
key=os.environ['XUNFEI_API_KEY']
payload={
  'model':'astron-code-latest',
  'messages':[{'role':'user','content':'请只输出：OK'}],
  'max_tokens':10,
  'temperature':0
}
req=urllib.request.Request(
  'https://maas-coding-api.cn-huabei-1.xf-yun.com/v2/chat/completions',
  data=json.dumps(payload).encode(),
  headers={'Content-Type':'application/json','Authorization':'Bearer '+key},
  method='POST')
body=json.loads(urllib.request.urlopen(req, timeout=20).read())
text=(body.get('choices') or [{}])[0].get('message',{}).get('content','').strip()
print({'ok': bool(text), 'text': text[:30], 'model': body.get('model')})
PY
```

zai/glm 示例：

```bash
cd /Users/loyuruan/.hermes
python3 - <<'PY'
import json, urllib.request
cred=json.load(open('auth.json'))['credential_pool']['zai'][0]
base=cred['base_url'].rstrip('/')
key=cred['access_token']
payload={
  'model':'glm-4.7',
  'messages':[{'role':'user','content':'请只输出：OK'}],
  'max_tokens':10,
  'temperature':0
}
req=urllib.request.Request(base+'/chat/completions', data=json.dumps(payload).encode(), headers={'Content-Type':'application/json','Authorization':'Bearer '+key}, method='POST')
try:
    body=json.loads(urllib.request.urlopen(req, timeout=20).read())
    text=(body.get('choices') or [{}])[0].get('message',{}).get('content','').strip()
    print({'ok': bool(text), 'text': text[:30], 'model': body.get('model')})
except Exception as e:
    print({'ok': False, 'error': repr(e)})
PY
```

DeepSeek 示例同上，endpoint `https://api.deepseek.com/v1/chat/completions`，env `DEEPSEEK_API_KEY`。

验收：`ok=True` 且 text 非空。HTTP 200 但 text 空仍判失败。

### 4.2 验证 refine cron 调度器正常

只读：

```bash
python3 /Users/loyuruan/.hermes/scripts/hermes_cron_lookup.py --cron-dir /Users/loyuruan/.hermes/cron --grep refine --enabled --sort id
```

检查：

- 5 个 refine job 都 enabled。
- next_run_at 与 cron expr/tz 一致。
- 01/02 手动验证后 last_run_at 不再是 null。
- `cron/output/<job_id>/` 出现对应输出。

代码层验证：

- 临时测试环境或 dry-run 下调用 no_agent script，确认 `run_one_job -> save_job_output -> mark_job_run`。
- 不建议朱雀/研究阶段直接改 live jobs.json。

### 4.3 验证修复后正确处理一篇文章

推荐在临时 HERMES_HOME 或 dry-run 模式验证，不污染生产 macraw/marker。

最小验收：

1. duplicate item：选择 id=3002..4347 任一已存在文件。
   - 预期：不调 LLM，`duplicate_skipped=1`，marker 可推进（仅在测试 marker）。
2. new item：选择一个在临时输出目录不存在的 item。
   - LLM healthcheck ok 时：写文件，summary 非空。
   - LLM 全失败且 `--fallback-summary=content-prefix`：写文件，summary_mode 标注 local fallback。
   - LLM 全失败且未启用 fallback：不推进 marker，退出非零或明确 error。
3. lock：启动一个持锁 dry-run/测试进程，再启动第二个。
   - 第二个输出 owner PID/cmd/window。
   - 不应显示 status ok 假阳性。

## 5. 派给青龙的执行 brief 全文

可直接使用：

```bash
hermes --profile qinglong chat -q "$(cat <<'BRIEF'
任务：修复 news_data -> macraw refine 管道的最小可用性问题，并加防呆。请严格按 scope 执行，完成后走验证，不要改 provider/key/权限/交易/系统 crontab，不要删除/迁移数据。

背景：朱雀已只读确认：
1. LLM key/token 不是全部缺失。XUNFEI/DEEPSEEK/GLM/ZHIPU env present；auth.json credential_pool.zai base_url=https://open.bigmodel.cn/api/coding/paas/v4 且 access_token present。
2. LLM 失败形态：讯飞 astron-code-latest 与 deepseek-v4-flash 返回 completion 但 message.content 为空；glm-4.7 via zai coding endpoint 超时/HTTP 400。
3. refine-04 的 500 skipped 不是文件名异常：id 3002..4347 对应目标 macraw 文件 500/500 已存在。根因是 postcrawl_refine.py 先调 LLM 再检查 duplicate，导致重复文件也浪费 LLM，最后 marker 仍推进。
4. refine-05 lock_held 根因是 /tmp/hermes-postcrawl-refine.lock 是无 PID/heartbeat 的 O_EXCL 文件锁；lock_held return 0 导致 cron ok 假阳性；当前还可能有 manual-backlog 进程持锁，执行前只观察，不要 kill，除非主公另行授权。
5. refine-01/02 job 定义 enabled/no_agent/script/schedule 正确，但 last_run_at=null 且 next_run_at 在未来；Hermes recurring cron 不补跑错过窗口。需要手动触发/验证一次，必要时重建 job，不要直接编辑 runtime record。

scope：
- 修 postcrawl_refine.py 的处理顺序、LLM 降级、防锁残留、结果 JSON 可观测性。
- 验证/必要时修 5 个 no_agent wrapper 与 cron job 配置。
- 不做大规模数据迁移，不全量重编 wiki，不修改 provider key。

allowed_files：
- /Users/loyuruan/.hermes/scripts/postcrawl_refine.py
- /Users/loyuruan/.hermes/scripts/cron/no_agent/postcrawl-refine-crawl-01.sh
- /Users/loyuruan/.hermes/scripts/cron/no_agent/postcrawl-refine-crawl-02.sh
- /Users/loyuruan/.hermes/scripts/cron/no_agent/postcrawl-refine-crawl-03.sh
- /Users/loyuruan/.hermes/scripts/cron/no_agent/postcrawl-refine-crawl-04.sh
- /Users/loyuruan/.hermes/scripts/cron/no_agent/postcrawl-refine-crawl-05.sh
- /Users/loyuruan/.hermes/cron/jobs.json 仅允许通过 Hermes cron CLI 或明确备份后做最小修复；不要手改 runtime record。
- 可新增只读/测试辅助脚本到 /Users/loyuruan/.hermes/scripts/，但不要引入外部服务依赖。

forbidden_files / forbidden actions：
- 禁止修改 /Users/loyuruan/.hermes/.env、profiles/*/.env、auth.json 中任何 token/key/provider。
- 禁止修改 wiki/memory 内容、macraw 批量数据、marker 生产状态，除非是在明确的 dry-run/temp HERMES_HOME 验证中。
- 禁止删除/迁移 DB 数据。
- 禁止重启系统 cron/gateway/机器。
- 禁止 kill 当前 postcrawl_refine/manual-backlog 进程，除非主公单独授权。
- 禁止自动 commit；完成后给 diff 和验证结果，等待 review/commit 指令。

implementation requirements：
1. Duplicate check 前置：在每个 item 调 LLM 前，用与 write_macraw_file 完全一致的路径规则计算目标 filepath；若已存在，直接 duplicate_skipped，不调 LLM。
2. LLM healthcheck/circuit breaker：
   - 本轮开始前可选 healthcheck；或首次连续失败 N 次后禁用 provider。
   - HTTP 200 但 content 为空必须算失败。
   - provider 失败统计进入 JSON：llm_attempted、llm_success、llm_empty、llm_timeout、llm_http_error。
3. all-LLM-down 行为：
   - 默认不要静默推进新 item；要么 fail-fast 不推进 marker，要么只有显式参数 --fallback-summary=content-prefix/--no-llm-backlog 时才用 title+content 前 120-200 字作为本地摘要并标注 summary_mode。
4. lock 增强：
   - lock 文件写 JSON，至少含 pid、started_at、window、cmdline、heartbeat_at。
   - 每处理 N 条更新 heartbeat。
   - stale 判断必须检查 pid 是否存活；pid 活着时不要只因超过 2h 就 unlink。
   - lock held 输出 owner 信息；不要让 cron 显示 ok 假阳性。若维持 exit 0，输出 JSON status 必须是 skipped_lock_held，且 cron output 可见。
5. marker 策略：
   - duplicate_existing_file 可推进。
   - 成功写入可推进。
   - LLM 全失败且无 local fallback 的新 item 不应推进到该 item 之后。
6. 日志/JSON：最终 stdout JSON 必须包含 fetched、written_files、duplicate_skipped、errors、llm stats、marker_from、marker_to、lock_status、compile_triggered。
7. Cron 01/02：先只读确认 job；若需要验证，手动运行对应 no_agent script 的 dry-run/limit=1 版本或临时测试，不要污染生产 marker。必要时用 Hermes cron CLI 重建，不要直接改 runtime record。

verification：
- python -m py_compile /Users/loyuruan/.hermes/scripts/postcrawl_refine.py
- duplicate case：用 id 3002..4347 中任一已存在 item 验证不发生 LLM 调用，duplicate_skipped 增加。
- temp output/new item case：在临时 HERMES_HOME 或 monkeypatch MACRAW_ROOT/MARKER_FILE 的测试中验证可写一篇文章，不污染生产。
- lock case：构造 lock owner，第二次运行能输出 owner/pid/window，不误删活进程 lock。
- cron lookup：python3 /Users/loyuruan/.hermes/scripts/hermes_cron_lookup.py --cron-dir /Users/loyuruan/.hermes/cron --grep refine --enabled --sort id
- 若做 provider healthcheck，只输出 ok/error/model，不打印 key/token。
- 运行 review gate；若项目有 scripts/review_gate.sh 则执行，否则给出实际可运行测试清单。

commit boundary：
- 不自动 commit。
- 最终回复包含：改动文件、diff 摘要、验证命令与真实输出、仍需主公决策的事项（比如是否启用 --fallback-summary 批量追赶）。
BRIEF
)" --yolo
```

可派白虎 L1 的子任务（若主公希望并行）：

```bash
hermes --profile baihu chat -q "$(cat <<'BRIEF'
任务：只做 L1 review，不改文件。审查青龙对 postcrawl_refine.py 的修复是否满足：duplicate check 在 LLM 前、lock 有 pid/heartbeat 且不误删活锁、all-LLM-down 不静默推进 marker、stdout JSON 有 llm/skip/lock stats、没有修改 env/auth/wiki/memory/DB。请输出问题清单和是否允许进入 review gate。
BRIEF
)" --yolo
```
