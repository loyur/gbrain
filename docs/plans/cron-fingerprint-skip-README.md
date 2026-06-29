# Cron 指纹跳过机制 — 状态 README

## 概述

方案 B：在 no_agent cron wrapper 脚本执行前做指纹检查（sha256 文件内容），脚本内容无变化则直接跳过，避免空跑。

## 核心脚本

```bash
~/.hermes/scripts/cron/lib/fingerprint.py
```

### 子命令

| 命令 | 用途 | 示例 |
|------|------|------|
| `check --script <path>` | 检查指纹，返回 0=跳过，1=执行 | `fingerprint.py check --job-id crawl-01 --script path.sh` |
| `update --script <path> --rc <n>` | 执行成功后更新指纹（rc=0 才写入） | `fingerprint.py update --job-id crawl-01 --script path.sh --rc 0` |
| `status` | 查看所有 job 的指纹状态 | `fingerprint.py status` |
| `clear <job_id>` / `clear all` | 清除指纹（强制下次执行） | `fingerprint.py clear all` |

- `--job-id` 可选，不传则从脚本文件名自动推导
- 指纹存储：`~/.hermes/cron/fingerprints.json`（自动创建，已 gitignored）

## 已启用指纹的 10 个 P0 job

### 爬虫系列（5 个）

| # | Job ID | 脚本路径 | 描述 |
|---|--------|---------|------|
| 1 | `crawl-01-midnight` | `scripts/cron/no_agent/crawl-01-midnight.sh` | 爬虫-午夜 |
| 2 | `crawl-02-morning` | `scripts/cron/no_agent/crawl-02-morning.sh` | 爬虫-早间 |
| 3 | `crawl-03-noon` | `scripts/cron/no_agent/crawl-03-noon.sh` | 爬虫-午间 |
| 4 | `crawl-04-post-market` | `scripts/cron/no_agent/crawl-04-post-market.sh` | 爬虫-盘后 |
| 5 | `crawl-05-evening` | `scripts/cron/no_agent/crawl-05-evening.sh` | 爬虫-晚间 |

### 后处理系列（5 个）

| # | Job ID | 脚本路径 | 描述 |
|---|--------|---------|------|
| 6 | `postcrawl-refine-crawl-01` | `scripts/cron/no_agent/postcrawl-refine-crawl-01.sh` | refine: crawl-01-midnight |
| 7 | `postcrawl-refine-crawl-02` | `scripts/cron/no_agent/postcrawl-refine-crawl-02.sh` | refine: crawl-02-morning |
| 8 | `postcrawl-refine-crawl-03` | `scripts/cron/no_agent/postcrawl-refine-crawl-03.sh` | refine: crawl-03-noon |
| 9 | `postcrawl-refine-crawl-04` | `scripts/cron/no_agent/postcrawl-refine-crawl-04.sh` | refine: crawl-04-post-market |
| 10 | `postcrawl-refine-crawl-05` | `scripts/cron/no_agent/postcrawl-refine-crawl-05.sh` | refine: crawl-05-evening |

## 启用 / 停用方法

### 启用

已在 10 个 wrapper 脚本中插入指纹 skip/update 代码。启用即生效，无需额外操作。

后续扩展其他 job 时，在对应 wrapper 脚本开头插入：
```bash
# --- FINGERPRINT SKIP ---
FP_SCRIPT="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
FP_JOB_ID="<job-id>"
if python3 "${HERMES_HOME}/scripts/cron/lib/fingerprint.py" check --job-id "$FP_JOB_ID" --script "$FP_SCRIPT" 2>/dev/null; then
  echo "[SKIPPED] fingerprint match, no change — $(date)" >> "$run_log"
  exit 0
fi
# --- END FINGERPRINT SKIP ---
```

在业务逻辑成功路径后插入：
```bash
# --- UPDATE FINGERPRINT ---
python3 "${HERMES_HOME}/scripts/cron/lib/fingerprint.py" update --job-id "$FP_JOB_ID" --script "$FP_SCRIPT" --rc "$rc" 2>/dev/null || true
# --- END FINGERPRINT ---
```

### 停用（临时）
```bash
# 方法1：清除指定 job 的指纹（下次必定执行）
python3 ~/.hermes/scripts/cron/lib/fingerprint.py clear <job-id>

# 方法2：清除所有指纹
python3 ~/.hermes/scripts/cron/lib/fingerprint.py clear all

# 方法3（永久）：注释掉 wrapper 中的指纹 block
```

## 查看跳过率

```bash
# 查看所有 job 的指纹状态
python3 ~/.hermes/scripts/cron/lib/fingerprint.py status

# 查看跳过日志
grep "SKIPPED" ~/.hermes/logs/cron/no_agent/*.log

# 查看指纹 JSON 原始数据
cat ~/.hermes/cron/fingerprints.json | python3 -m json.tool
```

## 边界说明

- 只改 `scripts/cron/no_agent/` 下的 wrapper 脚本
- 不改 `cron/jobs.json`
- 不改 scheduler 逻辑
- 指纹基于脚本文件内容（sha256），不依赖外部输入
- 后处理脚本从 `exec` 改为普通调用以支持指纹更新
