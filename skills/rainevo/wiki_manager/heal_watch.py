"""Conservative wiki compile failure heal watcher for rainevo.

The watcher reads the latest wiki compile report (or a user supplied report),
classifies failed_items / health issues, applies only safe repairs, then reruns
lightweight compile/lint verification. Logs are emitted to stdout for cron use.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from skills.rainevo.wiki_manager._shared import WORKSPACE_ROOT  # noqa: E402

from skills.rainevo.wiki_manager.core import (  # noqa: E402
    FRONTMATTER_KEYS,
    WikiManager,
    dump_markdown,
    get_domain_config,
    infer_category,
    load_markdown,
    markdown_title,
    normalize_frontmatter,
)

STATE_PATH = WORKSPACE_ROOT / "state" / "rainevo" / "wiki_heal_state.json"
REVIEW_QUEUE_PATH = WORKSPACE_ROOT / "state" / "rainevo" / "wiki_heal_review_queue.jsonl"
WAKE_STATE_PATH = WORKSPACE_ROOT / "state" / "rainevo" / "auto_wake_state.json"
LOG_DIRS = [WORKSPACE_ROOT / "logs", Path.home() / ".hermes" / "logs"]
DOMAINS = ("ai", "finance", "reading")
VERIFY_COMPILE_LIMIT = 0

AUTH_PATTERNS = re.compile(r"(401|403|unauthorized|forbidden|api[ _-]?key|auth|authentication|permission denied|认证|鉴权|密钥)", re.I)
MODEL_PATTERNS = re.compile(r"(model .*not found|invalid model|provider error|no available model|模型.*错误|模型不存在)", re.I)
LLM_FAILURE_PATTERNS = re.compile(r"(llm|provider|deepseek|zhipu|glm|openai|no choices|empty content|rate limit|429|timeout)", re.I)
SOURCE_TOO_SHORT_PATTERNS = re.compile(r"(empty body|body length|source.*too short|素材不足|内容太短|空内容)", re.I)
FRONTMATTER_PATTERNS = re.compile(r"(missing frontmatter|缺.*frontmatter|frontmatter.*missing)", re.I)
INDEX_LOG_PATTERNS = re.compile(r"(missing expected index/log file|index\.md|log\.md|compiled index|compiled log|索引|日志)", re.I)
DIR_MISSING_PATTERNS = re.compile(r"(compiled root missing|raw.*missing|compiled.*missing|No such file or directory|FileNotFoundError|目录不存在)", re.I)
QUALITY_PATTERNS = re.compile(r"(compiled_quality|confidence=low|heuristic|low-quality|低质量|编译质量)", re.I)


@dataclass
class ClassifiedIssue:
    domain: str
    error_type: str
    healable: bool
    item: dict[str, Any]
    reason: str


@dataclass
class HealAction:
    error_type: str
    action: str
    attempted: bool
    result: str
    reason: str


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().replace(microsecond=0).isoformat()


def log(domain: str, error_type: str, action: str, result: str, reason: str | None = None) -> None:
    suffix = f" reason={reason}" if reason else ""
    print(f"[WIKI-HEAL] domain={domain} error_type={error_type} action={action} result={result}{suffix}", flush=True)


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def default_state() -> dict[str, Any]:
    return {"domains": {}}


def default_domain_state(domain: str) -> dict[str, Any]:
    return {
        "domain": domain,
        "last_heal_time": None,
        "last_compile_time": None,
        "heal_attempts": [],
    }


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return default_state()
    try:
        state = load_json(STATE_PATH)
    except (OSError, json.JSONDecodeError):
        return default_state()
    if not isinstance(state, dict):
        return default_state()
    # Ensure domains is always a dict (defend against corruption)
    if not isinstance(state.get("domains"), dict):
        state["domains"] = {}
    # Accept the documented single-domain state format and wrap it internally so
    # --domain all can still keep independent per-domain histories.
    domain = str(state.get("domain") or "").strip().lower()
    if domain in DOMAINS:
        return {"domains": {domain: state}}
    return state


def get_domain_state(state: dict[str, Any], domain: str) -> dict[str, Any]:
    domains = state.setdefault("domains", {})
    existing = domains.get(domain)
    if not isinstance(existing, dict):
        existing = default_domain_state(domain)
        domains[domain] = existing
    defaults = default_domain_state(domain)
    for key, value in defaults.items():
        existing.setdefault(key, value)
    if not isinstance(existing.get("heal_attempts"), list):
        existing["heal_attempts"] = []
    return existing


def save_state(state: dict[str, Any], dry_run: bool) -> None:
    if dry_run:
        print("[WIKI-HEAL] dry-run state file not written", flush=True)
        return
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    domains = state.get("domains") if isinstance(state.get("domains"), dict) else {}
    if len(domains) == 1:
        # Mirror the single-domain state at the top level to keep the documented
        # state shape easy to inspect while retaining multi-domain history under
        # the `domains` key for --domain all.
        only_state = dict(next(iter(domains.values())))
        payload = {**only_state, "domains": domains}
    else:
        payload = state
    tmp = STATE_PATH.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    tmp.replace(STATE_PATH)


def append_attempt(domain_state: dict[str, Any], action: HealAction) -> None:
    attempts = domain_state.setdefault("heal_attempts", [])
    attempts.append(
        {
            "time": iso_now(),
            "error_type": action.error_type,
            "action": action.action,
            "result": action.result,
            "attempted": action.attempted,
            "reason": action.reason,
        }
    )
    del attempts[:-50]
    if action.attempted:
        domain_state["last_heal_time"] = attempts[-1]["time"]


def last_heal_today(domain_state: dict[str, Any]) -> bool:
    today = utc_now().date().isoformat()
    last_heal = str(domain_state.get("last_heal_time") or "")
    if last_heal[:10] == today:
        return True
    for attempt in reversed(domain_state.get("heal_attempts", [])):
        if not isinstance(attempt, dict) or not attempt.get("attempted"):
            continue
        time_value = str(attempt.get("time") or "")
        return time_value[:10] == today
    return False


def coerce_report(payload: Any, domain_hint: str | None = None) -> dict[str, Any]:
    """Normalize compile / health / domain-wrapped JSON into a report."""
    if not isinstance(payload, dict):
        return {"domain": domain_hint, "failed_count": 0, "failed_items": []}

    # wiki_manager CLI prints {"ai": {compile result}} for domain commands.
    if domain_hint and isinstance(payload.get(domain_hint), dict):
        inner = dict(payload[domain_hint])
        inner.setdefault("domain", domain_hint)
        return inner

    if "failed_items" in payload or "failed_count" in payload:
        return payload

    # wiki_health_check report: convert issues to failed_items-like records.
    if isinstance(payload.get("issues"), dict):
        issues: list[dict[str, Any]] = []
        for check, items in payload.get("issues", {}).items():
            if not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, dict) and (domain_hint is None or item.get("domain") == domain_hint):
                    issues.append({**item, "check": item.get("check") or check, "error": item.get("detail") or check})
        return {"domain": domain_hint, "failed_count": len(issues), "failed_items": issues, "source": "health_check"}

    return {"domain": domain_hint or payload.get("domain"), "failed_count": 0, "failed_items": []}


def latest_report_file(domain: str) -> Path | None:
    patterns = [
        f"wiki_compile_{domain}*.json",
        f"wiki_health_*{domain}*.json",
        "wiki_health_*.json",
    ]
    candidates: list[Path] = []
    for root in LOG_DIRS:
        if not root.exists():
            continue
        for pattern in patterns:
            candidates.extend(path for path in root.glob(pattern) if path.is_file())
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


def report_from_latest_compile(domain: str) -> dict[str, Any]:
    manager = WikiManager(domain)
    result = manager.compile(dry_run=True, limit=VERIFY_COMPILE_LIMIT, peak_behavior="normal")
    result.setdefault("domain", domain)
    return result


def load_report(domain: str, from_report: str | None) -> tuple[dict[str, Any], Path | None]:
    if from_report:
        report_path = Path(from_report).expanduser()
        if not report_path.is_absolute():
            report_path = WORKSPACE_ROOT / report_path
        return coerce_report(load_json(report_path), domain), report_path

    report_path = latest_report_file(domain)
    if report_path:
        try:
            return coerce_report(load_json(report_path), domain), report_path
        except (OSError, json.JSONDecodeError) as exc:
            log(domain, "report_read_error", f"read {report_path}", "fail", str(exc))

    return report_from_latest_compile(domain), None


def failed_count(report: dict[str, Any]) -> int:
    value = report.get("failed_count")
    if isinstance(value, int):
        return value
    items = report.get("failed_items")
    if isinstance(items, list):
        return len(items)
    summary = report.get("summary")
    if isinstance(summary, dict) and isinstance(summary.get("total_issues"), int):
        return int(summary["total_issues"])
    return 0


def item_text(item: dict[str, Any]) -> str:
    return "\n".join(str(item.get(key) or "") for key in ("error", "issue", "detail", "check", "path", "rel_path", "raw"))


def classify_item(domain: str, item: dict[str, Any]) -> ClassifiedIssue:
    text = item_text(item)
    check = str(item.get("check") or "").lower()

    if check == "compiled_quality" or QUALITY_PATTERNS.search(text):
        return ClassifiedIssue(domain, "compiled_quality_low", False, item, "compiled quality requires manual review")
    if AUTH_PATTERNS.search(text) or MODEL_PATTERNS.search(text):
        return ClassifiedIssue(domain, "auth_or_model_error", False, item, "auth/API key/model errors are not safely healable")
    if check == "empty" or SOURCE_TOO_SHORT_PATTERNS.search(text):
        return ClassifiedIssue(domain, "source_too_short_or_empty", False, item, "source content too short or empty")
    if check in {"category", "tags"} or FRONTMATTER_PATTERNS.search(text):
        return ClassifiedIssue(domain, "frontmatter_missing_fields", True, item, "safe frontmatter defaults can be previewed")
    if INDEX_LOG_PATTERNS.search(text):
        return ClassifiedIssue(domain, "compiled_index_log_missing", True, item, "index/log can be rebuilt")
    if DIR_MISSING_PATTERNS.search(text):
        return ClassifiedIssue(domain, "wiki_directory_missing", True, item, "raw/compiled directories can be created")
    if LLM_FAILURE_PATTERNS.search(text):
        return ClassifiedIssue(domain, "llm_all_failed", True, item, "mark for review queue")
    return ClassifiedIssue(domain, "unknown_unhealable", False, item, "unclassified issue")


def classify_report(domain: str, report: dict[str, Any]) -> list[ClassifiedIssue]:
    items = report.get("failed_items")
    if not isinstance(items, list):
        items = []
    return [classify_item(domain, item) for item in items if isinstance(item, dict)]


def ensure_domain_dirs(domain: str, dry_run: bool) -> HealAction:
    config = get_domain_config(domain)
    targets = [config.root_dir, config.raw_dir, config.compiled_dir]
    action = "mkdir -p raw/ compiled/"
    if dry_run:
        return HealAction("wiki_directory_missing", action, False, "preview", ", ".join(str(path) for path in targets))
    for target in targets:
        target.mkdir(parents=True, exist_ok=True)
    return HealAction("wiki_directory_missing", action, True, "success", "directories ensured")


def rebuild_index_log(domain: str, dry_run: bool) -> HealAction:
    action = "WikiManager.build_index()/maintain()"
    if dry_run:
        return HealAction("compiled_index_log_missing", action, False, "preview", "would rebuild indexes/logs")
    manager = WikiManager(domain)
    maintain_result = manager.maintain(dry_run=False)
    index_result = manager.build_index()
    return HealAction(
        "compiled_index_log_missing",
        action,
        True,
        "success",
        f"maintain_actions={len(maintain_result.get('actions', []))} index_created={len(index_result.get('created', []))}",
    )


def _path_from_item(domain: str, item: dict[str, Any]) -> Path | None:
    raw = str(item.get("path") or item.get("rel_path") or item.get("raw") or "").strip()
    if not raw:
        return None
    path = Path(raw)
    config = get_domain_config(domain)
    if not path.is_absolute():
        if raw.startswith(f"{domain}/"):
            path = config.root_dir.parent / raw
        elif raw.startswith(("raw/", "compiled/")):
            path = config.root_dir / raw
        else:
            path = config.root_dir / raw
    try:
        resolved = path.resolve(strict=False)
        root = config.root_dir.resolve(strict=False)
    except OSError:
        return None
    if resolved != root and root not in resolved.parents:
        return None
    return resolved


def _default_frontmatter(domain: str, path: Path, current_fm: dict[str, Any], body: str) -> dict[str, Any]:
    title = markdown_title(current_fm, body, path.stem)
    category = str(current_fm.get("category") or "").strip() or infer_category(domain, path, title, body)
    fm = normalize_frontmatter(
        frontmatter=current_fm,
        title=title,
        domain=domain,
        category=category,
        doc_type=str(current_fm.get("type") or ("compiled" if "/compiled/" in path.as_posix() else "raw")),
        generated_by=str(current_fm.get("generated_by") or "wiki_heal_watcher"),
    )
    fm.setdefault("sources", [])
    fm.setdefault("provenance", {"workflow": "wiki_heal_watcher"})
    fm.setdefault("status", "draft")
    fm.setdefault("confidence", "low")
    return fm


def preview_frontmatter(domain: str, issues: list[ClassifiedIssue], dry_run: bool) -> list[HealAction]:
    actions: list[HealAction] = []
    for issue in issues:
        path = _path_from_item(domain, issue.item)
        action = "preview default frontmatter"
        if path is None or not path.exists() or path.suffix != ".md":
            actions.append(HealAction(issue.error_type, action, False, "fail", "markdown path missing or unsafe"))
            continue
        try:
            fm, body = load_markdown(path)
            normalized = _default_frontmatter(domain, path, fm, body)
            missing = [key for key in FRONTMATTER_KEYS if key not in fm]
            if not missing:
                actions.append(HealAction(issue.error_type, action, False, "skip", "no missing frontmatter keys detected"))
                continue
            preview = json.dumps({key: normalized.get(key) for key in missing}, ensure_ascii=False, sort_keys=True)
            if dry_run:
                actions.append(HealAction(issue.error_type, action, False, "preview", f"{path}: {preview}"))
                continue
            # Conservative by design: do not overwrite by default.  A future explicit
            # --apply-frontmatter mode can reuse this preview data.
            actions.append(HealAction(issue.error_type, action, False, "marker", f"manual apply required: {preview}"))
        except Exception as exc:  # noqa: BLE001 - marker should retain original exception text
            actions.append(HealAction(issue.error_type, action, False, "fail", str(exc)))
    return actions


def _should_throttle(key: str, cooldown_hours: float = 6.0) -> bool:
    """Return True if *key* was already triggered within *cooldown_hours*."""
    state: dict[str, float] = {}
    if WAKE_STATE_PATH.exists():
        try:
            state = json.loads(WAKE_STATE_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            state = {}
    last = state.get(key, 0)
    now = time.time()
    if now - last < cooldown_hours * 3600:
        return True
    state[key] = now
    WAKE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    WAKE_STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return False


def _wake_via_cron_add(text: str, wake_key: str, cooldown_hours: float = 6.0) -> bool:
    """Create a one-shot cron systemEvent to wake the main session."""
    if _should_throttle(wake_key, cooldown_hours):
        return False
    try:
        hermes_cli = os.environ.get("HERMES_CLI", "/opt/homebrew/bin/hermes")
        result = subprocess.run(
            [
                hermes_cli, "cron", "add",
                "--name", f"rainevo-auto-wake-{wake_key}",
                "--at", "now",
                "--system-event", text,
                "--session", "main",
                "--delete-after-run",
            ],
            cwd=WORKSPACE_ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        if result.returncode != 0:
            print(f"[WAKE-FAIL] key={wake_key} rc={result.returncode} stderr={result.stderr[:200]}", flush=True)
            return False
        return True
    except Exception as exc:
        print(f"[WAKE-FAIL] key={wake_key} exception={exc}", flush=True)
        return False


def _wake_main_session_review(domain: str, count: int) -> None:
    """Notify main session when review queue items are added (kept for compat)."""
    wake_key = f"review-{domain}-llm_all_failed"
    wake_text = (
        f"Rainevo review queue 新增：\n"
        f"  domain={domain}\n"
        f"  error_type=llm_all_failed\n"
        f"  count={count}\n"
        f"  queue={REVIEW_QUEUE_PATH}\n"
        f"请派玄武检查并处理。"
    )
    _wake_via_cron_add(wake_text, wake_key)


def append_review_queue(domain: str, issues: list[ClassifiedIssue], dry_run: bool) -> HealAction:
    action = "mark review queue"
    records = []
    for issue in issues:
        records.append(
            {
                "time": iso_now(),
                "domain": domain,
                "error_type": issue.error_type,
                "item": issue.item,
                "reason": issue.reason,
                "status": "pending_review",
            }
        )
    if dry_run:
        return HealAction("llm_all_failed", action, False, "preview", f"would enqueue {len(records)} item(s)")
    REVIEW_QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with REVIEW_QUEUE_PATH.open("a", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    _wake_main_session_review(domain, len(records))
    return HealAction("llm_all_failed", action, True, "success", f"enqueued {len(records)} item(s)")


def group_issues(issues: list[ClassifiedIssue]) -> dict[str, list[ClassifiedIssue]]:
    grouped: dict[str, list[ClassifiedIssue]] = {}
    for issue in issues:
        grouped.setdefault(issue.error_type, []).append(issue)
    return grouped


def apply_heals(domain: str, issues: list[ClassifiedIssue], dry_run: bool, domain_state: dict[str, Any]) -> list[HealAction]:
    grouped = group_issues(issues)
    actions: list[HealAction] = []

    auto_heal_used = last_heal_today(domain_state)
    for error_type, grouped_issues in grouped.items():
        if error_type in {"compiled_quality_low", "auth_or_model_error", "source_too_short_or_empty", "unknown_unhealable"}:
            action = HealAction(error_type, "record marker", False, "marker", grouped_issues[0].reason)
            actions.append(action)
            continue

        if error_type != "frontmatter_missing_fields" and auto_heal_used:
            action = HealAction(error_type, "skip daily limit", False, "skip", "domain already auto-healed today")
            actions.append(action)
            continue

        before_count = len(actions)
        if error_type == "wiki_directory_missing":
            actions.append(ensure_domain_dirs(domain, dry_run))
        elif error_type == "compiled_index_log_missing":
            actions.append(rebuild_index_log(domain, dry_run))
        elif error_type == "frontmatter_missing_fields":
            actions.extend(preview_frontmatter(domain, grouped_issues, dry_run))
        elif error_type == "llm_all_failed":
            actions.append(append_review_queue(domain, grouped_issues, dry_run))
        else:
            actions.append(HealAction(error_type, "record marker", False, "marker", "unsupported heal type"))

        if any(action.attempted for action in actions[before_count:]):
            # Enforce at most one automatic repair group per domain/day.
            auto_heal_used = True
            domain_state["last_heal_time"] = iso_now()

    return actions


def verify(domain: str, dry_run: bool) -> dict[str, Any]:
    manager = WikiManager(domain)
    compile_result = manager.compile(dry_run=dry_run, limit=VERIFY_COMPILE_LIMIT, peak_behavior="normal")
    lint_result = manager.lint()
    mode = "dry-run" if dry_run else "real"
    print(f"[WIKI-HEAL] domain={domain} verify={mode} compile_failed={compile_result.get('failed_count')} lint_ok={lint_result.get('ok')}", flush=True)
    return {"compile": compile_result, "lint": lint_result}


def run_domain(domain: str, from_report: str | None, dry_run: bool, state: dict[str, Any]) -> int:
    report, report_path = load_report(domain, from_report)
    domain_state = get_domain_state(state, domain)
    if report.get("timestamp"):
        domain_state["last_compile_time"] = report.get("timestamp")
    elif report_path:
        domain_state["last_compile_time"] = datetime.fromtimestamp(report_path.stat().st_mtime, tz=timezone.utc).replace(microsecond=0).isoformat()

    count = failed_count(report)
    if count <= 0:
        log(domain, "none", "scan report", "success", "no failed_items")
        verify_result = verify(domain, dry_run=True)
        domain_state["last_verify"] = {"time": iso_now(), "result": "ok", "compile_failed": verify_result["compile"].get("failed_count")}
        return 0

    issues = classify_report(domain, report)
    if not issues and count > 0:
        issues = [ClassifiedIssue(domain, "unknown_unhealable", False, {}, "failed_count present but failed_items missing")]
    actions = apply_heals(domain, issues, dry_run, domain_state)

    for action in actions:
        append_attempt(domain_state, action)
        log(domain, action.error_type, action.action, action.result, action.reason)

    verify_result = verify(domain, dry_run=dry_run)
    domain_state["last_verify"] = {
        "time": iso_now(),
        "compile_failed": verify_result["compile"].get("failed_count"),
        "lint_ok": verify_result["lint"].get("ok"),
    }
    return 0 if all(action.result in {"success", "preview", "marker", "skip"} for action in actions) else 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="rainevo wiki compile failure heal watcher")
    parser.add_argument("--domain", "--wiki", dest="domain", choices=[*DOMAINS, "all"], default="all")
    parser.add_argument("--from-report", help="JSON report file from wiki compile / health check")
    parser.add_argument("--dry-run", action="store_true", help="Preview repairs; do not write files or state")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    domains = list(DOMAINS) if args.domain == "all" else [args.domain]
    if args.from_report and len(domains) > 1:
        print("--from-report can only be used with a single --domain", file=sys.stderr)
        return 2

    state = load_state()
    exit_code = 0
    for domain in domains:
        try:
            exit_code = max(exit_code, run_domain(domain, args.from_report, args.dry_run, state))
        except Exception as exc:  # noqa: BLE001 - cron watcher should record and continue across domains
            log(domain, "watcher_error", "run_domain", "fail", str(exc))
            exit_code = max(exit_code, 1)
    save_state(state, dry_run=args.dry_run)
    return exit_code
