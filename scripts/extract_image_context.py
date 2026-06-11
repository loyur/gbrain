#!/usr/bin/env python3
"""Extract ordered text/image context from a Youdao share note page."""

import argparse
import asyncio
import json
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Extract ordered context from a Youdao share note page")
    parser.add_argument("--url", required=True, help="Youdao share note URL")
    parser.add_argument("--output", default=str(WORKSPACE_ROOT / "tmp/youdao_images/content_order.json"))
    return parser


async def main(argv: list[str] | None = None):
    from playwright.async_api import async_playwright

    args = _build_parser().parse_args(argv)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        await page.goto(args.url, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(8)

        # Get the full note content with image positions
        content = await page.evaluate("""
            () => {
                // Find the note content area (inside iframe)
                const iframes = document.querySelectorAll('iframe');
                let noteDoc = document;
                for (const iframe of iframes) {
                    try {
                        const iframeDoc = iframe.contentDocument || iframe.contentWindow.document;
                        if (iframeDoc && iframeDoc.querySelector('img')) {
                            noteDoc = iframeDoc;
                            break;
                        }
                    } catch(e) {}
                }

                // Get all content nodes in order
                const container = noteDoc.querySelector('[class*="content"], [class*="note"], [id*="content"], [id*="note"]') || noteDoc.body;
                const nodes = container.querySelectorAll('div, p, img, h1, h2, h3, h4, h5, h6, li, table, tr, td, th, pre, blockquote, span');

                const result = [];
                for (const node of nodes) {
                    if (node.tagName === 'IMG') {
                        const src = node.src || node.getAttribute('data-src') || '';
                        if (src && !src.includes('icon') && !src.includes('logo') && !src.includes('app-icon')) {
                            result.push({
                                type: 'image',
                                src: src,
                                alt: node.alt || '',
                                naturalWidth: node.naturalWidth,
                                naturalHeight: node.naturalHeight,
                                className: node.className
                            });
                        }
                    } else if (node.textContent.trim() && node.children.length === 0) {
                        const text = node.textContent.trim();
                        if (text.length > 0 && text !== '---' && !text.includes('脑图') && !text.includes('流程图') && !text.includes('白板')) {
                            result.push({
                                type: 'text',
                                text: text.substring(0, 500),
                                tag: node.tagName
                            });
                        }
                    }
                }
                return result;
            }
        """)

        # Print the ordered content
        print("=== NOTE CONTENT ORDER ===\n")
        for i, item in enumerate(content):
            if item['type'] == 'image':
                print(f"\n[IMG {i}] src={item['src'][-60:]}")
                print(f"        size={item['naturalWidth']}x{item['naturalHeight']}")
            else:
                print(f"[TXT {i}] [{item['tag']}] {item['text'][:200]}")

        output.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nSaved ordered context to {output}")

        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
