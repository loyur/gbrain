from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .renderer import dump_markdown, load_markdown


CANONICAL_STOCK_KIND = "canonical_stock"
STOCK_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"(?P<a_code>\d{4,6})\.(?P<a_exchange>SZ|SH|BJ|HK|TW)|"
    r"(?P<us_code>[A-Z]{1,6})\.(?P<us_exchange>US)|"
    r"(?P<prefix>sz|sh|bj|hk|tw)(?P<prefix_code>\d{4,6})"
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)
STOCK_FILENAME_RE = re.compile(
    r"^(?:(?P<code>\d{4,6})\.(?P<exchange>SZ|SH|BJ|HK|TW)|"
    r"(?P<us_code>[A-Z]{1,6})\.(?P<us_exchange>US)|"
    r"(?P<prefix>sz|sh|bj|hk|tw)(?P<code2>\d{4,6}))-(?P<name>.+?)(?:\.from_sources)?$",
    re.IGNORECASE,
)
BULLET_RE = re.compile(r"^(?P<indent>\s*)(?:[-*+]|\d+[.)])\s+")
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+")
AMBIGUOUS_STOCK_NAMES = frozenset({"机器人", "中国卫星", "卫星", "软件", "科技", "电子", "信息", "能源"})
SUBJECT_PREFIX_RE = re.compile(
    r"^[\s\d一二三四五六七八九十①②③④⑤⑥⑦⑧⑨⑩().（）:：、.\-—👉✅⭐️🔥📌🎯]*"
    r"(?:(?:确定性|弹性)?标的|重点关注|关注|名称|股票名称)?"
    r"[\s:：、.\-—👉✅⭐️🔥📌🎯]*"
)


@dataclass(frozen=True)
class StockIdentity:
    code: str
    name: str


@dataclass(frozen=True)
class CleanResult:
    text: str
    removed_bullets: int
    removed_markers: tuple[str, ...]
    removed_paragraphs: int = 0

    @property
    def changed(self) -> bool:
        return self.removed_bullets > 0 or self.removed_paragraphs > 0


def normalize_stock_code(value: object) -> str | None:
    match = STOCK_CODE_RE.search(str(value or ""))
    if not match:
        return None
    code = match.group("a_code") or match.group("us_code") or match.group("prefix_code")
    exchange = match.group("a_exchange") or match.group("us_exchange") or match.group("prefix")
    if not code or not exchange:
        return None
    if exchange.upper() == "US":
        return f"{code.upper()}.US"
    return f"{code}.{exchange.upper()}"


def _stock_identity_from_filename(path: Path) -> StockIdentity | None:
    match = STOCK_FILENAME_RE.match(path.stem)
    if not match:
        return None
    if match.group("code") and match.group("exchange"):
        code = f"{match.group('code')}.{match.group('exchange').upper()}"
    elif match.group("us_code") and match.group("us_exchange"):
        code = f"{match.group('us_code').upper()}.{match.group('us_exchange').upper()}"
    else:
        code = f"{match.group('code2')}.{match.group('prefix').upper()}"
    name = match.group("name").strip().strip(".-_")
    return StockIdentity(code=code, name=name) if name else None


def _frontmatter_is_canonical_stock(frontmatter: dict) -> bool:
    if str(frontmatter.get("page_kind") or "").strip() == CANONICAL_STOCK_KIND:
        return True
    provenance = frontmatter.get("provenance")
    if not isinstance(provenance, dict):
        return False
    return str(provenance.get("workflow") or "").strip() == "wiki_manager.compile_stock_merge"


def load_canonical_stock_registry(compiled_root: Path) -> tuple[StockIdentity, ...]:
    """Build a stock identity registry from existing finance compiled pages."""
    if not compiled_root.exists():
        return ()
    identities: dict[str, StockIdentity] = {}
    for path in sorted(compiled_root.rglob("*.md")):
        if not path.is_file() or path.name == "index.md":
            continue
        try:
            frontmatter, _body = load_markdown(path)
        except Exception:
            continue
        if not _frontmatter_is_canonical_stock(frontmatter):
            continue
        code = normalize_stock_code(frontmatter.get("stock_code"))
        name = str(frontmatter.get("stock_name") or "").strip()
        from_filename = _stock_identity_from_filename(path)
        if code is None and from_filename is not None:
            code = from_filename.code
        if from_filename is not None and (not name or from_filename.name.startswith(name) or name not in from_filename.name):
            name = from_filename.name
        if code and name:
            identities[code] = StockIdentity(code=code, name=name)
    return tuple(identities.values())


def _stock_name_markers(name: str) -> tuple[str, ...]:
    name = name.strip()
    if len(name) < 2 or name in AMBIGUOUS_STOCK_NAMES:
        return ()
    return (name,)


def _identity_markers(identity: StockIdentity) -> tuple[str, ...]:
    markers = [identity.code]
    markers.extend(_stock_name_markers(identity.name))
    return tuple(markers)


def _contains_marker(text: str, marker: str) -> bool:
    if not marker:
        return False
    normalized = normalize_stock_code(marker)
    if normalized:
        return normalize_stock_code(text) == normalized or normalized in {
            normalize_stock_code(match.group(0))
            for match in STOCK_CODE_RE.finditer(text)
        }
    return marker in text


def _bullet_subject(block_text: str) -> str:
    first_line = block_text.splitlines()[0] if block_text.splitlines() else block_text
    bullet = BULLET_RE.match(first_line)
    if bullet:
        first_line = first_line[bullet.end():]
    first_line = first_line.replace("**", "").replace("__", "").strip()
    subject = SUBJECT_PREFIX_RE.sub("", first_line).strip()
    return re.sub(r"^[^\w\u4e00-\u9fff]+", "", subject).strip()


def _subject_starts_with_marker(subject: str, marker: str) -> bool:
    if not _contains_marker(subject, marker):
        return False
    normalized = normalize_stock_code(marker)
    if normalized:
        subject_code = normalize_stock_code(subject)
        return subject_code == normalized
    if not subject.startswith(marker):
        return False
    rest = subject[len(marker): len(marker) + 1]
    return rest in {"", " ", "\t", "：", ":", "，", ",", "、", "-", "—", "）", ")"}


def _offending_markers(
    block_text: str,
    *,
    target: StockIdentity,
    registry: Iterable[StockIdentity],
) -> tuple[str, ...]:
    subject = _bullet_subject(block_text)
    allowed = set(_identity_markers(target))
    offenders: list[str] = []
    target_suffix = target.code.rsplit(".", 1)[-1].upper() if "." in target.code else ""
    for identity in registry:
        if identity.code == target.code:
            continue
        identity_suffix = identity.code.rsplit(".", 1)[-1].upper() if "." in identity.code else ""
        if target_suffix != "US" and identity_suffix == "US":
            continue
        for marker in _identity_markers(identity):
            if marker in allowed:
                continue
            if _subject_starts_with_marker(subject, marker) and marker not in offenders:
                offenders.append(marker)
    return tuple(offenders)


def _clean_foreign_paragraphs(text: str, *, target_code: str) -> tuple[str, int]:
    """Remove paragraphs containing foreign stock codes but not the target."""
    target_normalized = normalize_stock_code(target_code)
    if not target_normalized:
        return text, 0
    target_upper = target_normalized.upper()

    paragraphs = re.split(r"\n\s*\n", text)
    kept: list[str] = []
    removed = 0

    for para in paragraphs:
        if not para.strip():
            kept.append(para)
            continue
        codes = {m.group(0).upper(): m.group(0) for m in STOCK_CODE_RE.finditer(para)}
        if not codes:
            kept.append(para)
            continue
        if target_upper in codes:
            kept.append(para)
            continue
        removed += 1

    return "\n\n".join(kept), removed


def clean_stock_markdown(
    text: str,
    *,
    stock_code: str,
    stock_name: str,
    registry: Iterable[StockIdentity],
) -> CleanResult:
    """Remove bullet blocks that mention another canonical stock identity."""
    target_code = normalize_stock_code(stock_code) or str(stock_code or "").strip()
    target = StockIdentity(code=target_code, name=str(stock_name or "").strip())
    lines = text.splitlines(keepends=True)
    cleaned: list[str] = []
    removed_bullets = 0
    removed_markers: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        bullet_match = BULLET_RE.match(line)
        if not bullet_match:
            cleaned.append(line)
            index += 1
            continue

        base_indent = len(bullet_match.group("indent").replace("\t", "    "))
        block = [line]
        index += 1
        while index < len(lines):
            next_line = lines[index]
            next_bullet = BULLET_RE.match(next_line)
            if HEADING_RE.match(next_line):
                break
            if next_bullet:
                next_indent = len(next_bullet.group("indent").replace("\t", "    "))
                if next_indent <= base_indent:
                    break
            block.append(next_line)
            index += 1

        block_text = "".join(block)
        offenders = _offending_markers(block_text, target=target, registry=registry)
        if offenders:
            removed_bullets += 1
            for marker in offenders:
                if marker not in removed_markers:
                    removed_markers.append(marker)
            continue
        cleaned.extend(block)

    bullet_cleaned = "".join(cleaned)
    final_text, removed_paragraphs = _clean_foreign_paragraphs(
        bullet_cleaned, target_code=target_code,
    )

    return CleanResult(
        text=final_text,
        removed_bullets=removed_bullets,
        removed_markers=tuple(removed_markers),
        removed_paragraphs=removed_paragraphs,
    )


def clean_stock_compiled_body(
    body: str,
    *,
    frontmatter: dict,
    compiled_root: Path,
    registry: Iterable[StockIdentity] | None = None,
) -> CleanResult:
    stock_code = normalize_stock_code(frontmatter.get("stock_code"))
    stock_name = str(frontmatter.get("stock_name") or "").strip()
    if not stock_code or not stock_name:
        return CleanResult(text=body, removed_bullets=0, removed_markers=())
    identities = tuple(registry) if registry is not None else load_canonical_stock_registry(compiled_root)
    if not identities:
        return CleanResult(text=body, removed_bullets=0, removed_markers=())
    return clean_stock_markdown(
        body,
        stock_code=stock_code,
        stock_name=stock_name,
        registry=identities,
    )


def clean_stock_compiled_file(
    path: Path,
    *,
    stock_code: str | None = None,
    stock_name: str | None = None,
    compiled_root: Path | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    frontmatter, body = load_markdown(path)
    if stock_code:
        frontmatter["stock_code"] = stock_code
    if stock_name:
        frontmatter["stock_name"] = stock_name
    root = compiled_root or _infer_compiled_root(path)
    result = clean_stock_compiled_body(body, frontmatter=frontmatter, compiled_root=root)
    if result.changed and not dry_run:
        path.write_text(dump_markdown(frontmatter, result.text), encoding="utf-8")
    return {
        "path": str(path),
        "changed": result.changed,
        "removed_bullets": result.removed_bullets,
        "removed_markers": list(result.removed_markers),
        "removed_paragraphs": result.removed_paragraphs,
        "dry_run": dry_run,
    }


def _infer_compiled_root(path: Path) -> Path:
    for ancestor in (path.parent, *path.parents):
        if (ancestor / "个股分析").exists():
            return ancestor
    return path.parent.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Clean cross-stock bullets from a compiled stock wiki page.")
    parser.add_argument("path", type=Path)
    parser.add_argument("--stock-code")
    parser.add_argument("--stock-name")
    parser.add_argument("--compiled-root", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    result = clean_stock_compiled_file(
        args.path,
        stock_code=args.stock_code,
        stock_name=args.stock_name,
        compiled_root=args.compiled_root,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
