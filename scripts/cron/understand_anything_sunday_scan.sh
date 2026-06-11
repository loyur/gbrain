#!/usr/bin/env bash
# understand_anything_sunday_scan.sh — report repos that may need UA graphs.
# This script does not run /understand; it only writes a candidate list.

set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
DEST="$WORKSPACE/reports/agent_artifacts/$(date +%F)"
OUT="$DEST/understand-anything-suggestions.md"
TS="$(date '+%F %T %Z')"

mkdir -p "$DEST"

graph_status_for_repo() {
  local repo_path="$1"
  local graph="$repo_path/.understand-anything/knowledge-graph.json"
  local meta="$repo_path/.understand-anything/meta.json"

  if [[ ! -f "$graph" ]]; then
    echo "- $repo_path (无图)"
    return
  fi

  local age_days
  local mtime
  mtime="$(stat -f %m "$graph" 2>/dev/null || stat -c %Y "$graph" 2>/dev/null || echo 0)"
  if [[ "$mtime" =~ ^[0-9]+$ && "$mtime" -gt 0 ]]; then
    age_days=$(( ( $(date +%s) - mtime ) / 86400 ))
  else
    age_days="?"
  fi

  local last_commit current_commit
  last_commit="$(jq -r '.gitCommitHash // .commit // "?"' "$meta" 2>/dev/null || echo "?")"
  current_commit="$(git -C "$repo_path" rev-parse HEAD 2>/dev/null || echo "?")"

  if [[ "$last_commit" != "?" && "$current_commit" != "?" && "$last_commit" != "$current_commit" ]]; then
    echo "- $repo_path (图过期: last=${last_commit:0:8}, now=${current_commit:0:8})"
  elif [[ "$age_days" != "?" && "$age_days" -gt 30 ]]; then
    echo "- $repo_path (图超过 ${age_days} 天未刷新)"
  fi
}

{
  echo "# Understand-Anything 待理解仓库清单 — $TS"
  echo ""
  echo "本扫描不自动跑 /understand，只给候选清单。"
  echo ""
  echo "## Hermes home"
  graph_status_for_repo "$WORKSPACE" || true
  echo ""
  echo "## 开发目录"

  for repo_root in "$HOME/Documents/projects" "$HOME/Code" "$HOME/Projects"; do
    [[ -d "$repo_root" ]] || continue
    find "$repo_root" -maxdepth 3 -name ".git" -type d 2>/dev/null | while IFS= read -r gitdir; do
      repo_path="$(dirname "$gitdir")"
      graph_status_for_repo "$repo_path" || true
    done
  done

  echo ""
  echo "## 注意"
  echo "- 大型仓库建图成本高，请人工挑选优先级。"
  echo '- `.understand-anything/` 是运行态产物，不应提交。'
} > "$OUT"

echo "suggestions saved to: $OUT"
