---
name: zsxq-attachment-ingestion
description: >-
  知识星球附件全自动处理 pipeline：下载文件/MP3 → 本地提取(DOCX/PDF OCR/MLX
  Whisper转写) → LLM摘要 → 写入 macraw → 自动编译进 macwiki。每日 16:30 cron
  执行，无上限全量处理。
triggers:
  - "知识星球附件"
  - "zsxq附件"
  - "attachment pipeline"
  - "zsxq ingestion"
  - "文件提取"
  - "mp3转写"
  - "macraw"
  - "run_zsxq_notebooklm_ingest"
tags:
  - zsxq
  - pipeline
  - attachment
  - ocr
  - mlx-whisper
---

# 知识星球附件全自动处理 pipeline

## 概述

`run_zsxq_notebooklm_ingest.py` 统一处理知识星球的文件/MP3 附件：

1. **prepare** — 扫 DB 未处理附件 → 下载文件到本地 → 生成 job 目录
2. **convert** — 本地提取文本（DOCX→python-docx, PDF→pymupdf+OCR fallback, MP3→mlx-whisper）→ LLM 摘要
3. **ingest** — 写入 macraw + 更新 news_data ingested 标记
4. **compile** — `--compile` 触发 `wiki_compile_router --domains finance --tiers all`

## 关键文件

| 文件 | 用途 |
|------|------|
| `scripts/crawling/run_zsxq_notebooklm_ingest.py` | 主 pipeline 脚本 |
| `~/.hermes/scripts/cron/no_agent/zsxq-jych-attachment-ingest-1630.sh` | cron 定时任务（每日 16:30） |
| `data/crawlers/run/zsxq_attachments/` | 已下载的附件缓存 |
| `data/crawlers/run/zsxq_notebooklm_jobs/` | job 工作目录（manifest/sources/result） |
| `../../rainevo/memory/macraw/finance/daily-info/` | 写入 macraw（按分类子目录） |

## cron 配置

- **schedule**: `30 16 * * *`（每日 16:30）
- **command**: `--mode run --compile --pretty`
- **limit**: 无限制（默认 999，环境变量 `ZSXQ_NOTEBOOKLM_LIMIT` 可覆盖）
- **scope**: `--groups` 默认基业长青 + 金斧头两个星球
- **last_status**: 每次运行后检查 `last_status=ok`

## 支持的附件类型

| 类型 | 提取方式 | 依赖 |
|------|---------|------|
| .docx | python-docx | 内置 |
| .pdf（文字型） | pymupdf | `fitz` |
| .pdf（扫描件/图片） | pymupdf 渲染 PNG → tesseract OCR | `pytesseract` + `tesseract` (Homebrew) + 中文语言包 `chi_sim` |
| .mp3 / .mp4 / .wav | mlx-whisper (Apple Silicon) | `mlx-whisper` + 模型 `mlx-community/whisper-large-v3-turbo`（~3GB） |

## MP3 转写说明

- 模型文件缓存: `~/.cache/huggingface/hub/models--mlx-community--whisper-large-v3-turbo/`
- 如果模型未下载完，转写会超时失败（extract_error，extracted_chars=0）
- **首次使用须预下载**：用国内镜像加速 `HF_ENDPOINT=https://hf-mirror.com`
- timeout: 1800s（30min，环境变量 `ZSXQ_MLX_TRANSCRIBE_TIMEOUT` 可调）
- 24MB MP3 文件转写约 2-5 分钟（whisper-large-v3-turbo）

## OCR 支持

- 文字型 PDF（pymupdf 可提取 ≥100 字符）→ 直接提取，不走 OCR
- 扫描件 PDF（pymupdf 提取 <100 字符）→ 自动 fallback 到 tesseract OCR
- OCR 参数：300 DPI 渲染，`chi_sim+eng` 双语
- 依赖：`pytesseract` + Homebrew `tesseract` + `tesseract-lang`

## 主公偏好（铁律）

1. **无人工 limit**：不允许 `--limit N` 限制每轮处理数，必须全量处理
2. **auto compile**：ingest 完成后必须触发 `--compile`，由 wiki_manager 编译进 macwiki
3. **立即处理**：主公如果需要，立刻手动跑 pipeline，不等下一个 cron tick
4. **根因修复**：提取失败要排查具体原因（模型未下载/扫描件/超时），增加 fallback 机制而非跳过
5. **orphan 清理**：旧 NotebookLM 管线标记的 ingested 孤儿（MacClaw 路径迁移导致文件丢失）→ 清除 ingested 标记 → 新管线重处理

## 操作指南

### 手动全量跑一次

```bash
cd ~/.hermes
PYTHONPATH=. skills/SupremeFormless/venv/bin/python \
  skills/SupremeFormless/scripts/crawling/run_zsxq_notebooklm_ingest.py \
  --mode run --compile --pretty
```

### 只 prepare / convert / ingest 单步

```bash
python .../run_zsxq_notebooklm_ingest.py --mode prepare --pretty
python .../run_zsxq_notebooklm_ingest.py --mode convert --pretty
python .../run_zsxq_notebooklm_ingest.py --mode ingest --pretty
```

### 清除 orphaned ingested 标记重处理

```python
# 在脚本中找到旧 notebooklm.status=ingested 但文件丢失的记录
# 清除标记：att['notebooklm'] = {'status': 'reset_for_retry', ...}
# 然后全量重跑 --mode run --compile
```

### 排查提取失败

```bash
# 看 manifest 中的 error 字段
cat data/crawlers/run/zsxq_notebooklm_jobs/<job_id>/manifest.json

# 检查文件是否存在
ls -la data/crawlers/run/zsxq_attachments/<file_id>.*

# 测试 mlx-whisper
python -c "from mlx_whisper.transcribe import transcribe; ..."

# 测试 OCR
python -c "import pytesseract; pytesseract.pytesseract.tesseract_cmd='/opt/homebrew/bin/tesseract'; ..."
```

### 预下载 mlx-whisper 模型

```bash
HF_ENDPOINT=https://hf-mirror.com python3 -c "
from huggingface_hub import snapshot_download
snapshot_download('mlx-community/whisper-large-v3-turbo')
"
```

## 常见陷阱

1. **mlx-whisper 模型未下载**：cache 目录存在但 blobs 仅 16K → 模型文件未就绪。转写子进程 timeout 后返回空字符串 → extract_error。解法：预下载。
2. **OCR 依赖缺失**：`pytesseract` 未 pip install 或 `tesseract` 未 brew install → OCR fallback 静默失败，回退原空文本。
3. **旧 job 目录冲突**：清除 ingested 标记后旧 job 目录还在 → 新 pipeline 跳过（iter_jobs 找到旧 manifest 但 status=ingested 跳过）。解法：先删旧 job 目录再跑。
4. **compile 质量门禁**：`wiki_compile_router` 有 quality_gate，分数过低（如 25/100）的 page 会被跳过。不影响 ingest 本身。
