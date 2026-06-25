from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from ._shared import (
    AI_CATEGORIES,
    CATEGORY_RULES,
    FINANCE_CATEGORIES,
    FRONTMATTER_KEYS,
    READING_CATEGORIES,
    VALID_PAGE_TYPES,
    WIKI_ROOT,
    WORKSPACE_ROOT,
    DomainConfig,
    append_markdown_log,
    backup_directory,
    discover_workspace_root,
    dump_markdown,
    ensure_dir,
    get_domain_config,
    infer_category,
    load_markdown,
    markdown_title,
    normalize_frontmatter,
    normalize_sources,
    now_iso,
    slugify,
    today_str,
)
from .compiler import compile_domain, rebuild_cross_references, update_cross_references_incremental
from .run_report import RunReport

COLLECTOR_SCRIPTS = {
    "ai": "collect_ai_wiki_sources.py",
    "finance": "collect_finance_wiki_sources.py",
    "reading": "collect_reading_sources.py",
}

LEGACY_BACKED_COMMANDS = {
    "semantic-crossref": "wiki_cross_references.py",
    "crossref-suggest": "wiki_cross_references.py",
}


class WikiManager:
    def __init__(self, domain: str):
        self.config = get_domain_config(domain)

    @property
    def domain(self) -> str:
        return self.config.domain

    def compile(
        self,
        *,
        raw_dir: str | Path | None = None,
        compiled_dir: str | Path | None = None,
        category: str | None = None,
        dry_run: bool = False,
        limit: int | None = None,
        offset: int = 0,
        since: str | None = None,
        peak_behavior: str = "auto",
        inter_file_delay: float = 0,
        compile_config_path: str | Path | None = None,
        workers: int | None = None,
        batch_size: int | None = None,
        context_seed: str | Path | None = None,
        run_id: str | None = None,
        max_jobs: int = 0,
        resume_run_id: str | None = None,
        plan_only: bool = False,
    ) -> dict[str, Any]:
        return compile_domain(
            self.config,
            raw_dir=Path(raw_dir) if raw_dir else None,
            compiled_dir=Path(compiled_dir) if compiled_dir else None,
            category=category,
            dry_run=dry_run,
            limit=limit,
            offset=offset,
            since=since,
            peak_behavior=peak_behavior,
            inter_file_delay=inter_file_delay,
            compile_config_path=compile_config_path,
            workers=workers,
            batch_size=batch_size,
            context_seed=context_seed,
            run_id=run_id,
            max_jobs=max_jobs,
            resume_run_id=resume_run_id,
            plan_only=plan_only,
        )

    def lint(self, wiki_root: str | Path | None = None) -> dict[str, Any]:
        from .linter import lint_domain

        return lint_domain(self.config if wiki_root is None else get_domain_config(self.domain))

    def maintain(self, wiki_root: str | Path | None = None, dry_run: bool = False, migrate_compiled: bool = True) -> dict[str, Any]:
        from .maintenance import maintain_domain

        return maintain_domain(
            self.config if wiki_root is None else get_domain_config(self.domain),
            dry_run=dry_run,
            migrate_compiled=migrate_compiled,
        )

    def build_index(self, wiki_root: str | Path | None = None) -> dict[str, Any]:
        from .maintenance import build_indexes

        return build_indexes(self.config if wiki_root is None else get_domain_config(self.domain))

    def notify_review(self, days: int = 14, limit: int = 20) -> dict[str, Any]:
        from .maintenance import notify_review

        return notify_review(self.config, days=days, limit=limit)

    def crossref(
        self,
        *,
        full: bool = False,
        incremental: bool = False,
        pages: list[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if full:
            return rebuild_cross_references(self.config.compiled_dir, self.domain, dry_run=dry_run)
        if incremental:
            return update_cross_references_incremental(
                self.config.compiled_dir,
                self.domain,
                pages or [],
                dry_run=dry_run,
            )
        raise ValueError("crossref requires --full or --incremental")



def _print_json(data: dict[str, Any]) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _wiki_manager_path(*parts: str) -> Path:
    return WORKSPACE_ROOT / "skills" / "rainevo" / "wiki_manager" / Path(*parts)


def _rainevo_script_path(*parts: str) -> Path:
    return WORKSPACE_ROOT / "skills" / "rainevo" / "scripts" / Path(*parts)


def _call_python(script: Path, args: list[str]) -> int:
    return int(subprocess.call([sys.executable, str(script), *args]))


def _run_collect(domain: str, extra_args: list[str]) -> int:
    domains = ["ai", "finance", "reading"] if domain == "all" else [domain]
    rc = 0
    for item in domains:
        script = _wiki_manager_path(COLLECTOR_SCRIPTS[item])
        step_rc = _call_python(script, extra_args)
        if step_rc != 0 and rc == 0:
            rc = step_rc
    return rc


def _run_pipeline(domain: str, dry_run: bool) -> int:
    script = WORKSPACE_ROOT / "skills" / "rainevo" / "cron" / "wiki_pipeline.sh"
    args = [domain]
    if dry_run:
        args.append("--dry-run")
    return int(subprocess.call(["bash", str(script), *args]))



def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rainevo WikiOps module")
    sub = parser.add_subparsers(dest="command", required=True)

    p_collect = sub.add_parser("collect")
    p_collect.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], default="all")
    p_collect.add_argument("--dry-run", action="store_true")

    p_compile = sub.add_parser("compile")
    p_compile.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], default="all")
    p_compile.add_argument("--category")
    p_compile.add_argument("--raw-dir")
    p_compile.add_argument("--compiled-dir")
    p_compile.add_argument("--dry-run", action="store_true")
    p_compile.add_argument("--limit", type=int)
    p_compile.add_argument("--offset", type=int, default=0, help="skip the first N selected raw files")
    p_compile.add_argument("--since", type=str, help="ISO8601: only compile raw files modified after this time")
    p_compile.add_argument("--peak-behavior", choices=["auto", "reduce", "defer", "normal"], default="auto",
                           help="peak hour handling: auto=detect peak (default), reduce=force peak mode, "
                                "defer=skip compile during peak, normal=ignore peak")
    p_compile.add_argument("--inter-file-delay", type=float, default=0,
                           help="override inter-file delay in seconds (0=auto based on peak detection)")
    p_compile.add_argument("--compile-config", dest="compile_config_path", type=str,
                           help="YAML/JSON compile config path (default: config/wiki_compile.json)")
    p_compile.add_argument("--workers", type=int, help="override normal compile worker count")
    p_compile.add_argument("--batch-size", type=int, help="override raw file batch size")
    p_compile.add_argument("--context-seed", type=str,
                           help="dispatch seed path; only stable wiki compile rules are injected into LLM system context")
    p_compile.add_argument("--run-id", type=str, help="compile plan run id; enables resumable plan mode")
    p_compile.add_argument("--max-jobs", type=int, default=0,
                           help="maximum compile jobs to execute in this run (0=all; enables resumable plan mode when >0)")
    p_compile.add_argument("--resume", "--resume-run-id", dest="resume_run_id", type=str,
                           help="load an existing compile plan run id and continue pending jobs")
    p_compile.add_argument("--plan-only", action="store_true",
                           help="create or refresh a resumable compile plan without calling the LLM")

    p_lint = sub.add_parser("lint")
    p_lint.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], default="all")

    p_gate = sub.add_parser("gate")
    p_gate.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], default="all")

    p_maintain = sub.add_parser("maintain")
    p_maintain.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], default="all")
    p_maintain.add_argument("--dry-run", action="store_true")
    p_maintain.add_argument("--apply", dest="dry_run", action="store_false", help="compatibility no-op; apply is the default")
    p_maintain.set_defaults(dry_run=False)
    p_maintain.add_argument("--skip-migrate-compiled", action="store_true")

    p_index = sub.add_parser("build-index")
    p_index.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], default="all")

    p_memory_index = sub.add_parser("index")
    p_memory_index.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], default="all")

    p_notify = sub.add_parser("notify-review")
    p_notify.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], default="all")
    p_notify.add_argument("--days", type=int, default=14)
    p_notify.add_argument("--limit", type=int, default=20)

    p_crossref = sub.add_parser("crossref")
    p_crossref.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], default="all")
    mode = p_crossref.add_mutually_exclusive_group(required=True)
    mode.add_argument("--full", action="store_true", help="rebuild the full cross-reference index")
    mode.add_argument("--incremental", action="store_true", help="refresh changed pages and related pages")
    p_crossref.add_argument("--page", "--pages", dest="pages", action="append", default=[],
                            help="compiled page path for incremental refresh; repeat for multiple pages")
    p_crossref.add_argument("--dry-run", action="store_true")

    sub.add_parser(
        "semantic-crossref",
        aliases=["crossref-suggest"],
        add_help=False,
        help="legacy-backed LLM semantic association writer",
    )
    sub.add_parser(
        "health-check",
        add_help=False,
        help="module-owned wiki health check",
    )
    sub.add_parser(
        "finance-quality-gate",
        add_help=False,
        help="module-owned finance raw quality gate",
    )
    sub.add_parser(
        "vault-index",
        aliases=["hot-index"],
        add_help=False,
        help="module-owned _index.md/hot.md generator",
    )
    sub.add_parser(
        "add-internal-links",
        aliases=["linking"],
        add_help=False,
        help="module-owned compiled wikilink writer",
    )
    sub.add_parser(
        "finance-link-builder",
        add_help=False,
        help="module-owned finance raw sector/stock linker",
    )

    p_report = sub.add_parser("report")
    p_report.add_argument("--latest", action="store_true", required=True, help="show the latest run report")
    p_report.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], required=True)

    p_cleanup = sub.add_parser("cleanup-orphans", aliases=["cleanup"])
    p_cleanup.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading", "all"], default="all")
    p_cleanup.add_argument("--dry-run", dest="dry_run", action="store_true", default=True)
    p_cleanup.add_argument("--apply", dest="dry_run", action="store_false", help="delete raw files, state records, and gbrain index entries")
    p_cleanup.add_argument("--user-id", default="shared")

    sub.add_parser(
        "ingest-news",
        add_help=False,
        help="Sync public.news_data rows into wiki raw markdown",
    )
    sub.add_parser(
        "cleanup-expired",
        add_help=False,
        help="Merge and delete expired transient wiki pages",
    )
    sub.add_parser(
        "heal-watch",
        add_help=False,
        help="Conservative wiki compile failure heal watcher",
    )
    sub.add_parser(
        "daily-info",
        add_help=False,
        help="AI-compile daily info raw dump into curated summary",
    )

    p_quality = sub.add_parser("quality")
    p_quality.add_argument("quality_args", nargs=argparse.REMAINDER)

    p_pipeline = sub.add_parser("pipeline")
    p_pipeline.add_argument("pipeline_domain", nargs="?", choices=["ai", "finance", "reading"])
    p_pipeline.add_argument("--domain", "--wiki", dest="domain", choices=["ai", "finance", "reading"])
    p_pipeline.add_argument("--dry-run", action="store_true")

    p_full_patrol = sub.add_parser("wiki-full-patrol")
    p_full_patrol.add_argument("--domain", "-d", choices=["ai", "finance", "reading", "all"], default="all")
    p_full_patrol.add_argument("--json", action="store_true")
    p_full_patrol.add_argument("--write-report", action="store_true")

    p_clean_stock = sub.add_parser("clean-stock")
    p_clean_stock.add_argument("path", type=Path)
    p_clean_stock.add_argument("--stock-code")
    p_clean_stock.add_argument("--stock-name")
    p_clean_stock.add_argument("--compiled-root", type=Path)
    p_clean_stock.add_argument("--dry-run", action="store_true")

    p_sync = sub.add_parser("sync-themes",
                            help="sync stock concept theme tags from tushare into 个股分析 frontmatter")
    p_sync.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    p_sync.add_argument("--refresh-cache", action="store_true",
                        help="force re-fetch tushare (default: reuse cache)")
    p_sync.add_argument("--cache-only", action="store_true",
                        help="only refresh cache, do not process wiki")
    p_sync.add_argument("--no-refresh", action="store_true",
                        help="refuse to access tushare; fail if cache missing/incomplete")
    p_sync.add_argument("--cache-max-age-days", type=float, default=8.0, metavar="N",
                        help="apply warns if cache older than N days (default: 8)")
    p_sync.add_argument("--only", nargs="+", metavar="FILE", help="only process these files (debug)")
    p_sync.add_argument("--json", action="store_true", help="output report as JSON")

    args, unknown_args = parser.parse_known_args(argv)

    if args.command == "collect":
        extra_args = []
        if args.dry_run:
            extra_args.append("--dry-run")
        extra_args.extend(unknown_args)
        return _run_collect(args.domain, extra_args)

    if args.command == "gate":
        return _call_python(
            _wiki_manager_path("wiki_compile_gate.py"),
            ["--domain", args.domain, *unknown_args],
        )

    if args.command == "quality":
        return _call_python(_wiki_manager_path("quality.py"), [*args.quality_args, *unknown_args])

    if args.command == "index":
        return _call_python(
            _rainevo_script_path("index_memory.py"),
            ["--domain", args.domain, *unknown_args],
        )

    if args.command == "pipeline":
        domain = args.domain or args.pipeline_domain
        if domain is None:
            parser.error("pipeline requires --domain or a positional domain")
        if unknown_args:
            parser.error(f"unrecognized arguments for pipeline: {' '.join(unknown_args)}")
        return _run_pipeline(domain, dry_run=args.dry_run)

    if args.command == "health-check":
        from .health_check import main as health_check_main

        return health_check_main(unknown_args)

    if args.command == "finance-quality-gate":
        from .finance_quality_gate import main as finance_quality_gate_main

        return finance_quality_gate_main(unknown_args)

    if args.command in {"vault-index", "hot-index"}:
        from .vault_index import main as vault_index_main

        return vault_index_main(unknown_args)

    if args.command in {"add-internal-links", "linking"}:
        from .internal_links import main as internal_links_main

        return internal_links_main(unknown_args)

    if args.command == "finance-link-builder":
        from .finance_link_builder import main as finance_link_builder_main

        return finance_link_builder_main(unknown_args)

    if args.command == "ingest-news":
        from .ingest_news import main as ingest_news_main

        return ingest_news_main(unknown_args)

    if args.command == "cleanup-expired":
        from .cleanup_expired import main as cleanup_expired_main

        return cleanup_expired_main(unknown_args)

    if args.command == "heal-watch":
        from .heal_watch import main as heal_watch_main

        return heal_watch_main(unknown_args)

    if args.command == "daily-info":
        from .daily_info_compile import main as daily_info_main

        return daily_info_main(unknown_args)

    if args.command == "clean-stock":
        if unknown_args:
            parser.error(f"unrecognized arguments for clean-stock: {' '.join(unknown_args)}")
        from .finance_compiled_cleaner import clean_stock_compiled_file

        result = clean_stock_compiled_file(
            args.path,
            stock_code=args.stock_code,
            stock_name=args.stock_name,
            compiled_root=args.compiled_root,
            dry_run=args.dry_run,
        )
        _print_json(result)
        return 0

    if args.command == "sync-themes":
        if unknown_args:
            parser.error(f"unrecognized arguments for sync-themes: {' '.join(unknown_args)}")
        from .sync_stock_themes import main as sync_themes_main

        cli = []
        if args.apply:
            cli.append("--apply")
        if args.refresh_cache:
            cli.append("--refresh-cache")
        if args.cache_only:
            cli.append("--cache-only")
        if args.no_refresh:
            cli.append("--no-refresh")
        if args.cache_max_age_days is not None:
            cli.extend(["--cache-max-age-days", str(args.cache_max_age_days)])
        if args.only:
            cli.extend(["--only", *args.only])
        if args.json:
            cli.append("--json")
        return sync_themes_main(cli)

    if args.command in LEGACY_BACKED_COMMANDS:
        return _call_python(_rainevo_script_path(LEGACY_BACKED_COMMANDS[args.command]), unknown_args)

    if unknown_args:
        parser.error(f"unrecognized arguments: {' '.join(unknown_args)}")

    domains = ["ai", "finance", "reading"] if args.domain == "all" else [args.domain]
    results: dict[str, Any] = {}

    for domain in domains:
        manager = WikiManager(domain)
        if args.command == "compile":
            results[domain] = manager.compile(
                raw_dir=args.raw_dir,
                compiled_dir=args.compiled_dir,
                category=args.category,
                dry_run=args.dry_run,
                limit=args.limit,
                offset=args.offset,
                since=args.since,
                peak_behavior=args.peak_behavior,
                inter_file_delay=args.inter_file_delay,
                compile_config_path=args.compile_config_path,
                workers=args.workers,
                batch_size=args.batch_size,
                context_seed=args.context_seed,
                run_id=args.run_id,
                max_jobs=args.max_jobs,
                resume_run_id=args.resume_run_id,
                plan_only=args.plan_only,
            )
        elif args.command == "lint":
            results[domain] = manager.lint()
        elif args.command == "maintain":
            results[domain] = manager.maintain(dry_run=args.dry_run, migrate_compiled=not args.skip_migrate_compiled)
        elif args.command == "build-index":
            results[domain] = manager.build_index()
        elif args.command == "notify-review":
            if args.domain == "all":
                from .maintenance import notify_review_all

                results = notify_review_all(days=args.days, limit=args.limit)
                _print_json(results)
                return 0
            results[domain] = manager.notify_review(days=args.days, limit=args.limit)
        elif args.command == "crossref":
            results[domain] = manager.crossref(
                full=args.full,
                incremental=args.incremental,
                pages=args.pages,
                dry_run=args.dry_run,
            )
        elif args.command in {"cleanup-orphans", "cleanup"}:
            from .cleanup_orphans import cleanup_orphans

            results = cleanup_orphans(
                domain=args.domain,
                dry_run=args.dry_run,
                user_id=args.user_id,
            )
            _print_json(results)
            return 0 if results.get("ok", False) else 1
        elif args.command == "ingest-news":
            from .ingest_news import main as ingest_news_main

            return ingest_news_main(unknown_args)
        elif args.command == "cleanup-expired":
            from .cleanup_expired import main as cleanup_expired_main

            return cleanup_expired_main(unknown_args)
        elif args.command == "heal-watch":
            from .heal_watch import main as heal_watch_main

            return heal_watch_main(unknown_args)
        elif args.command == "daily-info":
            from .daily_info_compile import main as daily_info_main

            return daily_info_main(unknown_args)
        elif args.command == "report":
            report = RunReport.latest(WORKSPACE_ROOT / "state", domain)
            results[domain] = report.to_dict() if report is not None else None

    if args.command == "wiki-full-patrol":
        from .wiki_full_patrol import main as full_patrol_main
        return full_patrol_main(sys.argv[2:] if len(sys.argv) > 2 else [])

    _print_json(results)
    if args.command == "compile" and any(
        isinstance(result, dict) and int(result.get("failed_count") or 0) > 0
        for result in results.values()
    ):
        return 1
    return 0
