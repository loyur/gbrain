# 指纹跳过 Bug — 爬虫永久静默

> **⚠️ 后续（2026-07-01）**：指纹机制已**整体退役**。`fingerprint.py`、`weekly_fingerprint_review.sh`、`cron/fingerprints.json`、`docs/plans/cron-fingerprint-skip-README.md` 均已删除，`jobs.json` 中 weekly review 调度条目（id=`e212d3454e11`）已移除。下文「修复/检查指令」里对 `fingerprint.py` 的引用仅供历史追溯，**不要再执行**——脚本已不存在。根因（对数据采集任务做「脚本不变即跳过」是语义错误）已通过彻底移除机制解决。

## 发现时间
2026-07-01

## 影响范围
全部 10 个爬虫及 postcrawl-refine 脚本：
- `crawl-01-midnight` ~ `crawl-05-evening`（5 个）
- `postcrawl-refine-crawl-01` ~ `postcrawl-refine-crawl-05`（5 个）

## 症状
- cron job 报告 `status=ok`（退出码 0）
- 日志只有一行：`[SKIPPED] fingerprint match, no change — <date>`
- 数据库无新数据写入
- 实际内容已有滞后：`crawl-05-evening` 最后实际执行在 06-29（跳过 2 天）

## 根因机制

`~/.hermes/scripts/cron/lib/fingerprint.py` 的 `check` 命令：
1. 计算**脚本文件自身**的 SHA256（`_script_sha256(args.script)` — 即 `crawl-05-evening.sh` 文件内容的哈希）
2. 与 `~/.hermes/cron/fingerprints.json` 中上次记录的哈希比较
3. 匹配 → 跳过（`return 0`）；不匹配 → 执行（`return 1`）

**设计缺陷**：脚本文件的内容在两次运行之间不会变化，所以第 1 次成功后就永远匹配，后续全部跳过。

## 验证方式

```bash
# 查看指纹状态
python3 ~/.hermes/scripts/cron/lib/fingerprint.py status

# 输出示例（全部爬虫 skip_count≥1，last_executed 远早于 last_skipped）：
# crawl-05-evening     2    2026-06-29T20:04:12  2026-07-01T20:04:26
```

## 修复

### 1. 紧急恢复（清空指纹，让下次 tick 执行）
```bash
python3 ~/.hermes/scripts/cron/lib/fingerprint.py clear all
```

### 2. 永久修复（移除指纹跳过块）
从所有 10 个爬虫/提纯脚本中删除以下两个块：

**块 A — FINGERPRINT SKIP**（脚本顶部，跳过检查）：
```bash
# --- FINGERPRINT SKIP ---
FP_SCRIPT="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
if python3 "${HERMES_HOME}/scripts/cron/lib/fingerprint.py" check ... ; then
  echo "[SKIPPED] fingerprint match, no change — $(date)" >> "$run_log"
  exit 0
fi
# --- END FINGERPRINT SKIP ---
```

**块 B — UPDATE FINGERPRINT**（脚本底部，执行成功后更新）：
```bash
  # --- UPDATE FINGERPRINT ---
  python3 "${HERMES_HOME}/scripts/cron/lib/fingerprint.py" update ... || true
  # --- END FINGERPRINT ---
```

### 3. 提交
```bash
cd ~/.hermes
bash scripts/review_gate.sh
# commit 信息建议："fix: remove fingerprint skip from all crawl/postcrawl-refine scripts"
```

## 为什么爬虫不需要指纹跳过

爬虫脚本内部已有自己的去重机制：
- `is_duplicate` / `content_hash` 字段在数据库层面去重
- 同一帖子多次抓取会通过 `content_hash` 判定为已存在，不会重复入库
- 每次运行都会检查目标源是否有新内容

指纹跳过反而是有害的——它让爬虫完全不运行，导致漏过源站的新内容。

## 适用范围

**这个机制对爬虫类脚本不适用。** 对其他类脚本（如提纯、数据同步、定时报告）的指纹跳过是否合理需要独立评估——如果脚本自身逻辑包含去重/增量检测，指纹跳过可能就是有害的。

## 同类检查指令

```bash
# 快速检查所有任务是否有异常高的 skip_count
python3 ~/.hermes/scripts/cron/lib/fingerprint.py status | awk 'NR>2 && $2>0{print $1, "skip=" $2, "last_run=" $3}'
```
