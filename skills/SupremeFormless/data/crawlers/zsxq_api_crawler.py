#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
知识星球导入器（Browser Relay 工作流）

说明：
- 不再使用 ZSXQ_COOKIE / 直接 API 抓取。
- 改为：在已登录知识星球的浏览器标签页中，通过 Browser Relay / 浏览器导出结构化 JSON，
  再由本脚本负责标准化并写入 sf.news_data。
- 本脚本不负责打开浏览器、不负责 attach relay、不保存 cookie。

推荐流程：
1. 在用户浏览器中登录知识星球并打开目标星球/话题页
2. 使用 Browser Relay 连接到该标签页
3. 将页面中提取出的 topic 列表保存为 JSON 文件
4. 运行：
   python3 modules/zsxq_api_crawler.py --group-id <group_id> --input exported_topics.json --group-name "xxx"

输入 JSON 约定：
- 顶层可以是 list[topic]
- 或 {"topics": [...]} / {"items": [...]} / {"data": [...]} / {"resp_data": {"topics": [...]}}
- topic 结构尽量贴近知识星球页面/接口常见字段；本脚本会尽量兼容 talk/q&a/solution/task 这几类内容
"""

from __future__ import annotations

import argparse
import html
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import psycopg

from skills.SupremeFormless.core.framework.models import NewsItem
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_item
from skills.SupremeFormless.data.crawlers.postgres_text import remove_nul_bytes, sanitize_postgres_text
from skills.SupremeFormless.data.crawlers.zsxq_attachment_extractor import ZsxqAttachmentExtractor


WEB_BASE = "https://wx.zsxq.com"

DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("DB_PORT", 5432)),
    "dbname": os.environ.get("DB_NAME", "supremeformless"),
    "user": os.environ.get("DB_USER", "postgres"),
    "password": os.environ.get("DB_PASSWORD", ""),
}

_LOW_QUALITY_TITLE_PATTERNS = re.compile(
    r"(晨报|早报|晚报|午评|收评|复盘|快讯汇总|精选问答|置顶说明|入圈须知|请假|打卡)$"
)
_STOCK_CODE_RE = re.compile(r"\b([036]\d{5}|8\d{5})\b")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_E_TITLE_TAG_RE = re.compile(r"""<e\b[^>]*\btitle\s*=\s*(["'])(.*?)\1[^>]*/?>""", re.IGNORECASE | re.DOTALL)
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass
class ZsxqPost:
    topic_id: str
    group_id: str
    group_name: str
    topic_type: str
    author: str
    title: str
    content: str
    pub_date: str
    source_url: str
    likes: int = 0
    comments: int = 0
    images: Optional[List[str]] = None
    files: Optional[List[Dict[str, Any]]] = None
    raw: Optional[dict] = None


class ZsxqImporter:
    def __init__(self, group_id: str, *, group_name: str = "", early_exit_threshold: int = 3, skip_preprocess: bool = False, process_attachments: bool = False):
        self.group_id = str(group_id)
        self.group_name = (group_name or f"group_{group_id}").strip()
        self._stock_name_map: Optional[Dict[str, str]] = None
        self._early_exit_threshold = max(1, early_exit_threshold)
        self._skip_preprocess = skip_preprocess
        self._process_attachments_flag = process_attachments

    def get_conn(self):
        return psycopg.connect(**DB_CONFIG)

    def _msg_id_exists_batch(self, msg_ids: List[str]) -> set[str]:
        """批量检查 msg_id 是否已存在。"""
        if not msg_ids:
            return set()

        conn = self.get_conn()
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT msg_id FROM news_data WHERE msg_id = ANY(%s)",
                (msg_ids,),
            )
            return {row[0] for row in cur.fetchall()}
        finally:
            cur.close()
            conn.close()

    @staticmethod
    def _compute_title_hash(title: str) -> str:
        return hashlib.sha256((title or "").strip().encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def _is_cross_source_dup(cur, title_hash: str, pub_date: str, current_msg_id: Optional[str] = None) -> bool:
        cur.execute(
            """
            SELECT 1
              FROM news_data
             WHERE title_hash = %s
               AND DATE(COALESCE(pub_date, created_at)) = DATE(%s)
               AND (%s::text IS NULL OR msg_id <> %s::text)
             LIMIT 1
            """,
            (title_hash, pub_date, current_msg_id, current_msg_id),
        )
        return cur.fetchone() is not None

    def import_topics(self, topics: List[dict], *, skip_existing: bool = True, group_name: Optional[str] = None) -> dict:
        actual_group_name = (group_name or self.group_name or f"group_{self.group_id}").strip()
        stats = {"fetched": len(topics), "saved": 0, "updated": 0, "skipped": 0, "failed": 0, "early_stopped": False}
        normalized_posts: List[tuple[dict, ZsxqPost, str]] = []

        for topic in topics:
            try:
                post = self.normalize_topic(topic, group_name=actual_group_name)
                if not post or (self.should_skip_post(post) and not post.files):
                    stats["skipped"] += 1
                    continue
                msg_id = self.build_msg_id(post)
                normalized_posts.append((topic, post, msg_id))
            except Exception as exc:
                stats["failed"] += 1
                print(f"[WARN] 预处理 topic 失败 {topic.get('topic_id')}: {exc}")

        existing_ids = self._msg_id_exists_batch([msg_id for _, _, msg_id in normalized_posts]) if skip_existing else set()
        conn = self.get_conn()
        cur = conn.cursor()
        try:
            try:
                with conn.transaction():
                    consecutive_existing = 0
                    for topic, post, msg_id in normalized_posts:
                        try:
                            with conn.transaction():
                                existed = msg_id in existing_ids
                                if skip_existing and existed:
                                    consecutive_existing += 1
                                    stats["skipped"] += 1
                                    if consecutive_existing >= self._early_exit_threshold:
                                        print(f"[INFO] 命中连续 {self._early_exit_threshold} 条已存在 topic，提前结束导入")
                                        stats["early_stopped"] = True
                                        break
                                    continue

                                consecutive_existing = 0
                                if self._process_attachments_flag:
                                    self._process_attachments(post)
                                stock_codes = self.parse_stock_codes(post.content)
                                stock_names = self.get_stock_names(stock_codes)
                                changed = self.save_news(cur, post, msg_id, stock_codes, stock_names)

                            if not changed:
                                stats["skipped"] += 1
                            else:
                                stats["updated" if existed else "saved"] += 1
                        except Exception as exc:
                            stats["failed"] += 1
                            print(f"[WARN] 处理 topic 失败 {topic.get('topic_id')}: {exc}")
            except Exception as exc:
                rolled_back = stats["saved"] + stats["updated"]
                if rolled_back:
                    stats["failed"] += rolled_back
                    stats["saved"] = 0
                    stats["updated"] = 0
                print(f"[WARN] group {self.group_id} 导入事务提交失败，已整批回滚: {exc}")
        finally:
            cur.close()
            conn.close()
        return stats

    def save_news(self, cur, post: ZsxqPost, msg_id: str, stock_codes: List[str], stock_names: List[str]) -> bool:
        title = remove_nul_bytes(post.title)
        content = remove_nul_bytes(post.content)
        group_name = remove_nul_bytes(post.group_name)
        author = remove_nul_bytes(post.author)
        source_url = remove_nul_bytes(post.source_url)
        stock_codes = sanitize_postgres_text(stock_codes or [])
        stock_names = sanitize_postgres_text(stock_names or [])
        images_json = json.dumps(sanitize_postgres_text(post.images or []), ensure_ascii=False)
        attachments = self._build_attachment_extended_fields(sanitize_postgres_text(post.files or []))
        content_hash = self._content_hash(title, content)
        title_hash = self._compute_title_hash(title)

        if self._is_cross_source_dup(cur, title_hash, post.pub_date, current_msg_id=msg_id):
            return False

        item = NewsItem(
            msg_id=msg_id,
            title=title,
            content=content,
            source="知识星球",
            category="知识星球",
            author=author,
            url=source_url,
            stock_codes=stock_codes,
            title_hash=title_hash,
            extra={"stock_names": stock_names, "group_name": group_name},
        )
        if not self._skip_preprocess:
            preprocess_news_item(item, source_name="zsxq")
        stock_codes = sanitize_postgres_text(item.stock_codes or stock_codes)
        stocks_json = json.dumps(stock_codes, ensure_ascii=False)
        if attachments:
            extra = dict(item.extra or {})
            zsxq_extra = extra.get("zsxq")
            if not isinstance(zsxq_extra, dict):
                zsxq_extra = {}
            zsxq_extra["attachments"] = attachments
            extra["zsxq"] = zsxq_extra
            item.extra = extra
        item.extra = sanitize_postgres_text(item.extra or {})

        params = (
            msg_id,
            "知识星球",
            group_name,
            author,
            title,
            content,
            stocks_json,
            None,
            50,
            source_url,
            images_json,
            post.likes,
            post.comments,
            post.pub_date,
            title_hash,
            stock_codes,
            stock_names,
            "知识星球",
            source_url,
            content_hash,
            psycopg.types.json.Jsonb(item.extra),
        )
        cur.execute(
            """
            WITH updated AS (
                UPDATE news_data
                   SET source = %s,
                       group_name = %s,
                       author = %s,
                       title = %s,
                       content = %s,
                       stocks = %s,
                       sentiment = %s,
                       score = %s,
                       url = %s,
                       images = %s::jsonb,
                       likes = %s,
                       comments = %s,
                       pub_date = %s,
                       title_hash = %s,
                       stock_codes = %s,
                       stock_names = %s,
                       category = %s,
                       source_url = %s,
                       content_hash = %s,
                       extended_fields = %s,
                       updated_at = NOW()
                 WHERE msg_id = %s OR content_hash = %s
             RETURNING 1
            )
            INSERT INTO news_data (
                msg_id, source, group_name, author, title, content,
                stocks, sentiment, score, url, images, likes, comments,
                pub_date, created_at, title_hash, stock_codes, stock_names,
                category, source_url, content_hash, extended_fields
            )
            SELECT
                %s, %s, %s, %s, %s::text, %s::text,
                %s::jsonb, %s, %s, %s, %s::jsonb, %s, %s,
                %s, NOW(), %s, %s::text[], %s::text[],
                %s, %s, %s::text, %s
            WHERE NOT EXISTS (SELECT 1 FROM updated)
            ON CONFLICT (msg_id) DO UPDATE SET
                source = EXCLUDED.source,
                group_name = EXCLUDED.group_name,
                author = EXCLUDED.author,
                title = EXCLUDED.title,
                content = EXCLUDED.content,
                stocks = EXCLUDED.stocks,
                sentiment = EXCLUDED.sentiment,
                score = EXCLUDED.score,
                url = EXCLUDED.url,
                images = EXCLUDED.images,
                likes = EXCLUDED.likes,
                comments = EXCLUDED.comments,
                pub_date = EXCLUDED.pub_date,
                title_hash = EXCLUDED.title_hash,
                stock_codes = EXCLUDED.stock_codes,
                stock_names = EXCLUDED.stock_names,
                category = EXCLUDED.category,
                source_url = EXCLUDED.source_url,
                content_hash = EXCLUDED.content_hash,
                extended_fields = EXCLUDED.extended_fields,
                updated_at = NOW()
            """,
            params[1:] + (msg_id, content_hash) + params,
        )
        return True

    def news_exists(self, cur, msg_id: str) -> bool:
        cur.execute("SELECT 1 FROM news_data WHERE msg_id = %s LIMIT 1", (msg_id,))
        return cur.fetchone() is not None

    def build_msg_id(self, post: ZsxqPost) -> str:
        """基于不可变标识生成 msg_id：group_id + topic_id。"""
        return f"zsxq:{post.group_id}:{post.topic_id}"

    def _process_attachments(self, post: ZsxqPost) -> None:
        """下载附件并将可提取文本追加到正文；失败不阻塞主导入流程。"""
        if not post.files:
            return

        extractor = ZsxqAttachmentExtractor()
        for file_meta in post.files:
            if not isinstance(file_meta, dict):
                continue
            try:
                result = extractor.download_and_extract(file_meta)
            except Exception as exc:
                print(f"[WARN] 附件处理失败 {file_meta.get('name', '')}: {type(exc).__name__}")
                continue
            if not result:
                continue

            file_meta["extraction"] = {
                "cache_path": result.get("cache_path", ""),
                "cleaned_up": bool(result.get("cleaned_up", False)),
                "audio_deferred": bool(result.get("audio_deferred", False)),
                "char_count": result.get("char_count", 0),
            }
            extracted_text = result.get("extracted_text") or ""
            if extracted_text:
                post.content = (
                    f"{post.content or ''}\n\n"
                    f"[附件内容：{result.get('name') or file_meta.get('name') or 'unknown'}]\n"
                    f"{extracted_text}"
                ).strip()

    @staticmethod
    def _build_attachment_extended_fields(files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        attachments: List[Dict[str, Any]] = []
        for file_meta in files:
            if not isinstance(file_meta, dict):
                continue
            extraction = file_meta.get("extraction")
            if not isinstance(extraction, dict):
                extraction = {}
            attachments.append(
                {
                    "file_id": str(file_meta.get("file_id") or ""),
                    "name": str(file_meta.get("name") or ""),
                    "size": ZsxqImporter._safe_int(file_meta.get("size")),
                    "type": file_meta.get("type") or "",
                    "mime": file_meta.get("mime") or "",
                    "ext": file_meta.get("ext") or "",
                    "cache_path": extraction.get("cache_path", ""),
                    "cleaned_up": bool(extraction.get("cleaned_up", False)),
                    "audio_deferred": bool(extraction.get("audio_deferred", False)),
                    "char_count": ZsxqImporter._safe_int(extraction.get("char_count")),
                }
            )
        return attachments

    @staticmethod
    def _safe_int(value: Any) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    def should_skip_post(self, post: ZsxqPost) -> bool:
        if not post.content or len(post.content.strip()) < 20:
            return True
        if _LOW_QUALITY_TITLE_PATTERNS.search(post.title or ""):
            return True
        return False

    def load_stock_name_map(self) -> Dict[str, str]:
        if self._stock_name_map is not None:
            return self._stock_name_map
        mapping: Dict[str, str] = {}
        conn = self.get_conn()
        cur = conn.cursor()
        try:
            cur.execute("SELECT ts_code, name FROM stock_basic WHERE name IS NOT NULL AND name <> ''")
            for ts_code, name in cur.fetchall():
                mapping[str(name).strip()] = str(ts_code).strip()
        finally:
            cur.close()
            conn.close()
        self._stock_name_map = mapping
        return mapping

    def parse_stock_codes(self, text: str) -> List[str]:
        codes = set()
        for code in _STOCK_CODE_RE.findall(text or ""):
            if code.startswith("6"):
                codes.add(f"{code}.SH")
            elif code.startswith(("0", "3")):
                codes.add(f"{code}.SZ")
            elif code.startswith("8"):
                codes.add(f"{code}.BJ")

        stock_name_map = self.load_stock_name_map()
        for name, ts_code in sorted(stock_name_map.items(), key=lambda x: len(x[0]), reverse=True):
            if len(name) >= 2 and name in (text or ""):
                codes.add(ts_code)
        return list(codes)[:20]

    def get_stock_names(self, ts_codes: List[str]) -> List[str]:
        if not ts_codes:
            return []
        conn = self.get_conn()
        cur = conn.cursor()
        try:
            cur.execute("SELECT ts_code, name FROM stock_basic WHERE ts_code = ANY(%s)", (ts_codes,))
            mapping = {ts_code: name for ts_code, name in cur.fetchall()}
            return [mapping[c] for c in ts_codes if c in mapping]
        finally:
            cur.close()
            conn.close()

    def normalize_topic(self, topic: dict, group_name: str = "") -> Optional[ZsxqPost]:
        topic_id = str(topic.get("topic_id") or topic.get("id") or "")
        topic_type = topic.get("type") or topic.get("topic_type") or "talk"
        body = self._extract_topic_body(topic)
        if not body:
            return None

        extractor = ZsxqAttachmentExtractor()
        files = extractor.extract_attachment_meta(body) or extractor.extract_attachment_meta(topic)
        text = self._extract_text(body)
        if not text and not files:
            return None
        if not text:
            text = "附件：" + "、".join(f.get("name", "") for f in files if isinstance(f, dict))
        title = self._build_title(topic_type, text)
        author = self._extract_author_name(body, topic_type)
        images = self._extract_images(body)
        create_time = self._topic_create_time(topic) or topic.get("create_time") or topic.get("created_at") or ""
        pub_date = self._normalize_pub_date(create_time)
        source_url = topic.get("source_url") or topic.get("url") or (f"{WEB_BASE}/topic/{topic_id}" if topic_id else WEB_BASE)
        likes = self._extract_likes(topic)
        comments = self._extract_comments(topic)

        return ZsxqPost(
            topic_id=topic_id or hashlib.md5((title + pub_date).encode("utf-8")).hexdigest()[:12],
            group_id=str(topic.get("group_id") or self.group_id),
            group_name=(group_name or topic.get("group_name") or self.group_name or f"group_{self.group_id}").strip(),
            topic_type=topic_type,
            author=author,
            title=title,
            content=text,
            pub_date=pub_date,
            source_url=source_url,
            likes=likes,
            comments=comments,
            images=images,
            files=files,
            raw=topic,
        )

    def _extract_topic_body(self, topic: dict) -> Optional[dict]:
        t = topic.get("type") or topic.get("topic_type")
        if t == "talk":
            return topic.get("talk") or topic.get("body") or topic
        if t == "q&a":
            return topic.get("answer") or topic.get("question") or topic.get("body") or topic
        if t == "solution":
            return topic.get("solution") or topic.get("body") or topic
        if t == "task":
            return topic.get("task") or topic.get("body") or topic
        return topic.get(t) if t and isinstance(topic.get(t), dict) else topic.get("body") or topic

    def _extract_text(self, body: dict) -> str:
        chunks: List[str] = []
        for key in ("text", "description", "answer", "question", "topic_title", "title", "content"):
            value = body.get(key)
            if isinstance(value, str) and value.strip():
                chunks.append(value)
        article = body.get("article") or {}
        if isinstance(article, dict):
            for key in ("title", "content"):
                value = article.get(key)
                if isinstance(value, str) and value.strip():
                    chunks.append(value)
        text = "\n\n".join(chunks).strip()
        text = self._html_to_text(text)
        return self._normalize_whitespace(text, keep_newline=True)

    def _extract_images(self, body: dict) -> List[str]:
        urls: List[str] = []
        images = body.get("images") or []
        if isinstance(images, list):
            for item in images:
                if isinstance(item, dict):
                    for key in ("large", "original", "thumbnail", "url"):
                        val = item.get(key)
                        if isinstance(val, dict):
                            val = val.get("url")
                        if isinstance(val, str) and val:
                            urls.append(val)
                            break
                        if isinstance(val, list) and val:
                            first = val[0]
                            if isinstance(first, str):
                                urls.append(first)
                                break
        return urls[:20]

    def _extract_author_name(self, body: dict, topic_type: str) -> str:
        owner = body.get("owner") or body.get("author") or {}
        if isinstance(owner, str):
            return owner.strip()
        if topic_type == "q&a" and body.get("anonymous"):
            return "匿名用户"
        return (owner.get("name") or owner.get("nickname") or "").strip()

    def _extract_likes(self, topic: dict) -> int:
        for key in ("likes_count", "dig_count", "like_count"):
            val = topic.get(key)
            if isinstance(val, int):
                return val
        return 0

    def _extract_comments(self, topic: dict) -> int:
        for key in ("comments_count", "comment_count"):
            val = topic.get(key)
            if isinstance(val, int):
                return val
        comments = topic.get("show_comments") or topic.get("comments") or []
        return len(comments) if isinstance(comments, list) else 0

    @staticmethod
    def _html_to_text(text: str) -> str:
        text = text.replace("<br>", "\n").replace("<br/>", "\n").replace("<br />", "\n")

        def _replace_e_tag(match: re.Match) -> str:
            return html.unescape(match.group(2))

        text = _E_TITLE_TAG_RE.sub(_replace_e_tag, text)
        text = _HTML_TAG_RE.sub("", text)
        return html.unescape(text).replace("\xa0", " ")

    @staticmethod
    def _canonical_text(text: str) -> str:
        return re.sub(r"\s+", "", (text or "").lower())

    @classmethod
    def _content_hash(cls, title: str, content: str) -> str:
        canonical = cls._canonical_text(f"{title or ''}|{content or ''}")
        return hashlib.md5(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _normalize_whitespace(text: str, keep_newline: bool = False) -> str:
        text = (text or "").replace("\r", "\n")
        if keep_newline:
            lines = [_WHITESPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
            lines = [line for line in lines if line]
            return "\n".join(lines)
        return _WHITESPACE_RE.sub(" ", text).strip()

    @staticmethod
    def _parse_iso_datetime(value: str) -> Optional[datetime]:
        if not value:
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
        except Exception:
            try:
                return parsedate_to_datetime(value).astimezone(timezone.utc)
            except Exception:
                return None

    def _normalize_pub_date(self, value: str) -> str:
        dt = self._parse_iso_datetime(value)
        if dt:
            return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _build_title(topic_type: str, text: str) -> str:
        first_line = (text or "").splitlines()[0].strip() if text else ""
        if not first_line:
            return f"知识星球{topic_type or 'topic'}"
        return first_line[:120]

    @staticmethod
    def _topic_create_time(topic: dict) -> str:
        for key in ("create_time", "created_at", "talk_create_time"):
            value = topic.get(key)
            if isinstance(value, str) and value:
                return value
        return ""


def extract_topics(payload: object) -> List[dict]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("topics", "items", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
        resp = payload.get("resp_data")
        if isinstance(resp, dict) and isinstance(resp.get("topics"), list):
            return [x for x in resp["topics"] if isinstance(x, dict)]
    return []


def main():
    parser = argparse.ArgumentParser(description="知识星球导入器（Browser Relay 工作流）")
    parser.add_argument("--group-id", required=True, help="知识星球 group id")
    parser.add_argument("--group-name", default="", help="知识星球 group 名称，可选")
    parser.add_argument("--input", required=True, help="Browser Relay / 浏览器导出的 topics JSON 文件")
    parser.add_argument("--no-skip-existing", action="store_true", help="已存在 msg_id 也强制更新")
    args = parser.parse_args()

    path = Path(args.input)
    if not path.exists():
        raise SystemExit(f"输入文件不存在: {path}")

    payload = json.loads(path.read_text())
    topics = extract_topics(payload)
    if not topics:
        raise SystemExit("输入 JSON 中未找到可导入的 topics 列表")

    importer = ZsxqImporter(group_id=args.group_id, group_name=args.group_name, skip_preprocess=True)
    stats = importer.import_topics(topics, skip_existing=not args.no_skip_existing, group_name=args.group_name)
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
