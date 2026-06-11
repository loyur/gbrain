#!/usr/bin/env python3
"""Extract image URLs from a Youdao share note page using Playwright."""

import argparse
import asyncio
import json
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Extract and download images from a Youdao share note page")
    parser.add_argument("--url", required=True, help="Youdao share note URL")
    parser.add_argument("--output-dir", default=str(WORKSPACE_ROOT / "tmp/youdao_images"))
    return parser


async def main(argv: list[str] | None = None):
    from playwright.async_api import async_playwright

    args = _build_parser().parse_args(argv)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        print(f"Opening {args.url}...")
        await page.goto(args.url, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(8)  # Wait for dynamic content to load

        # Get the current URL after redirect
        print(f"Current URL: {page.url}")

        # Extract all image sources from the note content, including iframes
        images = await page.evaluate("""
            () => {
                const results = [];

                // Function to extract images from a document
                function extractImages(doc, context) {
                    const imgs = doc.querySelectorAll('img');
                    for (const img of imgs) {
                        const src = img.src || img.getAttribute('data-src') || '';
                        if (src && !src.includes('icon') && !src.includes('logo') && !src.includes('avatar') && !src.includes('emoji') && !src.includes('app-icon')) {
                            const rect = img.getBoundingClientRect();
                            results.push({
                                src: src,
                                alt: img.alt || '',
                                width: rect.width,
                                height: rect.height,
                                naturalWidth: img.naturalWidth,
                                naturalHeight: img.naturalHeight,
                                context: context,
                                parentText: img.parentElement ? img.parentElement.textContent.substring(0, 200) : ''
                            });
                        }
                    }
                }

                // Extract from main document
                extractImages(document, 'main');

                // Extract from all iframes
                const iframes = document.querySelectorAll('iframe');
                for (const iframe of iframes) {
                    try {
                        const iframeDoc = iframe.contentDocument || iframe.contentWindow.document;
                        if (iframeDoc) {
                            extractImages(iframeDoc, 'iframe:' + (iframe.src || 'unknown'));
                        }
                    } catch(e) {
                        // Cross-origin iframe, skip
                    }
                }

                return results;
            }
        """)

        print(f"\nFound {len(images)} images:")
        for i, img in enumerate(images):
            print(f"\n--- Image {i} ---")
            print(f"  src: {img['src'][:200]}")
            print(f"  size: {img['width']}x{img['height']} (natural: {img['naturalWidth']}x{img['naturalHeight']})")
            print(f"  parentText: {img['parentText'][:100]}")

        # Save the image info
        with open(output_dir / "image_info.json", "w") as f:
            json.dump(images, f, ensure_ascii=False, indent=2)

        # Download each image
        for i, img in enumerate(images):
            src = img['src']
            if not src or src.startswith('data:'):
                continue
            try:
                # Make URL absolute if needed
                if src.startswith('//'):
                    src = 'https:' + src
                elif src.startswith('/'):
                    src = 'https://share.note.youdao.com' + src

                ext = '.jpg'
                if '.png' in src.lower():
                    ext = '.png'
                elif '.webp' in src.lower():
                    ext = '.webp'
                elif '.gif' in src.lower():
                    ext = '.gif'

                filename = output_dir / f"img_{i:02d}{ext}"
                print(f"\nDownloading image {i}: {src[:100]}...")

                # Use page to download (to preserve cookies/session)
                response = await page.request.get(src)
                body = await response.body()
                with open(filename, 'wb') as f:
                    f.write(body)
                print(f"  Saved to {filename} ({len(body)} bytes)")

            except Exception as e:
                print(f"  Error downloading: {e}")

        await browser.close()

    print(f"\nDone. Images saved to {output_dir}")

if __name__ == "__main__":
    asyncio.run(main())
