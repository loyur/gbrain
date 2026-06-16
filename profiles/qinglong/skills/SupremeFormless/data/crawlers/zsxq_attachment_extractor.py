"""
zsxq_attachment_extractor.py - 知识星球附件下载和文本提取。

支持：
- PDF：pdfminer.six
- DOCX：python-docx（降级到 textutil）
- DOC：textutil（macOS 内置）
- MP3：本地 SenseVoice/FunASR（降级到 faster-whisper）
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("zsxq_attachment_extractor")

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_EXTRACT_TOOLS_PYTHON = WORKSPACE_ROOT / "venvs" / "zsxq-extract-py311" / "bin" / "python"
DEFAULT_SENSEVOICE_MODEL_DIR = WORKSPACE_ROOT / "model" / "modelscope" / "models" / "iic" / "SenseVoiceSmall"
CACHE_DIR = Path(__file__).resolve().parent / "run" / "zsxq_attachments"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
COOKIE_PATH = Path.home() / ".config" / "zsxq_cookies.json"

MAX_FILE_SIZE = 50 * 1024 * 1024
MAX_PAGES = 50
DOWNLOAD_TIMEOUT = 120
EXTRACT_TIMEOUT = 900
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt", ".mp3"}
AUDIO_EXTENSIONS = {".mp3"}
_URL_RE = re.compile(r"https?://[^\s]+")


class ZsxqAttachmentExtractor:
    """知识星球附件下载和文本提取器。"""

    def __init__(self, *, cleanup_after_extract: Optional[bool] = None):
        if cleanup_after_extract is None:
            cleanup_after_extract = os.environ.get("ZSXQ_ATTACHMENT_CLEANUP", "").strip().lower() in {
                "1",
                "true",
                "yes",
                "on",
            }
        self.cleanup_after_extract = cleanup_after_extract

    def extract_attachment_meta(self, body: dict) -> List[Dict[str, Any]]:
        """
        从 topic body 中提取附件元数据。
        知识星球 API 返回的 files 字段通常在 body.files 中。
        """
        files_raw = body.get("files") or []
        if not isinstance(files_raw, list):
            return []

        metas: List[Dict[str, Any]] = []
        for item in files_raw:
            if not isinstance(item, dict):
                continue

            file_id = item.get("file_id") or item.get("id") or ""
            name = item.get("name") or item.get("filename") or ""
            url = item.get("url") or item.get("download_url") or item.get("file_url") or ""
            size = self._safe_int(item.get("size") or item.get("file_size"))
            file_type = item.get("type") or ""
            mime = item.get("mime_type") or item.get("mime") or ""
            ext = Path(str(name)).suffix.lower()

            if not name or (not url and not file_id):
                continue
            if ext not in ALLOWED_EXTENSIONS and not file_type and not mime:
                continue

            metas.append(
                {
                    "file_id": str(file_id),
                    "name": str(name),
                    "url": str(url),
                    "size": size,
                    "type": file_type,
                    "mime": mime,
                    "ext": ext,
                }
            )

        return metas

    def download_and_extract(self, file_meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """下载附件并提取文本。返回结果 dict 或 None。"""
        url = str(file_meta.get("url") or "")
        name = str(file_meta.get("name") or "unknown")
        file_id = str(file_meta.get("file_id") or "")
        ext = str(file_meta.get("ext") or Path(name).suffix.lower())
        audio_mode = os.environ.get("ZSXQ_ATTACHMENT_AUDIO_MODE", "defer").strip().lower()

        if not url:
            url = self._resolve_download_url(file_id)
            if not url:
                logger.warning("附件 %s 无下载 URL，跳过", name)
                return None
        if ext not in ALLOWED_EXTENSIONS:
            logger.warning("附件 %s 格式 %s 不支持，跳过", name, ext)
            return None
        if ext in AUDIO_EXTENSIONS and audio_mode == "skip":
            logger.info("音频附件 %s 按配置跳过", name)
            return None

        size = self._safe_int(file_meta.get("size"))
        if size > MAX_FILE_SIZE:
            logger.warning("附件 %s 大小 %d 超过限制 %d，跳过", name, size, MAX_FILE_SIZE)
            return None

        cache_key = self._cache_key(file_id, url)
        cache_path = CACHE_DIR / f"{cache_key}{ext}"

        if not cache_path.exists():
            try:
                self._download_file(url, cache_path, name)
            except Exception as exc:
                logger.warning("附件 %s 下载失败: %s", name, self._safe_error(exc))
                return None
        else:
            logger.info("附件 %s 使用缓存: %s", name, cache_path)

        if ext in AUDIO_EXTENSIONS and audio_mode == "defer":
            return {
                "file_id": file_id,
                "name": name,
                "cache_path": str(cache_path),
                "cleaned_up": False,
                "audio_deferred": True,
                "extracted_text": "",
                "char_count": 0,
            }

        extracted_ok = False
        cleaned_up = False
        try:
            text = self._extract_text(cache_path, ext)
            if text is None:
                logger.warning("附件 %s 文本提取失败", name)
                text = ""
            extracted_ok = bool(text.strip())
        finally:
            if self.cleanup_after_extract and extracted_ok:
                try:
                    cache_path.unlink(missing_ok=True)
                    cleaned_up = True
                    logger.info("附件提取后已清理: %s", cache_path)
                except Exception as exc:
                    logger.warning("附件清理失败 %s: %s", cache_path, self._safe_error(exc))

        return {
            "file_id": file_id,
            "name": name,
            "cache_path": "" if cleaned_up else str(cache_path),
            "cleaned_up": cleaned_up,
            "audio_deferred": False,
            "extracted_text": text,
            "char_count": len(text),
        }

    @staticmethod
    def _cache_key(file_id: str, url: str) -> str:
        if file_id:
            return re.sub(r"[^A-Za-z0-9_.-]+", "_", file_id)[:80]
        return hashlib.md5(url.encode("utf-8")).hexdigest()[:16]

    def _download_file(self, url: str, target_path: Path, name: str) -> None:
        """下载文件到缓存目录。"""
        logger.info("下载附件: %s -> %s", name, target_path)
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"},
        )
        with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp:
            content_length = int(resp.headers.get("Content-Length") or 0)
            if content_length > MAX_FILE_SIZE:
                raise ValueError(f"文件大小 {content_length} 超过限制 {MAX_FILE_SIZE}")

            bytes_written = 0
            with target_path.open("wb") as handle:
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    bytes_written += len(chunk)
                    if bytes_written > MAX_FILE_SIZE:
                        handle.close()
                        target_path.unlink(missing_ok=True)
                        raise ValueError(f"文件大小超过限制 {MAX_FILE_SIZE}")
                    handle.write(chunk)
        logger.info("附件下载完成: %s (%d bytes)", name, target_path.stat().st_size)

    def _resolve_download_url(self, file_id: str) -> str:
        """Resolve ZSXQ file_id to a signed download URL using the browser token."""
        if not file_id:
            return ""
        access_token = self._load_access_token()
        if not access_token:
            logger.warning("附件 file_id=%s 缺少 ZSXQ_ACCESS_TOKEN，无法获取下载 URL", file_id)
            return ""

        url = f"https://api.zsxq.com/v2/files/{urllib.parse.quote(file_id)}/download_url"
        req = urllib.request.Request(
            url,
            headers={
                "Cookie": f"zsxq_access_token={access_token}",
                "x-t": str(int(time.time() * 1000)),
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://wx.zsxq.com/",
                "Origin": "https://wx.zsxq.com",
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:
            logger.warning("附件 file_id=%s 获取下载 URL 失败: %s", file_id, self._safe_error(exc))
            return ""

        resp_data = payload.get("resp_data") if isinstance(payload, dict) else None
        download_url = resp_data.get("download_url") if isinstance(resp_data, dict) else ""
        return str(download_url or "")

    @staticmethod
    def _load_access_token() -> str:
        token = os.environ.get("ZSXQ_ACCESS_TOKEN", "").strip()
        if token:
            return token
        try:
            data = json.loads(COOKIE_PATH.read_text())
        except Exception:
            return ""
        return str(data.get("zsxq_access_token") or "").strip()

    @staticmethod
    def _safe_int(value: Any) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    def _extract_text(self, file_path: Path, ext: str) -> Optional[str]:
        """根据后缀调用对应的文本提取方法。"""
        ext = ext.lower()
        try:
            if ext == ".pdf":
                return self._extract_pdf(file_path)
            if ext == ".docx":
                return self._extract_docx(file_path)
            if ext == ".doc":
                return self._extract_doc(file_path)
            if ext == ".txt":
                return file_path.read_text("utf-8", errors="replace").strip()
            if ext in AUDIO_EXTENSIONS:
                return self._extract_audio(file_path)
            logger.warning("不支持的附件格式: %s", ext)
            return None
        except Exception as exc:
            logger.error("文本提取失败 %s: %s", file_path.name, self._safe_error(exc))
            return None

    def _extract_pdf(self, path: Path) -> Optional[str]:
        """PDF 文本提取。优先 pdfminer.six。"""
        try:
            from pdfminer.high_level import extract_text as pdfminer_extract

            text = pdfminer_extract(str(path), page_numbers=range(MAX_PAGES))
            if text and text.strip():
                return text.strip()
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("pdfminer 提取失败 %s: %s", path.name, self._safe_error(exc))

        docling_text = self._extract_docling(path)
        if docling_text:
            return docling_text

        return self._textutil_extract(path)

    def _extract_docx(self, path: Path) -> Optional[str]:
        """DOCX 文本提取。优先 python-docx。"""
        try:
            from docx import Document

            doc = Document(str(path))
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            if paragraphs:
                return "\n".join(paragraphs)
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("python-docx 提取失败 %s: %s", path.name, self._safe_error(exc))

        docling_text = self._extract_docling(path)
        if docling_text:
            return docling_text

        return self._textutil_extract(path)

    def _extract_doc(self, path: Path) -> Optional[str]:
        """老版 DOC 格式。使用 textutil（macOS 内置）。"""
        return self._textutil_extract(path)

    def _extract_audio(self, path: Path) -> Optional[str]:
        """音频转写。只使用本地模型：SenseVoice 优先，faster-whisper 兜底。"""
        local_text = self._extract_audio_sensevoice(path)
        if local_text:
            return local_text

        local_text = self._extract_audio_faster_whisper(path)
        if local_text:
            return local_text

        logger.warning("音频附件 %s 本地模型转写失败", path.name)
        return None

    def _extract_audio_sensevoice(self, path: Path) -> Optional[str]:
        python_bin = self._extract_tools_python()
        if not python_bin:
            return None
        configured = os.environ.get("ZSXQ_SENSEVOICE_MODEL_DIR", "").strip()
        model_dir = Path(configured) if configured else DEFAULT_SENSEVOICE_MODEL_DIR
        if not model_dir.exists():
            logger.warning("SenseVoice 模型不存在: %s", model_dir)
            return None
        language = os.environ.get("ZSXQ_AUDIO_LANGUAGE", "zh").strip() or "zh"
        device = os.environ.get("ZSXQ_SENSEVOICE_DEVICE", "cpu").strip() or "cpu"
        script = r"""
import contextlib
import os
import re
import sys

model_dir = os.environ["ZSXQ_SENSEVOICE_MODEL_DIR"]
language = os.environ.get("ZSXQ_AUDIO_LANGUAGE", "zh") or "zh"
device = os.environ.get("ZSXQ_SENSEVOICE_DEVICE", "cpu") or "cpu"

with contextlib.redirect_stdout(sys.stderr):
    from funasr import AutoModel

    model = AutoModel(
        model=model_dir,
        trust_remote_code=True,
        vad_model="fsmn-vad",
        vad_kwargs={"max_single_segment_time": 30000},
        disable_update=True,
        device=device,
    )
    result = model.generate(
        input=sys.argv[1],
        cache={},
        language=language,
        use_itn=True,
        batch_size_s=60,
        merge_vad=True,
        merge_length_s=15,
    )
texts = []
if isinstance(result, list):
    for item in result:
        if isinstance(item, dict):
            texts.append(str(item.get("text") or ""))
        else:
            texts.append(str(item))
elif isinstance(result, dict):
    texts.append(str(result.get("text") or ""))
else:
    texts.append(str(result or ""))

text = "\n".join(part.strip() for part in texts if part and part.strip())
text = re.sub(r"<\|[^>]+?\|>", "", text)
print(text.strip())
"""
        env = {
            "MODELSCOPE_CACHE": os.environ.get("MODELSCOPE_CACHE", str(WORKSPACE_ROOT / "model" / "modelscope")),
            "ZSXQ_SENSEVOICE_MODEL_DIR": str(model_dir),
            "ZSXQ_AUDIO_LANGUAGE": language,
            "ZSXQ_SENSEVOICE_DEVICE": device,
        }
        return self._run_external_python(python_bin, script, [str(path)], timeout=EXTRACT_TIMEOUT, extra_env=env)

    def _extract_docling(self, path: Path) -> Optional[str]:
        python_bin = self._extract_tools_python()
        if not python_bin:
            return None
        script = r"""
import sys
from docling.document_converter import DocumentConverter

result = DocumentConverter().convert(sys.argv[1])
text = result.document.export_to_markdown()
print(text or "")
"""
        return self._run_external_python(python_bin, script, [str(path)], timeout=EXTRACT_TIMEOUT)

    def _extract_audio_faster_whisper(self, path: Path) -> Optional[str]:
        python_bin = self._extract_tools_python()
        if not python_bin:
            return None
        model_name = os.environ.get("ZSXQ_FASTER_WHISPER_MODEL", "small").strip() or "small"
        language = os.environ.get("ZSXQ_AUDIO_LANGUAGE", "zh").strip() or "zh"
        script = r"""
import os
import sys
from faster_whisper import WhisperModel

model_name = os.environ.get("ZSXQ_FASTER_WHISPER_MODEL", "small")
language = os.environ.get("ZSXQ_AUDIO_LANGUAGE", "zh") or None
model = WhisperModel(model_name, device="auto", compute_type=os.environ.get("ZSXQ_FASTER_WHISPER_COMPUTE", "int8"))
segments, info = model.transcribe(sys.argv[1], language=language, vad_filter=True)
print("\n".join(segment.text.strip() for segment in segments if segment.text and segment.text.strip()))
"""
        env = {
            "ZSXQ_FASTER_WHISPER_MODEL": model_name,
            "ZSXQ_AUDIO_LANGUAGE": language,
            "ZSXQ_FASTER_WHISPER_COMPUTE": os.environ.get("ZSXQ_FASTER_WHISPER_COMPUTE", "int8"),
        }
        return self._run_external_python(python_bin, script, [str(path)], timeout=EXTRACT_TIMEOUT, extra_env=env)

    @staticmethod
    def _extract_tools_python() -> str:
        configured = os.environ.get("ZSXQ_EXTRACT_TOOLS_PYTHON", "").strip()
        candidate = Path(configured) if configured else DEFAULT_EXTRACT_TOOLS_PYTHON
        return str(candidate) if candidate.exists() else ""

    def _run_external_python(
        self,
        python_bin: str,
        script: str,
        args: List[str],
        *,
        timeout: int,
        extra_env: Optional[Dict[str, str]] = None,
    ) -> Optional[str]:
        env = os.environ.copy()
        if extra_env:
            env.update(extra_env)
        try:
            result = subprocess.run(
                [python_bin, "-c", script, *args],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
            )
        except Exception as exc:
            logger.warning("外部提取工具执行失败 %s: %s", Path(args[0]).name if args else "", self._safe_error(exc))
            return None
        if result.returncode != 0:
            logger.warning(
                "外部提取工具返回失败 %s rc=%s stderr=%s",
                Path(args[0]).name if args else "",
                result.returncode,
                (result.stderr or "").strip()[:500],
            )
            return None
        return (result.stdout or "").strip()

    def _textutil_extract(self, path: Path) -> Optional[str]:
        """使用 macOS textutil 提取文本。"""
        try:
            result = subprocess.run(
                ["textutil", "-stdout", "-format", path.suffix.lstrip("."), "-convert", "txt", str(path)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
            if result.stderr.strip():
                logger.warning("textutil 提取失败 %s: %s", path.name, self._safe_text(result.stderr))
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            logger.warning("textutil 提取失败 %s: %s", path.name, self._safe_error(exc))
        return None

    @classmethod
    def _safe_error(cls, exc: Exception) -> str:
        if isinstance(exc, urllib.error.HTTPError):
            return f"HTTP Error {exc.code}: {exc.reason}"
        return cls._safe_text(str(exc))

    @staticmethod
    def _safe_text(text: str) -> str:
        def _redact(match: re.Match[str]) -> str:
            parsed = urllib.parse.urlsplit(match.group(0))
            return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))

        return _URL_RE.sub(_redact, text)
