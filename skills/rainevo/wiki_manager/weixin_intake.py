"""weixin_intake.py — 微信入站内容（链接/文档/音频）自动入库引擎

从微信端收到的三类内容，统一提取文本 → 智能分类 → 写入 macraw/raw → 触发编译。

三类输入：
    1. 链接（文本消息里的 URL，如公众号文章 mp.weixin.qq.com/s/...）
    2. 文档附件（.docx/.pdf/.xlsx/.txt，已下载到 cache/documents/）
    3. 音频/语音（.mp3/.m4a/.wav/.silk，已下载到 cache/audio/）

设计要点：
    - 复用 ingest.py 的文档提取器（_extract_docx 等）和写 raw 逻辑
    - 复用 _classify_content 做智能分类（关键词优先，LLM 兜底）
    - 复用 transcription_tools.transcribe_audio 做音频转写
    - silk 格式先转 wav 再转写（ffmpeg）
    - 去重基于内容 hash
    - 全程 fail-open：任何环节失败只 skip 该条，不抛异常

使用方式：
    from skills.rainevo.wiki_manager.weixin_intake import ingest_weixin_payload
    result = ingest_weixin_payload(text, media_paths, media_types, sender_id, ...)
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._shared import (
    RAW_ROOT,
    WIKI_ROOT,
    dump_markdown,
    ensure_dir,
    now_iso,
    slugify,
)
from .ingest import (
    _classify_content,
    _extract_docx,
    _extract_pdf,
    _extract_stock_info,
    _extract_txt,
    _extract_xlsx,
    _trigger_compile,
)

LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 配置（环境变量）
# ---------------------------------------------------------------------------

# 入库后是否自动触发编译（默认开）
_INTAKE_COMPILE = os.getenv("WEIXIN_INTAKE_COMPILE", "1").strip() not in ("0", "false", "no", "")

# GLM web-reader MCP server URL（高质量抓取，可选）
_GLM_WEB_READER_URL = os.getenv(
    "GLM_WEB_READER_URL",
    "https://open.bigmodel.cn/api/mcp/web_reader/mcp",
)
_GLM_API_KEY = os.getenv("GLM_API_KEY", "")

# ffmpeg 路径（silk 转码用）
_FFMPEG_BIN = shutil.which("ffmpeg") or ""

# 文件扩展名分组
_DOCX_EXTS = frozenset({".docx", ".doc"})
_PDF_EXTS = frozenset({".pdf"})
_XLSX_EXTS = frozenset({".xlsx", ".xls", ".csv"})
_TXT_EXTS = frozenset({".txt", ".md", ".markdown", ".text"})
_AUDIO_EXTS = frozenset({".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg", ".webm", ".silk", ".amr"})

# URL 正则（http/https，排除裸域名）。排除空白、尖括号、引号、CJK 字符及中文标点
_URL_RE = re.compile(r'https?://[^\s<>"\'\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]+', re.IGNORECASE)

# 微信公众号文章 URL 前缀
_WEIXIN_MP_RE = re.compile(r"https?://mp\.weixin\.qq\.com/", re.IGNORECASE)


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class IngestItem:
    """单条入站内容的提取结果。"""

    kind: str  # "url" | "doc" | "audio"
    source_ref: str  # URL 或文件名
    content: str  # 提取出的文本
    stock_info: dict[str, str] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class IngestResult:
    """ingest_weixin_payload 的聚合结果。"""

    items: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok_count(self) -> int:
        return sum(1 for i in self.items if i.get("status") == "ok")


# ---------------------------------------------------------------------------
# Step 1: 内容提取
# ---------------------------------------------------------------------------


def _extract_urls(text: str) -> list[str]:
    """从文本中提取去重后的 URL 列表。"""
    if not text:
        return []
    found = _URL_RE.findall(text)
    # 去重保序，去掉尾部标点
    seen: set[str] = set()
    result: list[str] = []
    for url in found:
        cleaned = url.rstrip(".,;:!?)》）】\"'")
        if cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _fetch_url_httpx(url: str, timeout: float = 30.0) -> str:
    """用 httpx 抓取 URL 并把 HTML 转成纯文本（轻量，不依赖 GLM）。

    对公众号文章等静态页面够用；JS 渲染页面会拿不到正文。
    """
    try:
        import httpx
    except ImportError:
        return ""

    try:
        resp = httpx.get(
            url,
            timeout=timeout,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
            },
        )
        resp.raise_for_status()
        html = resp.text
    except Exception as e:
        LOGGER.warning("httpx 抓取失败 %s: %s", url, e)
        return ""

    # 轻量 HTML→text：去标签、去 script/style、解码实体
    import html as html_mod

    # 去 script/style
    html = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", html, flags=re.DOTALL | re.IGNORECASE)
    # 公众号文章：尝试提取 js_content 区块（提高信噪比）
    m = re.search(r'id="js_content"[^>]*>(.*?)</div>\s*<script', html, re.DOTALL)
    if m:
        html = m.group(1)
    # 去标签
    text = re.sub(r"<[^>]+>", "\n", html)
    # 解码 HTML 实体
    text = html_mod.unescape(text)
    # 压缩空白
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines)


def _fetch_url_glm(url: str) -> str:
    """用 GLM web-reader MCP 抓取（高质量，需要 GLM_API_KEY）。

    走 streamable HTTP MCP 协议。失败返回 ""。
    """
    if not _GLM_API_KEY:
        return ""
    try:
        import httpx
    except ImportError:
        return ""

    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "web_reader",
            "arguments": {"url": url, "return_format": "markdown"},
        },
    }
    try:
        resp = httpx.post(
            _GLM_WEB_READER_URL,
            json=payload,
            headers={"Authorization": f"Bearer {_GLM_API_KEY}"},
            timeout=45.0,
        )
        resp.raise_for_status()
        data = resp.json()
        # MCP 返回的 result.content 是 [{"type":"text","text":"..."}]
        result = data.get("result", {})
        content = result.get("content", [])
        if isinstance(content, list):
            parts = [c.get("text", "") for c in content if isinstance(c, dict)]
            return "\n".join(p for p in parts if p)
        if isinstance(result, str):
            return result
    except Exception as e:
        LOGGER.debug("GLM web-reader 抓取失败 %s: %s", url, e)
    return ""


def _fetch_url_content(url: str) -> str:
    """抓取 URL 内容：优先 GLM web-reader，降级 httpx 直抓。"""
    # 1. 优先 GLM（更干净）
    content = _fetch_url_glm(url)
    if content and len(content) > 200:
        return content
    # 2. 降级 httpx
    content = _fetch_url_httpx(url)
    if content and len(content) > 100:
        return content
    return ""


def _extract_doc_content(filepath: Path) -> tuple[str | None, str]:
    """提取文档文本（复用 ingest.py 的提取器）。

    Returns: (status, content) — status 为 None 表示成功。
    """
    ext = filepath.suffix.lower()
    try:
        if ext in _DOCX_EXTS:
            return None, _extract_docx(filepath)
        if ext in _PDF_EXTS:
            return None, _extract_pdf(filepath)
        if ext in _XLSX_EXTS:
            return None, _extract_xlsx(filepath)
        if ext in _TXT_EXTS:
            return None, _extract_txt(filepath)
    except Exception as e:
        return "error", f"文档提取失败 ({ext}): {e}"
    return "skip", f"不支持的文档类型: {ext}"


def _silk_to_wav(silk_path: Path, wav_path: Path) -> bool:
    """用 ffmpeg 把 silk 转成 wav（16kHz 单声道，适合 whisper）。

    Returns: True 成功，False 失败。
    """
    if not _FFMPEG_BIN:
        LOGGER.warning("ffmpeg 不可用，无法转码 silk")
        return False
    try:
        subprocess.run(
            [
                _FFMPEG_BIN, "-y", "-i", str(silk_path),
                "-ar", "16000", "-ac", "1", "-f", "wav",
                str(wav_path),
            ],
            capture_output=True,
            timeout=60,
            check=False,
        )
        return wav_path.exists() and wav_path.stat().st_size > 0
    except Exception as e:
        LOGGER.warning("silk 转码失败 %s: %s", silk_path, e)
        return False


def _transcribe_audio(audio_path: Path) -> str:
    """转写音频为文本。silk 先转 wav，其余直接喂 transcribe_audio。

    Returns: 转写文本，失败返回 ""。
    """
    ext = audio_path.suffix.lower()

    # silk 需要先转 wav（临时文件，在下面 finally 里清理）
    wav_path: Path | None = None
    if ext == ".silk":
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav_path = Path(tmp.name)
        if not _silk_to_wav(audio_path, wav_path):
            # 转码失败也要清理临时文件
            _safe_unlink(wav_path)
            return ""
        audio_path = wav_path

    try:
        from tools.transcription_tools import transcribe_audio  # type: ignore

        text = transcribe_audio(str(audio_path))
        if isinstance(text, str):
            return text.strip()
        return ""
    except ImportError:
        LOGGER.warning("transcription_tools 不可用（不在 hermes-agent 环境），跳过转写")
        return ""
    except Exception as e:
        LOGGER.warning("转写失败 %s: %s", audio_path, e)
        return ""
    finally:
        _safe_unlink(wav_path)


def _safe_unlink(path: Path | None) -> None:
    """安全删除文件，忽略不存在/权限错误。"""
    if path and path.exists():
        try:
            path.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Step 2: 去重
# ---------------------------------------------------------------------------


def _content_hash(content: str) -> str:
    """计算内容 hash（用于去重）。"""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


# 进程内 per-hash 串行化锁：消除「检查存在 → 写 raw」之间的 TOCTOU 竞态。
# maybe_ingest 通过 asyncio.to_thread 把多条入库并发投递到线程池，同一 content_hash
# 可能被两个线程同时通过 _find_existing_raw 检查（都未命中）后各自写一份重复 raw。
# 这里用 per-hash 锁让同一 hash 的「查+写」串行，避免进程内并发写出重复产物。
_INGEST_LOCKS_GUARD = threading.Lock()
_INGEST_LOCKS: dict[str, threading.Lock] = {}


def _get_ingest_lock(content_hash: str) -> threading.Lock:
    """获取（或创建）某个 content_hash 专属的串行化锁。"""
    with _INGEST_LOCKS_GUARD:
        lock = _INGEST_LOCKS.get(content_hash)
        if lock is None:
            lock = threading.Lock()
            _INGEST_LOCKS[content_hash] = lock
        return lock


def _find_existing_raw(domain: str, content_hash: str) -> Path | None:
    """检查 macraw 里是否已存在同 hash 的 raw 文件。

    dump_markdown 用 json.dumps 序列化字符串值，实际格式是
    ``content_hash: "<hash>"``（带双引号），所以 marker 也要带引号。
    """
    raw_dir = RAW_ROOT / domain / "raw"
    if not raw_dir.exists():
        return None
    marker = f'content_hash: "{content_hash}"'
    for md_file in raw_dir.rglob("*.md"):
        try:
            head = md_file.read_text(encoding="utf-8", errors="replace")[:2000]
            if marker in head:
                return md_file
        except OSError:
            continue
    return None


# ---------------------------------------------------------------------------
# Step 3: 写 raw（复用 ingest.py 风格的 frontmatter）
# ---------------------------------------------------------------------------


def _build_raw_path(domain: str, category: str, source_ref: str, content: str) -> Path:
    """构建 raw 文件目标路径。

    格式: macraw/<domain>/raw/<category>/<slug>.md
    """
    date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
    # 从 source_ref 或内容首行生成可读 slug
    ref_clean = re.sub(r"https?://", "", source_ref)[:40]
    slug_seed = slugify(ref_clean) or "material"
    # 截断避免文件名过长
    slug_seed = slug_seed[:30].rstrip("-_.")
    slug = f"wechat-inbound-{date_str}-{slug_seed}"
    target_dir = RAW_ROOT / domain / "raw" / category
    ensure_dir(target_dir)
    return target_dir / f"{slug}.md"


def _write_raw(
    target_path: Path,
    content: str,
    domain: str,
    category: str,
    kind: str,
    source_ref: str,
    stock_info: dict[str, str],
    content_hash: str,
) -> Path:
    """写入 raw markdown（含 frontmatter）。"""
    ensure_dir(target_path.parent)

    frontmatter: dict[str, Any] = {
        "title": target_path.stem,
        "type": "source-summary",
        "domain": domain,
        "category": category,
        "source": "wechat_inbound",
        "source_type": kind,  # url / doc / audio
        "status": "active",
        "created": now_iso(),
        "updated": now_iso(),
        "provenance": f"inbound:{source_ref}",
        "content_hash": content_hash,
        "tags": ["auto_ingested", "wechat_inbound"],
    }

    if stock_info.get("stock_code"):
        code = stock_info["stock_code"]
        if code.startswith(("6", "9")):
            code_suffix = f"{code}.SH"
        elif code.startswith(("0", "3")):
            code_suffix = f"{code}.SZ"
        elif code.startswith("8"):
            code_suffix = f"{code}.BJ"
        else:
            code_suffix = code
        frontmatter["related_stocks"] = [code_suffix]
        if stock_info.get("stock_name"):
            frontmatter["tags"].extend([stock_info["stock_name"], "个股分析"])

    body = _format_body(content, kind, source_ref)
    md_text = dump_markdown(frontmatter, body)
    target_path.write_text(md_text, encoding="utf-8")
    LOGGER.info("raw 已写入: %s", target_path)
    return target_path


def _format_body(content: str, kind: str, source_ref: str) -> str:
    """格式化 raw 正文。"""
    max_chars = 50000
    truncated = ""
    if len(content) > max_chars:
        truncated = "\n\n... (内容过长，已截断)"
        content = content[:max_chars]

    kind_label = {"url": "链接抓取", "doc": "文档提取", "audio": "语音转写"}.get(kind, "原始内容")
    header = f"## {kind_label} ({source_ref}){truncated}\n"
    return header + content.strip() + "\n"


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def ingest_weixin_payload(
    text: str,
    media_paths: list[str] | None = None,
    media_types: list[str] | None = None,
    sender_id: str = "",
    chat_id: str = "",
    chat_type: str = "",
) -> IngestResult:
    """微信入站内容统一入库。

    Args:
        text: 消息文本（可能含 URL）
        media_paths: 已下载的本地媒体文件路径列表
        media_types: 对应的 mime 类型列表（与 media_paths 等长）
        sender_id: 发送者 ID（记 frontmatter provenance）
        chat_id: 会话 ID
        chat_type: dm / group

    Returns:
        IngestResult
    """
    result = IngestResult()
    media_paths = media_paths or []
    media_types = media_types or []

    # ---- 收集所有待入库项 ----
    items: list[IngestItem] = []

    # 1. 从文本提取 URL
    for url in _extract_urls(text):
        items.append(IngestItem(kind="url", source_ref=url, content=""))

    # 2. 处理媒体附件
    for i, raw_path in enumerate(media_paths):
        p = Path(raw_path)
        if not p.exists() or not p.is_file():
            result.skipped.append(f"文件不存在: {raw_path}")
            continue
        ext = p.suffix.lower()
        if ext in _AUDIO_EXTS:
            items.append(IngestItem(kind="audio", source_ref=p.name, content="", extra={"path": str(p)}))
        elif ext in _DOCX_EXTS or ext in _PDF_EXTS or ext in _XLSX_EXTS or ext in _TXT_EXTS:
            items.append(IngestItem(kind="doc", source_ref=p.name, content="", extra={"path": str(p)}))
        else:
            result.skipped.append(f"不支持的附件类型: {p.name} ({ext})")

    if not items:
        return result

    LOGGER.info("weixin_intake: %d 项待处理 (sender=%s chat=%s)", len(items), sender_id, chat_id)

    # ---- 逐项提取内容 ----
    enriched: list[IngestItem] = []
    for item in items:
        if item.kind == "url":
            content = _fetch_url_content(item.source_ref)
            if not content:
                result.errors.append(f"URL 抓取失败: {item.source_ref}")
                continue
            item.content = content
            item.stock_info = _extract_stock_info(item.source_ref, content)
        elif item.kind == "doc":
            p = Path(item.extra.get("path", ""))
            status, content = _extract_doc_content(p)
            if status == "skip":
                result.skipped.append(content)
                continue
            if status == "error":
                result.errors.append(content)
                continue
            item.content = content
            item.stock_info = _extract_stock_info(item.source_ref, content)
        elif item.kind == "audio":
            p = Path(item.extra.get("path", ""))
            content = _transcribe_audio(p)
            if not content:
                result.errors.append(f"音频转写失败/空: {item.source_ref}")
                continue
            item.content = content
            item.stock_info = _extract_stock_info(item.source_ref, content)

        if len(item.content.strip()) < 20:
            result.skipped.append(f"内容过短，跳过: {item.source_ref}")
            continue
        enriched.append(item)

    # ---- 逐项入库 ----
    for item in enriched:
        one = _ingest_one(item, sender_id, chat_id, chat_type)
        result.items.append(one)

    LOGGER.info(
        "weixin_intake 完成: ok=%d errors=%d skipped=%d",
        result.ok_count, len(result.errors), len(result.skipped),
    )
    return result


def _ingest_one(
    item: IngestItem,
    sender_id: str,
    chat_id: str,
    chat_type: str,
) -> dict[str, Any]:
    """处理单条已提取内容的入库。"""
    chash = _content_hash(item.content)

    # 分类（纯函数，无副作用，放在锁外）
    domain, category = _classify_content(item.content, item.source_ref, item.stock_info)
    LOGGER.info("分类: kind=%s domain=%s category=%s ref=%s", item.kind, domain, category, item.source_ref)

    # 「检查存在 → 写 raw」临界区：同一 content_hash 串行化，避免并发写入重复 raw。
    # 锁是 per-hash 细粒度的，不同内容的入库仍可并行。
    with _get_ingest_lock(chash):
        existing = _find_existing_raw(domain, chash)
        if existing:
            return {
                "status": "skip",
                "reason": "duplicate",
                "kind": item.kind,
                "source_ref": item.source_ref,
                "existing": str(existing),
                "domain": domain,
                "category": category,
            }

        # 写 raw
        raw_path = _build_raw_path(domain, category, item.source_ref, item.content)
        try:
            _write_raw(raw_path, item.content, domain, category, item.kind, item.source_ref, item.stock_info, chash)
        except Exception as e:
            LOGGER.error("写 raw 失败: %s", e, exc_info=True)
            return {
                "status": "error",
                "kind": item.kind,
                "source_ref": item.source_ref,
                "message": f"写 raw 失败: {e}",
            }

    one: dict[str, Any] = {
        "status": "ok",
        "kind": item.kind,
        "source_ref": item.source_ref,
        "domain": domain,
        "category": category,
        "raw_path": str(raw_path),
        "content_hash": chash,
    }
    if item.stock_info.get("stock_code"):
        one["stock_code"] = item.stock_info["stock_code"]
    if item.stock_info.get("stock_name"):
        one["stock_name"] = item.stock_info["stock_name"]

    # 触发编译
    if _INTAKE_COMPILE and domain in ("finance", "ai", "reading"):
        compile_result = _trigger_compile(domain, category, raw_path)
        one["compile"] = compile_result
    else:
        one["compile"] = {"status": "skipped"}

    return one


# ---------------------------------------------------------------------------
# CLI 入口（手动测试用）
# ---------------------------------------------------------------------------


def main() -> int:
    """CLI: 手动测试入库。

    用法:
        python -m skills.rainevo.wiki_manager.weixin_intake <url>
        python -m skills.rainevo.wiki_manager.weixin_intake --file /path/to/doc.pdf
    """
    import argparse
    import json

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    parser = argparse.ArgumentParser(description="微信入站内容入库（手动测试）")
    parser.add_argument("url", nargs="?", help="要入库的 URL")
    parser.add_argument("--file", help="要入库的本地文件路径")
    parser.add_argument("--text", help="包含 URL 的文本")
    args = parser.parse_args()

    media_paths: list[str] = []
    text = args.text or ""

    if args.file:
        media_paths.append(args.file)
    if args.url:
        text = (text + " " + args.url).strip()

    if not text and not media_paths:
        parser.error("至少提供 url 或 --file")

    r = ingest_weixin_payload(text=text, media_paths=media_paths)
    print(json.dumps({"items": r.items, "skipped": r.skipped, "errors": r.errors}, ensure_ascii=False, indent=2))
    return 0 if r.errors == [] else 1


if __name__ == "__main__":
    raise SystemExit(main())
