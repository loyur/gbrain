# ZSXQ 附件本地处理管线改动记录（2026-06-25）

## 背景

知识星球（ZSXQ）文件/MP3 附件管线 `run_zsxq_notebooklm_ingest.py` 每日 16:30 处理用户上传的附件，本地提取文本 → LLM 摘要 → 写入 macraw → 自动编译到 macwiki。

## 核心改动

### 1. 去除 `--limit 6` 硬限制

**cron 脚本**: `scripts/cron/no_agent/zsxq-jych-attachment-ingest-1630.sh`
- 旧：`--mode run --limit 6 --pretty`
- 新：`--mode run --compile --pretty`
- Python 默认 `--limit` 从 **6 → 999**

### 2. 新增 `--compile` 标志

- 触发 `wiki_compile_router.py --domains finance --tiers all` 在 ingest 后自动编译
- 编译结果进入 macwiki/finance/ 对应分类

### 3. PDF OCR 支持（扫描件/图片式 PDF）

**修改位置**: `_extract_text()` in `run_zsxq_notebooklm_ingest.py`

当 pymupdf 提取文本 `< 100 字符` 时自动触发：
- pymupdf 渲染页面为 300dpi PNG
- tesseract `chi_sim+eng` OCR
- 依赖：`brew install tesseract tesseract-lang`（已装）, `pip install pytesseract`（已装）

### 4. MP3 转录双通道

**修改位置**: `_transcribe_mp3_mlx()` in `run_zsxq_notebooklm_ingest.py`

- 通道 A（mlx-whisper）：检查 `weights.safetensors` 是否存在 → 仅模型完整缓存时使用
- 通道 B（faster-whisper tiny）：通道 A 不可用时的自动降级
  - 模型：`tiny`（75MB 已缓存，`device=auto, compute_type=int8`）
  - 速度：~47s 转写 24MB MP3
  - 依赖：`pip install faster-whisper`（已装）

### 5. Orphan 清理

旧 NotebookLM 管线（2026-06-23 前）标记的 `ingested` 文件路径（MacClaw）已失效。需清除标记让新管线重处理。

## 管线数据流

```
zsxq attachment (PDF/DOCX/MP3)
  → data/crawlers/run/zsxq_attachments/
  → zsxq_notebooklm_jobs/{job_id}/
  → 本地提取（pymupdf/python-docx/faster-whisper）
  → LLM 摘要（call_llm_str deepseek）
  → macraw/finance/daily-info/{分类}/zsxq-local-{...}.md  <!-- 2026-07-06 路径已从 raw/ 迁移至 daily-info/ -->
  → wiki_compile_router → macwiki/finance/{分类}/
```
