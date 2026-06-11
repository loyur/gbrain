#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any


WORKSPACE = Path(__file__).resolve().parents[1]
WIKI_ROOT = WORKSPACE / "skills" / "rainevo" / "memory" / "MacClaw"
REVIEW_DIRS = {
    "ai": WIKI_ROOT / "ai" / "review",
    "finance": WIKI_ROOT / "finance" / "review",
}
STATUS_FILTER_MAP = {
    "pending": {"review"},
    "approved": {"approved"},
    "rejected": {"rejected"},
    "all": None,
}
REVIEW_STATUS = "review"
DISPLAY_MAX_WIDTHS = {
    "ID": 36,
    "Title": 40,
    "Confidence": 10,
    "Status": 10,
    "Created": 10,
    "CreatedBy": 24,
}


@dataclass
class ReviewCandidate:
    domain: str
    path: Path
    candidate_id: str
    title: str
    query: str
    confidence: str
    created_by: str
    created: str
    status: str
    body: str
    frontmatter: dict[str, Any]


class QueryWriteBackError(RuntimeError):
    pass


def simple_yaml_load(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - ") and current_list_key:
            result.setdefault(current_list_key, [])
            result[current_list_key].append(line[4:].strip().strip("\"'"))
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not value:
            current_list_key = key
            result[key] = []
            continue
        current_list_key = None
        normalized = value.strip("\"'")
        if normalized.lower() in {"true", "false"}:
            result[key] = normalized.lower() == "true"
        elif normalized == "[]":
            result[key] = []
        else:
            result[key] = normalized
    return result


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str, bool]:
    if not text.startswith("---\n"):
        return {}, text, False
    match = re.match(r"^---\n(.*?)\n---\n?", text, re.DOTALL)
    if not match:
        return {}, text, False
    raw_frontmatter = match.group(1)
    body = text[match.end():]
    return simple_yaml_load(raw_frontmatter), body, True


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Manage the query write-back review queue.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="List review queue items.")
    list_parser.add_argument("--domain", choices=["ai", "finance", "all"], required=True)
    list_parser.add_argument(
        "--status",
        choices=["pending", "approved", "rejected", "all"],
        default="all",
    )

    submit_parser = subparsers.add_parser("submit", help="Submit a new review item.")
    submit_parser.add_argument("--domain", choices=["ai", "finance"], required=True)
    submit_parser.add_argument("--title", required=True)
    submit_parser.add_argument("--query", required=True)
    submit_parser.add_argument("--answer", required=True)
    submit_parser.add_argument("--source")
    submit_parser.add_argument(
        "--confidence",
        choices=["high", "medium", "low"],
        default="medium",
    )
    submit_parser.add_argument("--created_by", default="manual")

    approve_parser = subparsers.add_parser("approve", help="Approve a review item.")
    approve_parser.add_argument("candidate_id")
    approve_parser.add_argument("--domain", choices=["ai", "finance"], required=True)

    reject_parser = subparsers.add_parser("reject", help="Reject a review item.")
    reject_parser.add_argument("candidate_id")
    reject_parser.add_argument("--domain", choices=["ai", "finance"], required=True)

    promote_parser = subparsers.add_parser("promote", help="Promote a review item to raw.")
    promote_parser.add_argument("candidate_id")
    promote_parser.add_argument("--domain", choices=["ai", "finance"], required=True)
    promote_parser.add_argument("--page", required=True)

    stats_parser = subparsers.add_parser("stats", help="Show review queue statistics.")
    stats_parser.add_argument("--domain", choices=["ai", "finance", "all"], required=True)

    return parser.parse_args()


def now_local() -> datetime:
    return datetime.now().astimezone()


def iso_date(value: datetime) -> str:
    return value.date().isoformat()


def iso_timestamp(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def yaml_quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def slugify_title(title: str) -> str:
    slug = re.sub(r"[^\w\u4e00-\u9fff]+", "_", title.strip().lower(), flags=re.UNICODE)
    slug = slug.strip("_")
    return slug or "query"


def review_files(review_dir: Path) -> list[Path]:
    if not review_dir.exists():
        return []
    return sorted(
        path
        for path in review_dir.rglob("*.md")
        if path.is_file() and path.name.lower() != "readme.md"
    )


def archive_files(archive_dir: Path) -> list[Path]:
    if not archive_dir.exists():
        return []
    return sorted(
        path
        for path in archive_dir.rglob("*.md")
        if path.is_file() and path.name.lower() != "readme.md"
    )


def extract_query(body: str) -> str:
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            return line[3:].strip()
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if line:
            return re.sub(r"^#+\s*", "", line).strip()
    return ""


def load_candidate(path: Path, domain: str) -> ReviewCandidate:
    text = path.read_text(encoding="utf-8")
    frontmatter, body, has_frontmatter = parse_frontmatter(text)
    if not has_frontmatter:
        raise QueryWriteBackError(f"missing frontmatter: {path}")
    return ReviewCandidate(
        domain=domain,
        path=path,
        candidate_id=path.stem,
        title=str(frontmatter.get("title", path.stem)),
        query=extract_query(body),
        confidence=str(frontmatter.get("confidence", "")),
        created_by=str(frontmatter.get("generated_by", "")),
        created=str(frontmatter.get("created", "")),
        status=str(frontmatter.get("status", "")),
        body=body,
        frontmatter=frontmatter,
    )


def scan_candidates(domain: str) -> list[ReviewCandidate]:
    domains = REVIEW_DIRS.keys() if domain == "all" else [domain]
    candidates: list[ReviewCandidate] = []
    for current_domain in domains:
        for path in review_files(REVIEW_DIRS[current_domain]):
            candidates.append(load_candidate(path, current_domain))
    return candidates


def shorten(value: str, width: int) -> str:
    if len(value) <= width:
        return value
    if width <= 3:
        return value[:width]
    return value[: width - 3] + "..."


def format_table(rows: list[dict[str, str]]) -> str:
    headers = ["ID", "Title", "Confidence", "Status", "Created", "CreatedBy"]
    widths: dict[str, int] = {}
    for header in headers:
        display_values = [shorten(row.get(header, ""), DISPLAY_MAX_WIDTHS[header]) for row in rows]
        widths[header] = max([len(header), *[len(value) for value in display_values]])

    lines = [
        " | ".join(header.ljust(widths[header]) for header in headers),
        "-+-".join("-" * widths[header] for header in headers),
    ]
    for row in rows:
        rendered = [shorten(row.get(header, ""), DISPLAY_MAX_WIDTHS[header]) for header in headers]
        lines.append(" | ".join(rendered[idx].ljust(widths[header]) for idx, header in enumerate(headers)))
    return "\n".join(lines)


def list_command(domain: str, status_filter: str) -> int:
    domains = list(REVIEW_DIRS.keys()) if domain == "all" else [domain]
    allowed_statuses = STATUS_FILTER_MAP[status_filter]

    for index, current_domain in enumerate(domains):
        if len(domains) > 1:
            if index:
                print()
            print(f"[{current_domain}]")
        candidates = [
            candidate
            for candidate in scan_candidates(current_domain)
            if allowed_statuses is None or candidate.status in allowed_statuses
        ]
        if not candidates:
            print("No review items found.")
            continue
        rows = [
            {
                "ID": candidate.candidate_id,
                "Title": candidate.title,
                "Confidence": candidate.confidence,
                "Status": candidate.status,
                "Created": candidate.created,
                "CreatedBy": candidate.created_by,
            }
            for candidate in candidates
        ]
        print(format_table(rows))
    return 0


def render_list_field(key: str, values: list[str]) -> list[str]:
    if not values:
        return [f"{key}: []"]
    lines = [f"{key}:"]
    lines.extend(f"  - {yaml_quote(value)}" for value in values)
    return lines


def render_review_document(
    *,
    title: str,
    domain: str,
    query: str,
    answer: str,
    confidence: str,
    generated_by: str,
    source: str | None,
    created_at: datetime,
) -> str:
    sources = [source] if source else []
    lines = [
        "---",
        f"title: {yaml_quote(title)}",
        "type: review",
        f"domain: {domain}",
        *render_list_field("sources", sources),
        *render_list_field("source_memory_ids", []),
        "provenance:",
        "  source_type: manual",
        f"  collected_at: {yaml_quote(iso_timestamp(created_at))}",
        f"created: {iso_date(created_at)}",
        f"updated: {iso_date(created_at)}",
        f"status: {REVIEW_STATUS}",
        f"confidence: {confidence}",
        f"generated_by: {yaml_quote(generated_by)}",
        "---",
        "",
        f"## {query.strip()}",
        "",
        answer.rstrip(),
        "",
    ]
    return "\n".join(lines)


def ensure_unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    counter = 1
    while True:
        candidate = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def submit_command(args: argparse.Namespace) -> int:
    created_at = now_local()
    review_dir = REVIEW_DIRS[args.domain]
    review_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{slugify_title(args.title)}_{created_at.strftime('%Y%m%d_%H%M%S')}.md"
    path = ensure_unique_path(review_dir / filename)
    path.write_text(
        render_review_document(
            title=args.title,
            domain=args.domain,
            query=args.query,
            answer=args.answer,
            confidence=args.confidence,
            generated_by=args.created_by,
            source=args.source,
            created_at=created_at,
        ),
        encoding="utf-8",
    )
    print(f"[OK] created review item: {path.relative_to(WORKSPACE)}")
    return 0


def find_review_path(domain: str, candidate_id: str) -> Path:
    review_dir = REVIEW_DIRS[domain]
    exact = [path for path in review_files(review_dir) if path.stem == candidate_id]
    if len(exact) == 1:
        return exact[0]
    matches = [path for path in review_files(review_dir) if candidate_id in path.stem]
    if exact:
        matches = exact
    if not matches:
        raise QueryWriteBackError(f"review item not found for id={candidate_id!r} in domain={domain}")
    if len(matches) > 1:
        refs = ", ".join(path.stem for path in matches)
        raise QueryWriteBackError(f"multiple review items matched id={candidate_id!r}: {refs}")
    return matches[0]


def update_frontmatter_fields(text: str, updates: dict[str, str]) -> str:
    match = re.match(r"^(---\n)(.*?)(\n---\n?)(.*)$", text, re.DOTALL)
    if not match:
        raise QueryWriteBackError("file is missing valid frontmatter")
    frontmatter_lines = match.group(2).splitlines()
    for key, value in updates.items():
        rendered = f"{key}: {value}"
        replaced = False
        for index, raw_line in enumerate(frontmatter_lines):
            if re.match(rf"^{re.escape(key)}\s*:", raw_line):
                frontmatter_lines[index] = rendered
                replaced = True
                break
        if not replaced:
            frontmatter_lines.append(rendered)
    frontmatter_text = "\n".join(frontmatter_lines)
    return f"{match.group(1)}{frontmatter_text}{match.group(3)}{match.group(4)}"


def domain_log_path(domain: str) -> Path:
    return WIKI_ROOT / domain / "log.md"


def update_log_frontmatter(log_path: Path, updated_value: str) -> None:
    original = log_path.read_text(encoding="utf-8")
    updated = update_frontmatter_fields(original, {"updated": updated_value})
    log_path.write_text(updated, encoding="utf-8")


def append_log_entry(
    *,
    domain: str,
    action: str,
    candidate_id: str,
    title: str,
    details: list[str],
) -> None:
    log_path = domain_log_path(domain)
    if not log_path.exists():
        raise QueryWriteBackError(f"domain log missing: {log_path}")

    timestamp = now_local()
    update_log_frontmatter(log_path, iso_date(timestamp))
    lines = [
        "",
        f"## {timestamp.strftime('%Y-%m-%d %H:%M')} - Query Write-Back {action}",
        "",
        f"- 条目：`{candidate_id}`",
        f"- 标题：{title}",
        *[f"- {detail}" for detail in details],
    ]
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def load_raw_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_markdown(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def approve_command(args: argparse.Namespace) -> int:
    path = find_review_path(args.domain, args.candidate_id)
    candidate = load_candidate(path, args.domain)
    if candidate.status == "approved":
        raise QueryWriteBackError(f"item already approved: {candidate.candidate_id}")
    if candidate.status != REVIEW_STATUS:
        raise QueryWriteBackError(
            f"item must be in review status before approve, got {candidate.status!r}"
        )

    updated = update_frontmatter_fields(
        load_raw_text(path),
        {
            "status": "approved",
            "updated": iso_date(now_local()),
        },
    )
    write_markdown(path, updated)
    append_log_entry(
        domain=args.domain,
        action="approve",
        candidate_id=candidate.candidate_id,
        title=candidate.title,
        details=[
            "动作：审核通过，保留在 `review/` 等待 promote",
            f"路径：`{path.relative_to(WORKSPACE)}`",
        ],
    )
    print(f"[OK] approved review item: {path.relative_to(WORKSPACE)}")
    return 0


def archive_path_for(path: Path) -> Path:
    return path.parent.parent / "archive" / path.name


def reject_command(args: argparse.Namespace) -> int:
    path = find_review_path(args.domain, args.candidate_id)
    candidate = load_candidate(path, args.domain)
    archive_path = archive_path_for(path)
    archive_path.parent.mkdir(parents=True, exist_ok=True)

    rejected_text = update_frontmatter_fields(
        load_raw_text(path),
        {
            "status": "rejected",
            "updated": iso_date(now_local()),
        },
    )
    write_markdown(archive_path, rejected_text)
    path.unlink()
    append_log_entry(
        domain=args.domain,
        action="reject",
        candidate_id=candidate.candidate_id,
        title=candidate.title,
        details=[
            "动作：驳回并移入 `archive/`",
            f"归档路径：`{archive_path.relative_to(WORKSPACE)}`",
        ],
    )
    print(f"[OK] rejected review item: {archive_path.relative_to(WORKSPACE)}")
    return 0


def ensure_markdown_target(page: str) -> Path:
    raw_target = Path(page)
    if raw_target.is_absolute() or ".." in raw_target.parts:
        raise QueryWriteBackError(f"invalid target page path: {page!r}")
    if raw_target.suffix.lower() != ".md":
        raw_target = raw_target.with_suffix(".md")
    return raw_target


def promote_command(args: argparse.Namespace) -> int:
    path = find_review_path(args.domain, args.candidate_id)
    candidate = load_candidate(path, args.domain)
    if candidate.status != "approved":
        raise QueryWriteBackError(
            f"item must be approved before promote, got {candidate.status!r}"
        )

    timestamp = now_local()
    raw_target = WIKI_ROOT / args.domain / "raw" / ensure_markdown_target(args.page)
    raw_target_exists = raw_target.exists()
    archive_path = archive_path_for(path)
    archive_path.parent.mkdir(parents=True, exist_ok=True)

    raw_text = update_frontmatter_fields(
        load_raw_text(path),
        {
            "type": "raw",
            "domain": args.domain,
            "status": "published",
            "updated": iso_date(timestamp),
        },
    )
    write_markdown(raw_target, raw_text)

    archived_text = update_frontmatter_fields(
        load_raw_text(path),
        {
            "status": "promoted",
            "updated": iso_date(timestamp),
        },
    )
    write_markdown(archive_path, archived_text)
    path.unlink()

    action_word = "覆盖写入" if raw_target_exists else "写入"
    append_log_entry(
        domain=args.domain,
        action="promote",
        candidate_id=candidate.candidate_id,
        title=candidate.title,
        details=[
            f"动作：{action_word} `raw/` 并归档原 review 条目",
            f"raw 页面：`{raw_target.relative_to(WORKSPACE)}`",
            f"归档路径：`{archive_path.relative_to(WORKSPACE)}`",
        ],
    )
    print(f"[OK] promoted review item to raw: {raw_target.relative_to(WORKSPACE)}")
    return 0


def parse_candidate_created(candidate: ReviewCandidate) -> date | None:
    if not candidate.created:
        return None
    try:
        return date.fromisoformat(candidate.created)
    except ValueError:
        try:
            return datetime.fromisoformat(candidate.created).date()
        except ValueError:
            return None


def collect_stats(domain: str) -> dict[str, Any]:
    candidates = scan_candidates(domain)
    review_dir = REVIEW_DIRS[domain]
    archive_dir = review_dir.parent / "archive"
    by_status = Counter(candidate.status for candidate in candidates)
    pending_dates = [
        parsed
        for candidate in candidates
        if candidate.status == REVIEW_STATUS
        for parsed in [parse_candidate_created(candidate)]
        if parsed is not None
    ]
    oldest_pending_age: int | None = None
    if pending_dates:
        oldest_pending_age = max((date.today() - created_at).days for created_at in pending_dates)
    return {
        "domain": domain,
        "review_total": len(candidates),
        "by_status": dict(sorted(by_status.items())),
        "archived_count": len(archive_files(archive_dir)),
        "oldest_pending_age": oldest_pending_age,
    }


def print_stats_block(stats: dict[str, Any]) -> None:
    print(f"[{stats['domain']}]")
    print(f"review_total: {stats['review_total']}")
    if stats["by_status"]:
        for status, count in stats["by_status"].items():
            print(f"{status}: {count}")
    else:
        print("by_status: {}")
    print(f"archived_count: {stats['archived_count']}")
    if stats["oldest_pending_age"] is None:
        print("oldest_pending_age_days: n/a")
    else:
        print(f"oldest_pending_age_days: {stats['oldest_pending_age']}")


def stats_command(domain: str) -> int:
    domains = list(REVIEW_DIRS.keys()) if domain == "all" else [domain]
    domain_stats = [collect_stats(current_domain) for current_domain in domains]

    for index, stats in enumerate(domain_stats):
        if index:
            print()
        print_stats_block(stats)

    if len(domain_stats) > 1:
        total_status = Counter()
        oldest_values = [value for value in (stats["oldest_pending_age"] for stats in domain_stats) if value is not None]
        for stats in domain_stats:
            total_status.update(stats["by_status"])
        print()
        print("[all]")
        print(f"review_total: {sum(stats['review_total'] for stats in domain_stats)}")
        if total_status:
            for status, count in sorted(total_status.items()):
                print(f"{status}: {count}")
        else:
            print("by_status: {}")
        print(f"archived_count: {sum(stats['archived_count'] for stats in domain_stats)}")
        if oldest_values:
            print(f"oldest_pending_age_days: {max(oldest_values)}")
        else:
            print("oldest_pending_age_days: n/a")
    return 0


def main() -> int:
    args = parse_args()
    try:
        if args.command == "list":
            return list_command(args.domain, args.status)
        if args.command == "submit":
            return submit_command(args)
        if args.command == "approve":
            return approve_command(args)
        if args.command == "reject":
            return reject_command(args)
        if args.command == "promote":
            return promote_command(args)
        if args.command == "stats":
            return stats_command(args.domain)
    except QueryWriteBackError as exc:
        print(f"[ERROR] {exc}")
        return 1
    except OSError as exc:
        print(f"[ERROR] filesystem error: {exc}")
        return 1
    raise QueryWriteBackError(f"unsupported command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
