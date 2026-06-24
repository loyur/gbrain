from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_auto_evolution_no_agent_script_paths_exist() -> None:
    jobs = json.loads((ROOT / "cron" / "jobs.json").read_text(encoding="utf-8"))["jobs"]
    scripts = []
    for job in jobs:
        payload = job.get("payload") or {}
        skills = job.get("skills") or []
        if "auto-evolution" in skills and payload.get("kind") == "noAgentScript":
            scripts.append(payload.get("script"))

    assert scripts, "auto-evolution no_agent cron job not found"
    for script in scripts:
        assert script
        assert (ROOT / script).is_file(), script


def test_auto_evolution_dispatcher_preserves_child_exit_code() -> None:
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")

    # Dispatcher uses timeout helper shape: local rc=$? → BAIHU_EXIT=$rc
    # (not bare BAIHU_EXIT=$?), so accept either form.
    # (2026-06-21: qingshe→baihu rename after profile merge)
    assert "BAIHU_EXIT=" in text
    assert "2>>\"$BAIHU_LOG\" || true" not in text


def test_auto_evolution_dispatchers_have_valid_shell_syntax() -> None:
    scripts = [
        ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh",
        ROOT / "cron" / "no_agent" / "auto_evolution_dispatcher.sh",
    ]
    for script in scripts:
        subprocess.run(["bash", "-n", str(script)], check=True)


def test_auto_evolution_dispatcher_returns_nonzero_for_blocked_child(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()

    # Fake curl: prewarm_27b calls curl -sf --max-time 10 http://127.0.0.1:11434/api/version
    # Must succeed (exit 0) so prewarm passes and dispatcher reaches the hermes call.
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/usr/bin/env bash\n"
        "# Fake curl — always succeed for /health and /v1/chat/completions\n"
        'echo \'{"status":"ok"}\'\n'
        "exit 0\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    # Fake hermes: prints BLOCKED and exits with code 7
    fake_hermes = fake_bin / "hermes"
    fake_hermes.write_text(
        "#!/usr/bin/env bash\n"
        "echo 'BLOCKED fake child failure'\n"
        "exit 7\n",
        encoding="utf-8",
    )
    fake_hermes.chmod(0o755)

    env = os.environ.copy()
    env["HOME"] = str(tmp_path / "home")
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"

    result = subprocess.run(
        [str(ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )

    assert result.returncode == 1
    # Dispatcher prints uppercase status via print_status: first line "BLOCKED",
    # then "Outcome: BLOCKED". Check the uppercase stdout form.
    assert "Outcome: BLOCKED" in result.stdout

    # Wiki record uses lowercase outcome (semantic convention)
    wiki_files = list((tmp_path / "home" / ".hermes").glob("**/自动进化/*.md"))
    assert wiki_files
    wiki_text = wiki_files[0].read_text(encoding="utf-8")
    assert "outcome: blocked" in wiki_text
    assert "exit_code=7" in wiki_text


def test_auto_evolution_dispatcher_prompt_carries_review_path_contract() -> None:
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")

    required = [
        "CODEX_REVIEW_PATHS",
        "CODEX_REVIEW_AUTO_COMMIT_PATHS",
        "fresh verification + scripts/review_gate.sh",
        "wiki/knowledge/memory/runtime record",
        "next_run_at / last_run_at / last_status / last_error",
        "updated_at / paused_at / paused_reason / state",
    ]
    missing = [phrase for phrase in required if phrase not in text]
    assert not missing, f"dispatcher prompt missing auto-evolution gate terms: {missing}"


def test_auto_evolution_skill_defines_structured_evaluation_and_trace() -> None:
    """The skill must codify the three-stage evaluation and the trace schema,
    grounded in Anthropic skill-creator (quick_validate/grader/comparator) and
    Meta-Harness (arXiv 2603.28052: full trace > summary)."""
    skill = ROOT / "skills" / "local-imports" / "auto-evolution" / "SKILL.md"
    text = skill.read_text(encoding="utf-8")

    required_sections = [
        "## Structured Evaluation",
        "## Execution Trace Capture",
        "quick_validate",
        "grader",
        "comparator",
        "trace_<NN>.json",
        "raw_output_log",
        "Meta-Harness",
        "2603.28052",
    ]
    missing = [phrase for phrase in required_sections if phrase not in text]
    assert not missing, f"auto-evolution SKILL.md missing evaluation/trace terms: {missing}"


def test_auto_evolution_dispatcher_captures_full_trace() -> None:
    """The dispatcher must persist qingshe's full stdout untruncated and emit a
    trace_dir pointer — never a head-only summary. Static contract check."""
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")

    # raw log must be written untruncated from the full output
    assert "RAW_LOG=" in text
    assert 'printf \'%s\\n\' "$BAIHU_OUTPUT" > "$RAW_LOG"' in text
    # wiki record must point at the trace rather than inlining a summary
    assert "trace_dir:" in text
    assert "raw_log:" in text
    # the next run's brief must be told to read recent traces (proposer memory)
    assert "trace_*.json" in text
    assert "quick_validate" in text and "grader" in text and "comparator" in text


def test_auto_evolution_dispatcher_run_scoped_freshness() -> None:
    """The dispatcher must use RUN_START_EPOCH + RUN_MARKER for run-scoped evidence,
    not time-relative windows (10 minutes) or day-relative glob (ls trace_*.json)."""
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")

    # Must have run-scoped marker
    assert "RUN_START_EPOCH=" in text
    assert "RUN_MARKER=" in text

    # Must NOT use day-relative trace glob (ls trace_*.json without -newer)
    assert 'ls "${BRIEF_DIR}"/trace_*.json' not in text

    # Must NOT use time-relative commit window
    assert '--since="10 minutes ago"' not in text

    # Must use find -newer for trace evidence
    assert "-newer" in text and "trace_*.json" in text

    # Must use @RUN_START_EPOCH for commit evidence
    assert '--since="@${RUN_START_EPOCH}"' in text


def test_auto_evolution_stale_trace_not_counted_as_evidence(tmp_path: Path) -> None:
    """A stale same-day trace file (mtime before RUN_MARKER) must NOT be counted
    as success evidence. Only trace files newer than the run marker count."""
    import datetime
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()

    # Fake curl: always succeed so prewarm passes
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/usr/bin/env bash\n"
        "echo '{\"status\":\"ok\"}'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    # Fake hermes: prints NO_CHANGE and exits 0
    fake_hermes = fake_bin / "hermes"
    fake_hermes.write_text(
        "#!/usr/bin/env bash\n"
        "echo 'NO_CHANGE nothing to do'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_hermes.chmod(0o755)

    # Create today's BRIEF_DIR with a stale trace file
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d")
    brief_dir = tmp_path / "home" / ".hermes" / "reports" / "agent_artifacts" / today
    brief_dir.mkdir(parents=True)

    # Write a stale trace file, then ensure its mtime is OLD (before the run marker
    # that the dispatcher will create). Touch it to 2 hours ago.
    stale_trace = brief_dir / "trace_01.json"
    stale_trace.write_text(json.dumps({"round": 1, "outcome": "success"}), encoding="utf-8")
    # Set mtime to 2 hours ago so it's stale
    old_time = os.path.getmtime(brief_dir) - 7200
    os.utime(stale_trace, (old_time, old_time))

    env = os.environ.copy()
    env["HOME"] = str(tmp_path / "home")
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"

    result = subprocess.run(
        [str(ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )

    # With stale trace only, dispatcher should NOT upgrade to DONE.
    # It should stay NO_CHANGE (or BLOCKED if no evidence found).
    # The key assertion: stale trace must NOT trigger "upgrading to success".
    assert "Outcome: NO_CHANGE" in result.stdout or "Outcome: BLOCKED" in result.stdout
    # Must NOT contain the upgrade message
    assert "upgrading to success" not in result.stderr


def test_auto_evolution_run_specific_raw_log_still_evidence(tmp_path: Path) -> None:
    """The run-specific RAW_LOG (run_id path) must still work as evidence
    even when no trace files exist. RAW_LOG evidence is checked in the
    NO_CHANGE final branch — output says NO_CHANGE but RAW_LOG has >3
    meaningful lines → dispatcher upgrades to DONE."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()

    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/usr/bin/env bash\n"
        "echo '{\"status\":\"ok\"}'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    # Fake hermes: outputs NO_CHANGE keyword (parsed as outcome=no_change)
    # BUT also produces >3 lines of meaningful output → RAW_LOG captures it all.
    # The dispatcher's final NO_CHANGE branch calls check_dispatcher_evidence,
    # which finds RAW_LOG with meaningful content → upgrades to DONE.
    fake_hermes = fake_bin / "hermes"
    fake_hermes.write_text(
        "#!/usr/bin/env bash\n"
        "echo 'NO_CHANGE nothing to do'\n"
        "echo 'Auto-evolution completed successfully'\n"
        "echo 'Target: some optimization'\n"
        "echo 'Rounds: 3'\n"
        "echo 'All tests passed'\n"
        "echo 'Done with evolution cycle'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_hermes.chmod(0o755)

    env = os.environ.copy()
    env["HOME"] = str(tmp_path / "home")
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"

    result = subprocess.run(
        [str(ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )

    # RAW_LOG has >3 meaningful lines → evidence found → should upgrade NO_CHANGE to DONE
    assert "Outcome: DONE" in result.stdout
    # Verify raw log was written
    import datetime as _dt
    today = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).strftime("%Y-%m-%d")
    raw_logs = list((tmp_path / "home" / ".hermes" / "reports" / "agent_artifacts" / today).glob("*_baihu_raw.log"))
    assert raw_logs, "RAW_LOG should have been written"
    raw_content = raw_logs[0].read_text(encoding="utf-8")
    assert "Auto-evolution completed successfully" in raw_content


def test_auto_evolution_fresh_trace_counted_as_evidence(tmp_path: Path) -> None:
    """A trace file created AFTER the run marker (fresh) must count as evidence."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()

    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/usr/bin/env bash\n"
        "echo '{\"status\":\"ok\"}'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    # Fake hermes: prints NO_CHANGE, but we'll create a fresh trace file
    # in a way that simulates qingshe having written one during execution.
    # Strategy: fake hermes creates a trace file, then dispatcher's evidence check
    # should find it (since trace mtime > RUN_MARKER mtime).
    fake_hermes = fake_bin / "hermes"
    fake_hermes.write_text(
        "#!/usr/bin/env bash\n"
        "# Create a fresh trace file in BRIEF_DIR\n"
        "TODAY=$(TZ=Asia/Shanghai date +%Y-%m-%d)\n"
        "BRIEF_DIR=\"$HOME/.hermes/reports/agent_artifacts/$TODAY\"\n"
        "mkdir -p \"$BRIEF_DIR\"\n"
        "echo '{\"round\":2,\"outcome\":\"success\"}' > \"$BRIEF_DIR/trace_02.json\"\n"
        "echo 'NO_CHANGE nothing to do'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_hermes.chmod(0o755)

    env = os.environ.copy()
    env["HOME"] = str(tmp_path / "home")
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"

    result = subprocess.run(
        [str(ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )

    # Fresh trace file exists → evidence found → should upgrade to DONE
    assert "Outcome: DONE" in result.stdout


def test_auto_evolution_broken_pipe_no_evidence_blocked(tmp_path: Path) -> None:
    """When qingshe output contains ONLY 'Broken pipe' with no fresh trace/commit
    evidence, dispatcher must classify as BLOCKED with explicit no_commit_reason
    mentioning 'Broken pipe' — not fall through to generic 'unrecognized output'.

    Setup: fake hermes emits Broken pipe on both attempts (simulating exhausted retry),
    exits 0, no trace files are created → dispatcher sees Broken pipe + no evidence."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()

    # Fake curl: always succeed so prewarm passes
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/usr/bin/env bash\n"
        "echo '{\"status\":\"ok\"}'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    # Fake hermes: emits Broken pipe error, exit 0 (simulates exhausted retry)
    # The dispatcher's A2 retry branch retries once on Broken pipe, so the fake
    # must produce Broken pipe on every invocation.
    fake_hermes = fake_bin / "hermes"
    fake_hermes.write_text(
        "#!/usr/bin/env bash\n"
        "echo 'API call failed after 3 retries: [Errno 32] Broken pipe'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_hermes.chmod(0o755)

    env = os.environ.copy()
    env["HOME"] = str(tmp_path / "home")
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"

    result = subprocess.run(
        [str(ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )

    # Must return nonzero (BLOCKED → exit 1)
    assert result.returncode == 1, f"Expected exit 1 for BLOCKED, got {result.returncode}. stdout={result.stdout!r}"

    # First line of stdout is BLOCKED
    first_line = result.stdout.strip().split("\n")[0]
    assert first_line == "BLOCKED", f"Expected first line 'BLOCKED', got {first_line!r}"

    # Wiki record contains blocked outcome
    wiki_files = list((tmp_path / "home" / ".hermes").glob("**/自动进化/*.md"))
    assert wiki_files, "Wiki file not found"
    wiki_text = wiki_files[0].read_text(encoding="utf-8")
    assert "outcome: blocked" in wiki_text

    # no_commit_reason explicitly mentions Broken pipe
    assert "Broken pipe" in result.stdout, "no_commit_reason should mention Broken pipe"


def test_auto_evolution_broken_pipe_with_fresh_trace_done(tmp_path: Path) -> None:
    """When qingshe output contains Broken pipe BUT a fresh trace file exists
    (created after RUN_MARKER), dispatcher should classify as success/DONE —
    proving the round 02 freshness mechanism works and doesn't over-classify."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()

    # Fake curl: always succeed so prewarm passes
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/usr/bin/env bash\n"
        "echo '{\"status\":\"ok\"}'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    # Fake hermes: emits Broken pipe BUT also creates a fresh trace file.
    # The trace file is created AFTER the dispatcher's RUN_MARKER (which is
    # created before prewarm, before the hermes call), so it counts as evidence.
    fake_hermes = fake_bin / "hermes"
    fake_hermes.write_text(
        "#!/usr/bin/env bash\n"
        "TODAY=$(TZ=Asia/Shanghai date +%Y-%m-%d)\n"
        "BRIEF_DIR=\"$HOME/.hermes/reports/agent_artifacts/$TODAY\"\n"
        "mkdir -p \"$BRIEF_DIR\"\n"
        "echo '{\"round\":3,\"outcome\":\"success\"}' > \"$BRIEF_DIR/trace_03.json\"\n"
        "echo 'API call failed after 3 retries: [Errno 32] Broken pipe'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_hermes.chmod(0o755)

    env = os.environ.copy()
    env["HOME"] = str(tmp_path / "home")
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"

    result = subprocess.run(
        [str(ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )

    # Fresh trace file exists → evidence found → should upgrade to DONE
    assert "Outcome: DONE" in result.stdout, f"Expected DONE with fresh trace, got stdout={result.stdout!r}"


def test_auto_evolution_dispatcher_prompt_no_overwrite_trace_rule() -> None:
    """The dispatcher BRIEF_PROMPT must contain an explicit no-overwrite trace
    rule so qingshe never clobbers an existing trace_<NN>.json file."""
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")

    # Must mention overwrite protection (in Chinese or English)
    assert "不得覆盖" in text or "overwrite" in text.lower(), \
        "BRIEF_PROMPT missing no-overwrite trace rule"

    # Must mention next free number / selection logic
    assert "下一个" in text or "next" in text.lower() or "free" in text.lower(), \
        "BRIEF_PROMPT missing next-free-number trace selection guidance"

    # Must distinguish daily_cron vs manual_multi_round trace behavior
    assert "daily_cron" in text or "daily" in text.lower(), \
        "BRIEF_PROMPT missing daily_cron trace mode distinction"


def test_auto_evolution_dispatcher_prompt_manual_multi_round_wiki_once() -> None:
    """The dispatcher BRIEF_PROMPT must contain a run-level wiki sequencing rule
    for manual_multi_round — only ONE wiki entry per full manual run, not per round."""
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")

    # Must mention manual_multi_round
    assert "manual_multi_round" in text, \
        "BRIEF_PROMPT missing manual_multi_round reference"

    # Must mention one run-level wiki entry concept
    assert "one run-level" in text.lower() or "一条" in text or "只写" in text, \
        "BRIEF_PROMPT missing one-run-level-wiki sequencing rule"


def test_no_change_diagnostic_doc_stale_trace_not_evidence() -> None:
    """The no-change-diagnostic reference doc must state that stale trace files
    (mtime before run marker) do not count as evidence for the current run."""
    doc = ROOT / "skills" / "local-imports" / "auto-evolution" / "references" / "no-change-diagnostic.md"
    text = doc.read_text(encoding="utf-8")

    # Must mention stale trace files not counting as evidence
    assert "stale trace" in text.lower() or "stale" in text.lower(), \
        "doc missing stale trace concept"
    assert "evidence" in text.lower(), \
        "doc missing evidence concept"
    # Must say stale trace does NOT count / is NOT evidence
    assert "不算" in text or "not count" in text.lower() or "does not count" in text.lower() or \
           "不算当前" in text or "not.*evidence" in text.lower().replace(" ", ""), \
        "doc must state stale trace does not count as evidence"


def test_no_change_diagnostic_doc_broken_pipe_blocked() -> None:
    """The no-change-diagnostic reference doc must state that exhausted Broken pipe
    without fresh evidence is classified as BLOCKED, not NO_CHANGE."""
    doc = ROOT / "skills" / "local-imports" / "auto-evolution" / "references" / "no-change-diagnostic.md"
    text = doc.read_text(encoding="utf-8")

    # Must mention Broken pipe
    assert "Broken pipe" in text, \
        "doc missing Broken pipe reference"
    # Must say it's BLOCKED, not NO_CHANGE
    assert "BLOCKED" in text or "blocked" in text, \
        "doc must classify Broken pipe as BLOCKED"
    # Must contrast with NO_CHANGE (i.e. say it's NOT no_change)
    assert "no_change" in text.lower() or "NO_CHANGE" in text, \
        "doc must mention NO_CHANGE in Broken pipe context"


def test_no_change_diagnostic_doc_run_scoped_fresh_evidence() -> None:
    """The no-change-diagnostic reference doc must describe run-scoped fresh evidence
    that can override parser failure."""
    doc = ROOT / "skills" / "local-imports" / "auto-evolution" / "references" / "no-change-diagnostic.md"
    text = doc.read_text(encoding="utf-8")

    # Must mention run-scoped concept
    assert "run-scoped" in text.lower() or "run scoped" in text.lower(), \
        "doc missing run-scoped concept"
    # Must mention fresh evidence
    assert "fresh" in text.lower() and "evidence" in text.lower(), \
        "doc missing fresh evidence concept"


def test_no_change_diagnostic_doc_three_path_diagnosis() -> None:
    """The no-change-diagnostic reference doc must contain explicit three-path
    diagnosis covering: real no_change, dispatcher early failure, and
    qingshe success + dispatcher capture failure."""
    doc = ROOT / "skills" / "local-imports" / "auto-evolution" / "references" / "no-change-diagnostic.md"
    text = doc.read_text(encoding="utf-8")

    # Three paths must be named
    assert "真正的 no_change" in text or "real no_change" in text.lower(), \
        "doc missing path A (real no_change)"
    assert "dispatcher" in text.lower() and ("早退" in text or "early" in text.lower() or "失败" in text), \
        "doc missing path B (dispatcher early failure)"
    assert "qingshe" in text.lower(), \
        "doc must reference qingshe in three-path context"
    assert "3" in text and ("路径" in text or "path" in text.lower()), \
        "doc must mention 3 paths"


def test_glm_review_empty_diff_short_circuit(tmp_path: Path) -> None:
    """When glm_review.sh is given files with no working-tree changes,
    it should return PASS without calling the GLM API (empty diff short-circuit).

    Creates a minimal git repo, stages a file, then calls glm_review.sh on it
    with no working-tree changes — expects PASS short-circuit."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "hello.txt").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@test.com"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "add", "hello.txt"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

    # Now hello.txt is tracked with no working-tree changes
    result = subprocess.run(
        ["bash", str(ROOT / "scripts" / "glm_review.sh"), "--paths",
         str(repo / "hello.txt")],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        env={**os.environ, "GLM_API_KEY": ""},  # no API key → would FAIL if called
    )
    # Must short-circuit with PASS, not hit the API
    assert '"verdict":"PASS"' in result.stdout or '"verdict": "PASS"' in result.stdout, \
        f"Expected PASS short-circuit, got: {result.stdout!r}"
    assert "no changes to review" in result.stdout, \
        f"Expected 'no changes to review' message, got: {result.stdout!r}"
    # Must NOT attempt API call (no GLM-5.2 Review banner)
    assert ">>> GLM-5.2 Review" not in result.stdout, \
        "Should not call GLM API when there's no diff"


def test_glm_review_tracked_no_change_no_whole_file_dump() -> None:
    """build_diff_payload should NOT dump the entire file content for a
    tracked file that simply has no changes. Only untracked/new files get
    the full-file dump fallback."""
    script = ROOT / "scripts" / "glm_review.sh"
    text = script.read_text(encoding="utf-8")

    # The fallback to cat full file must be guarded by an untracked check
    # (ls-files --others --exclude-standard)
    assert "ls-files" in text, \
        "build_diff_payload must check whether file is untracked before dumping full content"
    assert "--others" in text, \
        "Must use ls-files --others to detect truly new/untracked files"
    assert "NEW FILE" in text, \
        "Full-file dump fallback must still exist for genuinely new files"


def test_glm_review_empty_pathlist_short_circuit() -> None:
    """When no paths are provided (and not reading from stdin), should short-circuit PASS."""
    result = subprocess.run(
        ["bash", str(ROOT / "scripts" / "glm_review.sh")],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        input="",  # empty stdin but we're not in pipe mode since no --paths
    )
    # With no paths and no pipe, should return PASS with no changes
    assert '"verdict":"PASS"' in result.stdout or '"verdict": "PASS"' in result.stdout, \
        f"Expected PASS for empty paths, got: {result.stdout!r}"


def test_codex_health_check_script_exists() -> None:
    """Verify the Codex OAuth health check script is present and executable."""
    import os
    script = ROOT / "scripts" / "cron" / "no_agent" / "codex_health_check.sh"
    assert script.exists(), f"missing: {script}"
    assert os.access(script, os.X_OK), f"not executable: {script}"
    # Output format check
    text = script.read_text(encoding="utf-8")
    assert "codex doctor" in text
    assert "CODEX_API_KEY" in text
    assert "codex-app-server" in text


def test_dispatcher_next_trace_number_helper() -> None:
    """Verify next_trace_number() function exists and returns zero-padded 2-digit."""
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")
    assert "next_trace_number()" in text
    assert 'printf \'%02d\'' in text or 'printf "%02d"' in text
    # mkdir lock pattern
    assert "mkdir" in text and ".trace_num.lock" in text


def test_dispatcher_uses_next_trace_number_in_main() -> None:
    """Verify dispatcher main() calls next_trace_number() to pick trace number."""
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")
    # main() should call next_trace_number before invoking qingshe
    assert "TRACE_NUM=$(next_trace_number" in text or "TRACE_NUM=`next_trace_number" in text
