#!/usr/bin/env python3
"""发现报告（fxbaogao.com）爬虫 — 登录后抓取当日最热门50篇研报正文。

运行：python3 fxbaogao_crawler.py [--limit 30] [--dry-run]
Cron：每日 20:00 由 run_all.sh 调用
浏览器后端：CloakBrowser（`from cloakbrowser import launch_async`），humanize 默认开启。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import random
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import psycopg

WORKSPACE_ROOT = Path(os.environ.get("OPENCLAW_WORKSPACE", "/Users/loyuruan/.hermes/workspace"))
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.framework.models import NewsItem
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_item
from skills.SupremeFormless.data.crawlers.postgres_text import (
    remove_nul_bytes,
    sanitize_postgres_text,
)

_sanitize_postgres_text = sanitize_postgres_text

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("fxbaogao")

CST = timezone(timedelta(hours=8))
CLOAKBROWSER_HUMANIZE = os.environ.get("FXBAOGAO_CLOAKBROWSER_HUMANIZE", "1").strip().lower() not in {"0", "false", "no", "off"}
CONTENT_TEXT_LIMIT = 20000
FETCH_TIMEOUT_MS = int(os.environ.get("FXBAOGAO_FETCH_TIMEOUT_MS", "15000"))
CONTENT_HASH_UNIQUE_MARKER = "uq_news_data_source_content_hash_active"
STORAGE_STATE_PATH = Path(
    os.environ.get(
        "FXBAOGAO_STORAGE_STATE_PATH",
        "/Users/loyuruan/.hermes/state/fxbaogao_storage_state.json",
    )
)
STORAGE_STATE_MAX_AGE_SECONDS = int(os.environ.get("FXBAOGAO_STORAGE_STATE_MAX_AGE_SECONDS", str(7 * 24 * 3600)))

# ── 凭据 ──────────────────────────────────────────────────────────
PHONE = os.environ.get("FXBAOGAO_PHONE", "")
PASSWORD = os.environ.get("FXBAOGAO_PASSWORD", "")


def _require_credentials() -> tuple[str, str]:
    if not PHONE or not PASSWORD:
        raise RuntimeError("FXBAOGAO_PHONE 或 FXBAOGAO_PASSWORD 环境变量未设置")
    return PHONE, PASSWORD


def _build_msg_id(doc_id: int) -> str:
    return f"fxbaogao:{doc_id}"


def _existing_msg_ids(conn, doc_ids: list[int]) -> set[str]:
    """Return existing fxbaogao msg_ids for report docIds before detail fetch."""
    msg_ids = [_build_msg_id(doc_id) for doc_id in doc_ids]
    if not msg_ids:
        return set()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT msg_id FROM news_data WHERE msg_id = ANY(%s)",
            (msg_ids,),
        )
        return {row[0] for row in cur.fetchall()}


def _compute_title_hash(title: str) -> str:
    return hashlib.sha256((title or "").strip().encode("utf-8")).hexdigest()[:32]


def _strip_html(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html or "")
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    return re.sub(r"\s+", " ", text).strip()


def _extract_stock_codes(text: str) -> list[str]:
    codes: set[str] = set()
    for m in re.finditer(r"\b(sh|sz|bj)?(\d{6})\b", text, re.IGNORECASE):
        prefix = m.group(1) or ""
        code = m.group(2)
        if code.isdigit():
            codes.add(f"{prefix.lower()}{code}")
    return list(codes)


_STOCK_NAME_RE = re.compile(
    r"(?:关注|推荐|受益标的|建议关注)[：:]\s*(.+?)(?:。|\n|$)"
)


def _extract_stock_names(text: str) -> list[str]:
    """从研报文本中提取被推荐的股票名称。"""
    names: set[str] = set()
    for m in _STOCK_NAME_RE.finditer(text):
        segment = m.group(1)
        for part in re.split(r"[、，,；;]", segment):
            name = part.strip().rstrip("等")
            if name and len(name) <= 10:
                names.add(name)
    return list(names)[:30]


async def _login(page) -> bool:
    """登录发现报告，返回是否成功。"""
    phone, password = _require_credentials()
    await page.goto("https://www.fxbaogao.com/login", timeout=20000, wait_until="networkidle")
    await page.wait_for_timeout(2000)

    # 点"手机号码登录"切换到手机号登录
    try:
        await page.click('button:has-text("手机号码登录")', timeout=5000)
        await page.wait_for_timeout(1000)
    except Exception:
        # P3: 页面可能已处于手机号登录 tab，选择器不存在属正常
        logger.info("登录页未找到「手机号码登录」按钮，可能已处于正确的登录 tab")

    # 填充表单
    await page.fill("#mobile", phone)
    await page.fill("#password", password)

    # 通过 fetch 登录（设置 cookie 更可靠）
    result = await page.evaluate(
        """
        async ([mobile, password]) => {
            const res = await fetch('/api/user/login', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({mobile, password})
            });
            return {ok: res.ok, status: res.status};
        }
        """,
        [phone, password],
    )
    logger.info("登录 API: %s", result)

    # 跳转到首页验证登录态
    await page.goto("https://www.fxbaogao.com/", timeout=20000, wait_until="networkidle")
    await page.wait_for_timeout(2000)

    cookies = await page.context.cookies()
    logger.info("登录后 cookies: %d 个", len(cookies))
    return True


def _storage_state_is_fresh() -> bool:
    try:
        if not STORAGE_STATE_PATH.exists():
            return False
        age = time.time() - STORAGE_STATE_PATH.stat().st_mtime
        return age <= STORAGE_STATE_MAX_AGE_SECONDS
    except OSError:
        return False


async def _new_context(browser):
    """Create a browser context, reusing Playwright storage state when it is still fresh."""
    kwargs: dict[str, Any] = {"viewport": {"width": 1440, "height": 900}}
    state_loaded = False
    if _storage_state_is_fresh():
        kwargs["storage_state"] = str(STORAGE_STATE_PATH)
        state_loaded = True
        logger.info("复用发现报告登录态: %s", STORAGE_STATE_PATH)
    else:
        logger.info("发现报告登录态不存在或已过期，将执行登录流程: %s", STORAGE_STATE_PATH)
    return await browser.new_context(**kwargs), state_loaded


async def _persist_storage_state(context) -> None:
    try:
        STORAGE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        await context.storage_state(path=str(STORAGE_STATE_PATH))
        try:
            STORAGE_STATE_PATH.chmod(0o600)
        except OSError:
            pass
        logger.info("已保存发现报告登录态: %s", STORAGE_STATE_PATH)
    except Exception as exc:
        logger.warning("保存发现报告登录态失败: %s", exc)


async def _ensure_login_state(page) -> bool:
    """Best-effort login-state check; re-login when restricted page looks logged out."""
    try:
        await page.goto("https://www.fxbaogao.com/", timeout=20000, wait_until="domcontentloaded")
        await page.wait_for_timeout(random.randint(800, 1600))
        user_state = await page.evaluate("() => window.localStorage.getItem('user')")
        if user_state:
            return True
        text = await page.locator("body").inner_text(timeout=5000)
        if any(marker in text for marker in ("登录", "手机号码登录", "密码登录")):
            logger.warning("发现报告登录态疑似过期，尝试重新登录")
            return await _login(page)
        return True
    except Exception as exc:
        logger.warning("登录态检测失败，尝试重新登录: %s", exc)
        try:
            return await _login(page)
        except Exception as login_exc:
            logger.error("重新登录失败: %s", login_exc)
            return False


async def _with_cdp_retry(label: str, func, retries: int = 2):
    """Retry Playwright/CDP operations and give transient disconnects one more chance."""
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return await func()
        except Exception as exc:
            last_exc = exc
            if attempt >= retries:
                break
            delay = min(8.0, 2 ** attempt) + random.uniform(0.2, 1.2)
            logger.warning("%s 失败，%.1fs 后重试 %d/%d: %s", label, delay, attempt + 1, retries, exc)
            await asyncio.sleep(delay)
    raise last_exc or RuntimeError(f"{label} failed")


async def _get_build_id(page) -> str:
    """从首页提取 Next.js buildId。"""
    html = await page.content()
    m = re.search(r'"buildId"\s*:\s*"([^"]+)"', html)
    if m:
        return m.group(1)
    await page.goto("https://www.fxbaogao.com/", timeout=20000, wait_until="networkidle")
    await page.wait_for_timeout(2000)
    html = await page.content()
    m = re.search(r'"buildId"\s*:\s*"([^"]+)"', html)
    if m:
        return m.group(1)
    raise RuntimeError("无法提取 buildId")


async def _fetch_report_list(page, limit: int) -> list[dict[str, Any]]:
    """获取今天最新的 N 篇报告列表。"""
    today_start = int(datetime.now(CST).replace(hour=0, minute=0, second=0).timestamp())

    reports = []
    for page_num in range(1, 6):  # 最多翻5页确保当天有50篇
        items = await asyncio.wait_for(
            page.evaluate(
                """
            async ({pageNum, timeoutMs}) => {
                const controller = new AbortController();
                const timer = setTimeout(() => controller.abort(), timeoutMs);
                try {
                    const res = await fetch(
                        'https://api.fxbaogao.com/mofoun/report/searchReport/searchNoAuth',
                        {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json'},
                            signal: controller.signal,
                            body: JSON.stringify({
                                pageNum, pageSize: 50,
                                orderField: "PUB_TIME", orderType: "DESC",
                                keywords: "", reportTypes: [],
                                industries: [], orgNames: [], nop: -1
                            })
                        }
                    );
                    const data = await res.json();
                    if (data.code !== 0) return [];
                    return data.data.dataList || [];
                } finally {
                    clearTimeout(timer);
                }
            }
        """,
                {"pageNum": page_num, "timeoutMs": FETCH_TIMEOUT_MS},
            ),
            timeout=FETCH_TIMEOUT_MS / 1000 + 5,
        )
        for item in items:
            pub_time = item.get("pubTime", 0)
            if pub_time >= today_start:
                reports.append(item)
                if len(reports) >= limit:
                    return reports
        if len(reports) >= limit:
            break
        if len(items) < 50:  # no more results
            break

    return reports[:limit]


async def _fetch_detail(page, build_id: str, doc_id: int) -> dict[str, Any] | None:
    """获取单篇报告详情（正文 + 摘要）。使用 page.evaluate 避免 goto 中断并发。"""
    url = f"https://www.fxbaogao.com/_next/data/{build_id}/detail/{doc_id}.json"
    try:
        result = await asyncio.wait_for(
            page.evaluate(
                """
            async ({url, timeoutMs}) => {
                const controller = new AbortController();
                const timer = setTimeout(() => controller.abort(), timeoutMs);
                try {
                    const res = await fetch(url, { signal: controller.signal });
                    if (!res.ok) return null;
                    const data = await res.json();
                    const dtl = data?.pageProps?.dtlData;
                    if (!dtl) return null;
                    return {
                        content: (dtl.content || '').trim(),
                        summary_html: (dtl.summaryHtml || '').trim(),
                    };
                } catch(e) {
                    return null;
                } finally {
                    clearTimeout(timer);
                }
            }
        """,
                {"url": url, "timeoutMs": FETCH_TIMEOUT_MS},
            ),
            timeout=FETCH_TIMEOUT_MS / 1000 + 5,
        )
        if result:
            return result
    except Exception as e:
        logger.warning("获取详情失败 docId=%s: %s", doc_id, e)
    return None


def _save_report(conn, report: dict[str, Any], detail: dict[str, Any] | None) -> bool:
    """保存研报到 news_data 表，返回是否成功入库。"""
    title = remove_nul_bytes(report.get("title", ""))
    doc_id = report["docId"]
    msg_id = _build_msg_id(doc_id)

    content_raw = remove_nul_bytes(detail.get("content", "")) if detail else ""
    summary_html = remove_nul_bytes(detail.get("summary_html", "")) if detail else ""
    summary_text = _strip_html(summary_html)

    # 正文优先，否则用摘要
    body_text = content_raw or summary_text
    if not body_text:
        return False

    pub_time = datetime.fromtimestamp(report["pubTime"], CST).strftime("%Y-%m-%d %H:%M:%S")
    title_hash = _compute_title_hash(title)

    stocks = _extract_stock_codes(body_text + " " + title)
    names = _extract_stock_names(body_text)

    content = (content_raw or summary_text)[:CONTENT_TEXT_LIMIT]
    org_name = remove_nul_bytes(report.get("orgName", ""))
    industry = remove_nul_bytes(report.get("industryName", ""))
    source_label = f"发现报告({org_name})"
    article_url = f"https://www.fxbaogao.com/detail/{doc_id}"
    item = NewsItem(
        msg_id=msg_id,
        title=title,
        content=content,
        source=source_label,
        category="发现报告",
        url=article_url,
        stock_codes=stocks,
        title_hash=title_hash,
        extra={"stock_names": names, "org_name": org_name, "industry": industry},
    )
    preprocess_news_item(item, source_name="fxbaogao")
    title = remove_nul_bytes(item.title)
    content = remove_nul_bytes(item.content)
    source_label = remove_nul_bytes(item.source)
    stocks = sanitize_postgres_text(item.stock_codes or stocks)
    item.extra = sanitize_postgres_text(item.extra or {})
    names = sanitize_postgres_text(item.extra.get("stock_names") or names)

    with conn.cursor() as cur:
        content_hash = hashlib.md5(f"{title}|{content}".encode("utf-8")).hexdigest()
        cur.execute("SAVEPOINT fxbaogao_news_insert")
        try:
            cur.execute(
                """
                INSERT INTO news_data (
                    msg_id, source, title, content, pub_date, url, title_hash,
                    content_hash, stock_codes, stock_names, created_at, extended_fields
                )
                VALUES (%s, %s, %s::text, %s::text, %s, %s, %s, %s, %s::text[], %s::text[], %s, %s)
                ON CONFLICT (msg_id) DO NOTHING
                RETURNING msg_id
                """,
                (
                    msg_id, source_label, title, content,
                    pub_time, article_url, title_hash, content_hash,
                    stocks, names, datetime.now(CST), psycopg.types.json.Jsonb(item.extra),
                ),
            )
        except Exception as exc:
            cur.execute("ROLLBACK TO SAVEPOINT fxbaogao_news_insert")
            cur.execute("RELEASE SAVEPOINT fxbaogao_news_insert")
            if CONTENT_HASH_UNIQUE_MARKER in str(exc):
                logger.info("跳过重复发现报告 content_hash doc_id=%s", doc_id)
                return False
            raise
        else:
            inserted = cur.fetchone() is not None
            cur.execute("RELEASE SAVEPOINT fxbaogao_news_insert")
            return inserted


async def run(limit: int = 30, dry_run: bool = False) -> dict[str, Any]:
    """主入口。"""
    logger.info("发现报告爬虫启动 limit=%s dry_run=%s", limit, dry_run)

    from cloakbrowser import launch_async

    browser = await launch_async(headless=True, humanize=CLOAKBROWSER_HUMANIZE)
    context, state_loaded = await _new_context(browser)
    page = await context.new_page()

    try:
        # 1. 登录
        if state_loaded:
            logger.info("使用未过期发现报告 storage state，跳过登录流程")
            login_ok = True
        else:
            await _with_cdp_retry("fxbaogao login", lambda: _login(page))
            login_ok = await _ensure_login_state(page)
        if not login_ok:
            return {"status": "error", "error": "fxbaogao login failed", "total": 0, "saved": 0}
        await _persist_storage_state(context)

        # 2. 获取 buildId
        build_id = await _with_cdp_retry("fxbaogao buildId", lambda: _get_build_id(page))
        logger.info("buildId: %s", build_id)

        # 3. 获取今天最新的 N 篇
        reports = await _with_cdp_retry("fxbaogao report list", lambda: _fetch_report_list(page, limit))
        logger.info("获取到 %d 篇今日报告", len(reports))
        if not reports:
            return {"status": "empty", "total": 0, "saved": 0}
        total_reports = len(reports)

        existing_msg_ids: set[str] = set()
        if not dry_run:
            with psycopg.connect(get_db_url()) as conn:
                existing_msg_ids = _existing_msg_ids(conn, [int(r["docId"]) for r in reports if r.get("docId")])
            if existing_msg_ids:
                reports = [r for r in reports if _build_msg_id(int(r["docId"])) not in existing_msg_ids]
                logger.info("跳过已存在发现报告 %d 篇，待抓详情 %d 篇", len(existing_msg_ids), len(reports))
                if not reports:
                    return {
                        "status": "success",
                        "total": total_reports,
                        "saved": 0,
                        "skipped_existing": len(existing_msg_ids),
                        "date": datetime.now(CST).strftime("%Y-%m-%d"),
                    }

        # 4. 并发抓取详情（每次5个并发）
        sem = asyncio.Semaphore(5)
        details: dict[int, dict[str, Any] | None] = {}

        async def _fetch_one(doc_id: int, idx: int):
            async with sem:
                if idx % 10 == 0:
                    logger.info("进度: %d/%d", idx + 1, len(reports))
                return doc_id, await _with_cdp_retry(
                    f"fxbaogao detail docId={doc_id}",
                    lambda: _fetch_detail(page, build_id, doc_id),
                )

        tasks = [_fetch_one(r["docId"], i) for i, r in enumerate(reports)]
        results = await asyncio.gather(*tasks)
        details = dict(results)

        # 5. 写入数据库
        saved = 0
        if not dry_run:
            with psycopg.connect(get_db_url()) as conn:
                for report in reports:
                    doc_id = report["docId"]
                    detail = details.get(doc_id)
                    try:
                        if _save_report(conn, report, detail):
                            saved += 1
                    except Exception as exc:
                        logger.warning("单篇报告保存失败（跳过）: %s", exc)
                        continue
        else:
            for report in reports:
                detail = details.get(report["docId"])
                content_len = len(detail.get("content", "")) if detail else 0
                has_summary = bool(detail and detail.get("summary_html"))
                status = "正文" if content_len > 200 else ("摘要" if has_summary else "跳过")
                logger.info(
                    "  [%s] %s | %s | %s字",
                    status,
                    report["orgName"][:15],
                    report["title"][:50],
                    content_len if content_len > 200 else (len(detail.get("summary_html", "")) if detail else 0),
                )
            saved = sum(
                1
                for r in reports
                if (d := details.get(r["docId"]))
                and (d.get("content") or d.get("summary_html"))
            )

        result = {
            "status": "success",
            "total": total_reports,
            "saved": saved,
            "skipped_existing": len(existing_msg_ids),
            "date": datetime.now(CST).strftime("%Y-%m-%d"),
        }
        logger.info("完成: %s", result)
        return result

    except Exception as e:
        logger.exception("爬虫异常: %s", e)
        # P1: 异常时截取页面截图到日志目录，便于远程排查
        screenshot_path = ""
        try:
            screenshot_dir = Path("/Users/loyuruan/.hermes/workspace/reports/agent_artifacts/fxbaogao_errors")
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(CST).strftime("%Y%m%d_%H%M%S")
            screenshot_path = str(screenshot_dir / f"error_{ts}.png")
            await page.screenshot(path=screenshot_path, full_page=False)
            logger.error("异常截图已保存: %s", screenshot_path)
        except Exception as ss_exc:
            logger.warning("无法保存异常截图: %s", ss_exc)
        return {"status": "error", "error": str(e), "total": 0, "saved": 0, "screenshot": screenshot_path}
    finally:
        await context.close()
        await browser.close()


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="发现报告爬虫")
    parser.add_argument("--limit", type=int, default=30, help="最大篇数")
    parser.add_argument("--dry-run", action="store_true", help="预览不写库")
    parser.add_argument("--date", help="指定日期 YYYY-MM-DD（默认今天）")
    args = parser.parse_args()

    result = asyncio.run(run(limit=args.limit, dry_run=args.dry_run))
    print(json.dumps(result, ensure_ascii=False))
    if result.get("status") == "error":
        sys.exit(1)


if __name__ == "__main__":
    main()
