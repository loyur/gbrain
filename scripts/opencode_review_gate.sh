#!/usr/bin/env bash
# Opencode Review Gate - Lightweight review for simple changes
# Used as primary reviewer for simple changes, fallback for complex changes

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REVIEW_OUTPUT=""
EXIT_CODE=0
CODEX_REVIEW_PATHS="${CODEX_REVIEW_PATHS:-}"

review_pathspec_args() {
    if [[ -n "$CODEX_REVIEW_PATHS" ]]; then
        # Existing callers pass pathspecs as a whitespace-separated list.
        printf '%s\n' $CODEX_REVIEW_PATHS
        return 0
    fi

    git diff --cached --name-only 2>/dev/null | sort -u
    git diff --name-only 2>/dev/null | sort -u
}

# ========== Review Functions ==========

check_syntax() {
  local files="$1"
  local issues=()
  
  while IFS= read -r file; do
    [[ -z "$file" ]] && continue
    
    # Skip deleted files (not on disk)
    if [[ ! -f "$file" ]]; then
      continue
    fi
    
    case "$file" in
      *.py)
        if ! python3 -m py_compile "$file" 2>/dev/null; then
          issues+=("Syntax error in $file")
        fi
        ;;
      *.sh)
        if ! bash -n "$file" 2>/dev/null; then
          issues+=("Syntax error in $file")
        fi
        ;;
      *.js|*.ts)
        # Try to detect syntax issues with node if available
        if command -v node >/dev/null 2>&1; then
          if ! node --check "$file" 2>/dev/null; then
            issues+=("Potential syntax error in $file")
          fi
        fi
        ;;
    esac
  done <<< "$files"
  
  if [[ ${#issues[@]} -gt 0 ]]; then
    echo "## Syntax Issues"
    for issue in "${issues[@]}"; do
      echo "- ❌ $issue"
    done
    return 1
  else
    echo "## Syntax Check"
    echo "- ✅ All files pass syntax check"
    return 0
  fi
}

check_security_redflags() {
  local files="$1"
  local flags=()
  
  while IFS= read -r file; do
    [[ -z "$file" ]] && continue
    
    # Skip non-code files
    case "$file" in
      *.md|*.txt|*.rst|*.yaml|*.yml|*.json|*.toml|*.ini|*.cfg) continue ;;
    esac
    
    # Check for security red flags in diff
    local diff_content
    diff_content=$(git diff HEAD -- "$file" 2>/dev/null || true)
    
    # Hardcoded secrets
    if echo "$diff_content" | grep -qEi '(password|secret|token|api_key|private_key)\s*[=:]\s*["\047][^"\047]{8,}'; then
      flags+=("$file: Possible hardcoded secret detected")
    fi
    
    # SQL injection patterns
    if echo "$diff_content" | grep -qEi '(execute|query|raw)\s*\(.+\+'; then
      flags+=("$file: Possible SQL injection pattern (string concatenation in query)")
    fi
    
    # Unsafe eval/exec
    if echo "$diff_content" | grep -qEi '\beval\s*\(|\bexec\s*\('; then
      flags+=("$file: Unsafe eval/exec usage detected")
    fi
    
    # Path traversal
    if echo "$diff_content" | grep -qEi 'open\s*\(.+\+.*\)'; then
      flags+=("$file: Possible path traversal (unsanitized path concatenation)")
    fi
    
    # Command injection
    if echo "$diff_content" | grep -qEi '(os\.system|subprocess\.call|subprocess\.run)\s*\(.+\+'; then
      flags+=("$file: Possible command injection (unsanitized command)")
    fi
  done <<< "$files"
  
  if [[ ${#flags[@]} -gt 0 ]]; then
    echo ""
    echo "## Security Red Flags"
    for flag in "${flags[@]}"; do
      echo "- 🚨 $flag"
    done
    return 1
  else
    echo ""
    echo "## Security Check"
    echo "- ✅ No obvious security red flags"
    return 0
  fi
}

check_basic_quality() {
  local files="$1"
  local issues=()
  
  while IFS= read -r file; do
    [[ -z "$file" ]] && continue
    
    case "$file" in
      *.py)
        # Check for common Python anti-patterns
        local content
        content=$(git show HEAD:"$file" 2>/dev/null || cat "$file" 2>/dev/null || true)
        
        if echo "$content" | grep -q 'print('; then
          issues+=("$file: Debug print() statements found")
        fi
        
        if echo "$content" | grep -q 'except:'; then
          issues+=("$file: Bare except: clause (catches KeyboardInterrupt, SystemExit)")
        fi
        
        if echo "$content" | grep -qE 'import\s+\*'; then
          issues+=("$file: Wildcard import (import *)")
        fi
        ;;
      *.js|*.ts)
        local content
        content=$(git show HEAD:"$file" 2>/dev/null || cat "$file" 2>/dev/null || true)
        
        if echo "$content" | grep -q 'console\.log'; then
          issues+=("$file: Debug console.log statements found")
        fi
        
        if echo "$content" | grep -qE '\/\/\s*TODO|\/\/\s*FIXME|\/\/\s*HACK'; then
          issues+=("$file: TODO/FIXME/HACK comments (consider resolving)")
        fi
        ;;
    esac
  done <<< "$files"
  
  if [[ ${#issues[@]} -gt 0 ]]; then
    echo ""
    echo "## Quality Notes"
    for issue in "${issues[@]}"; do
      echo "- ⚠️ $issue"
    done
    return 0  # Quality issues are warnings, not blockers
  else
    echo ""
    echo "## Quality Check"
    echo "- ✅ No obvious quality issues"
    return 0
  fi
}

check_documentation() {
  local files="$1"
  local issues=()
  
  # Check if complex logic changes have doc updates
  local has_logic=false
  local has_doc_update=false
  
  while IFS= read -r file; do
    [[ -z "$file" ]] && continue
    
    case "$file" in
      *.py|*.js|*.ts|*.go|*.rs|*.java|*.rb)
        # Check if function signatures changed
        if git diff HEAD -- "$file" | grep -qE '^[+-].*(def |function |func |async def )'; then
          has_logic=true
        fi
        ;;
      *.md|*.rst|*.txt)
        has_doc_update=true
        ;;
    esac
  done <<< "$files"
  
  if [[ "$has_logic" == "true" && "$has_doc_update" == "false" ]]; then
    echo ""
    echo "## Documentation"
    echo "- ⚠️ Logic changes detected but no documentation updates (consider if docs need updating)"
  else
    echo ""
    echo "## Documentation"
    echo "- ✅ Documentation status acceptable"
  fi
}

# ========== Main ==========

main() {
    local changed_files
    changed_files=$(review_pathspec_args | sort -u || true)
  
  if [[ -z "$changed_files" ]]; then
    echo "No changes detected to review."
    exit 0
  fi
  
  echo "# Opencode Review Report"
  echo ""
  echo "Reviewing files:"
  echo "$changed_files" | sed 's/^/- /'
  echo ""
  
  # Run checks
  local has_blocking=false
  
  # Syntax check
  if ! check_syntax "$changed_files"; then
    has_blocking=true
  fi
  
  # Security check
  if ! check_security_redflags "$changed_files"; then
    has_blocking=true
  fi
  
  # Quality check (non-blocking)
  check_basic_quality "$changed_files"
  
  # Documentation check (non-blocking)
  check_documentation "$changed_files"
  
  echo ""
  echo "---"
  echo ""
  
  if [[ "$has_blocking" == "true" ]]; then
    echo "## Verdict: ❌ FAILED"
    echo ""
    echo "Blocking issues found. Please fix before proceeding."
    exit 1
  else
    echo "## Verdict: ✅ PASSED"
    echo ""
    echo "No blocking issues found. Review non-blocking suggestions above."
    echo ""
    echo "Note: This is a lightweight automated review. For complex changes,"
    echo "      Codex review provides deeper analysis."
    exit 0
  fi
}

main "$@"
