# Pipeline 实战教训 — 2026-06-25

## 背景

主公要求全量处理知识星球附件（含 MP3 和扫描件 PDF），发现旧 NotebookLM 管线有 16 个 orphaned ingested 标记（MacClaw 路径迁移导致文件丢失）。

## 改动要点

### 1. 去 limit + 加 compile

- cron 脚本 `zsxq-jych-attachment-ingest-1630.sh`：删除 `--limit 6`，增加 `--compile`
- Python 默认 limit：6 → 999（环境变量 `ZSXQ_NOTEBOOKLM_LIMIT` 仍可覆盖）
- 效果：每天 16:30 全量处理所有未处理附件，ingest 后自动触发 wiki 编译

### 2. PDF OCR fallback

- `_extract_text()`：pymupdf 提取 <100 字符时 → tesseract OCR（300 DPI, chi_sim+eng）
- 依赖：`pip install pytesseract` + `brew install tesseract tesseract-lang`
- `chi_sim` 已在 Homebrew 安装（163 语言包）

### 3. Orphan 清理

- 16 个旧 NotebookLM 标记的 ingested 文件（MacClaw 路径）实际文件丢失
- 清除 `notebooklm.status` → `reset_for_retry`
- 删旧 job 目录 → 全量重跑

### 4. mlx-whisper 模型问题

- `models--mlx-community--whisper-large-v3-turbo` 在 cache 中但 blobs 仅 4 个（16K）
- 模型实际未完整下载（~3GB）
- 转写子进程 timeout 后返回空 → extract_error（extracted_chars=0）
- 需预下载：`HF_ENDPOINT=https://hf-mirror.com huggingface_hub.snapshot_download()`

## 注意事项

- 优先通过 hf-mirror.com 国内镜像下载模型
- 扫描件 PDF 的 OCR 需要足够 DPI（300）才能保证质量
- 重跑 orphan 前必须删旧 job 目录（否则 iter_jobs 跳过）
- compile 有 quality_gate（如化工.md score=25 被跳过），不影响 ingest
