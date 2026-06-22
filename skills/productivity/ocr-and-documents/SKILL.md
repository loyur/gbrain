---
name: ocr-and-documents
description: "Extract text from PDFs/scans (pymupdf, marker-pdf)."
version: 2.3.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [PDF, Documents, Research, Arxiv, Text-Extraction, OCR]
    related_skills: [powerpoint]
---

# PDF & Document Extraction

For DOCX: use `python-docx` (parses actual document structure, far better than OCR).
For PPTX: see the `powerpoint` skill (uses `python-pptx` with full slide/notes support).
This skill covers **PDFs and scanned documents**.

## Step 1: Remote URL Available?

If the document has a URL, **always try `web_extract` first**:

```
web_extract(urls=["https://arxiv.org/pdf/2402.03300"])
web_extract(urls=["https://example.com/report.pdf"])
```

This handles PDF-to-markdown conversion via Firecrawl with no local dependencies.

Only use local extraction when: the file is local, web_extract fails, or you need batch processing.

## Step 2: Choose Local Extractor

| Feature | pymupdf (~25MB) | marker-pdf (~3-5GB) |
|---------|-----------------|---------------------|
| **Text-based PDF** | ✅ | ✅ |
| **Scanned PDF (OCR)** | ❌ | ✅ (90+ languages) |
| **Tables** | ✅ (basic) | ✅ (high accuracy) |
| **Equations / LaTeX** | ❌ | ✅ |
| **Code blocks** | ❌ | ✅ |
| **Forms** | ❌ | ✅ |
| **Headers/footers removal** | ❌ | ✅ |
| **Reading order detection** | ❌ | ✅ |
| **Images extraction** | ✅ (embedded) | ✅ (with context) |
| **Images → text (OCR)** | ❌ | ✅ |
| **EPUB** | ✅ | ✅ |
| **Markdown output** | ✅ (via pymupdf4llm) | ✅ (native, higher quality) |
| **Install size** | ~25MB | ~3-5GB (PyTorch + models) |
| **Speed** | Instant | ~1-14s/page (CPU), ~0.2s/page (GPU) |

**Decision**: Use pymupdf unless you need OCR, equations, forms, or complex layout analysis.

If the user needs marker capabilities but the system lacks ~5GB free disk:
> "This document needs OCR/advanced extraction (marker-pdf), which requires ~5GB for PyTorch and models. Your system has [X]GB free. Options: free up space, provide a URL so I can use web_extract, or I can try pymupdf which works for text-based PDFs but not scanned documents or equations."

---

## pymupdf (lightweight)

```bash
pip install pymupdf pymupdf4llm
```

**Via helper script**:
```bash
python scripts/extract_pymupdf.py document.pdf              # Plain text
python scripts/extract_pymupdf.py document.pdf --markdown    # Markdown
python scripts/extract_pymupdf.py document.pdf --tables      # Tables
python scripts/extract_pymupdf.py document.pdf --images out/ # Extract images
python scripts/extract_pymupdf.py document.pdf --metadata    # Title, author, pages
python scripts/extract_pymupdf.py document.pdf --pages 0-4   # Specific pages
```

**Inline**:
```bash
python3 -c "
import pymupdf
doc = pymupdf.open('document.pdf')
for page in doc:
    print(page.get_text())
"
```

---

## marker-pdf (high-quality OCR)

```bash
# Check disk space first
python scripts/extract_marker.py --check

pip install marker-pdf
```

**Via helper script**:
```bash
python scripts/extract_marker.py document.pdf                # Markdown
python scripts/extract_marker.py document.pdf --json         # JSON with metadata
python scripts/extract_marker.py document.pdf --output_dir out/  # Save images
python scripts/extract_marker.py scanned.pdf                 # Scanned PDF (OCR)
python scripts/extract_marker.py document.pdf --use_llm      # LLM-boosted accuracy
```

**CLI** (installed with marker-pdf):
```bash
marker_single document.pdf --output_dir ./output
marker /path/to/folder --workers 4    # Batch
```

---

## Arxiv Papers

```
# Abstract only (fast)
web_extract(urls=["https://arxiv.org/abs/2402.03300"])

# Full paper
web_extract(urls=["https://arxiv.org/pdf/2402.03300"])

# Search
web_search(query="arxiv GRPO reinforcement learning 2026")
```

## Split, Merge & Search

pymupdf handles these natively — use `execute_code` or inline Python:

```python
# Split: extract pages 1-5 to a new PDF
import pymupdf
doc = pymupdf.open("report.pdf")
new = pymupdf.open()
for i in range(5):
    new.insert_pdf(doc, from_page=i, to_page=i)
new.save("pages_1-5.pdf")
```

```python
# Merge multiple PDFs
import pymupdf
result = pymupdf.open()
for path in ["a.pdf", "b.pdf", "c.pdf"]:
    result.insert_pdf(pymupdf.open(path))
result.save("merged.pdf")
```

```python
# Search for text across all pages
import pymupdf
doc = pymupdf.open("report.pdf")
for i, page in enumerate(doc):
    results = page.search_for("revenue")
    if results:
        print(f"Page {i+1}: {len(results)} match(es)")
        print(page.get_text("text"))
```

No extra dependencies needed — pymupdf covers split, merge, search, and text extraction in one package.

---

## Notes

- `web_extract` is always first choice for URLs
- pymupdf is the safe default — instant, no models, works everywhere
- marker-pdf is for OCR, scanned docs, equations, complex layouts — install only when needed
- Both helper scripts accept `--help` for full flags
- marker-pdf downloads ~2.5GB of models to `~/.cache/huggingface/` on first use
- For Word docs: `pip install python-docx` (better than OCR — parses actual structure)
- For PowerPoint: see the `powerpoint` skill (uses python-pptx)

## Tesseract on macOS — CLI locale bug, use Python wrapper

**症状**（homebrew tesseract 5.x + tesseract-lang 已装的情况下）：
```bash
$ tesseract /tmp/page.png /tmp/page_out -l chi_sim+eng
Error in fopenReadStream: failed to open locally with tail page.png for filename /tmp/page.png
Leptonica Error in findFileFormat: image file not found: /tmp/page.png
Image file �PNG cannot be read!
Error during processing.
```
- `pdftotext` 对 jsPDF 类图像型 PDF 返回空（无文本层）
- pymupdf `get_text()` 也返回空
- `tesseract` CLI 报 "file not found" 但文件确实存在
- 设置 `LC_ALL=C LANG=C` 无效
- 文件名含中文或路径含特殊字符时也复现

**根因**：tesseract 5.x 二进制（homebrew bottle）调用的 leptonica 在某些 macOS 配置下 path handling 异常，把路径当成二进制流截断。

**绕开方法**：用 `pytesseract` Python 包装器（不走 CLI）：
```bash
pip install pytesseract
```

```python
import pytesseract
from PIL import Image

img = Image.open("/tmp/page.png")
text = pytesseract.image_to_string(img, lang='chi_sim+eng', config='--psm 6')
# psm 6 = assume uniform block of text; psm 3 = auto (default for mixed)
```

**验证 tesseract 数据装好**（不装 chi_sim 包装层调用也会报 language not found）：
```bash
tesseract --list-langs 2>&1 | grep -E 'chi_sim|chi_tra|eng'
# 装 brew install tesseract-lang（含 chi_sim/chi_tra/eng 等 163 个）
```

## jsPDF 类图像型 PDF 处理流程

当 `pdftotext` 和 `pymupdf get_text()` 都返回空、`Producer: jsPDF` 标识时，PDF 是页面→图像→PDF 的生成路径，**无文本层**。完整 OCR 流程：

```python
import pymupdf, pytesseract
from PIL import Image

doc = pymupdf.open("scan.pdf")
pages_text = []
for i, page in enumerate(doc):
    # 1) 渲染为高 DPI 图像
    pix = page.get_pixmap(dpi=200)
    pix.save(f"/tmp/p{i+1}.png")
    # 2) OCR（pytesseract 绕开 tesseract CLI locale bug）
    img = Image.open(f"/tmp/p{i+1}.png")
    text = pytesseract.image_to_string(img, lang='chi_sim+eng', config='--psm 6')
    pages_text.append(text)

content = "\n\n".join(pages_text)
```

**入库前必做**：sidebar/UI 元素（"下载APP"、"热门内容"、"登录"、"分享"、"评论区"、"展开"）仍会保留在 OCR 文本中。若入库到 `news_data`，参考 `news-data-ingest` skill 的"OCR / 扫描件入库的 sidebar 噪声坑"章节做清洗。
