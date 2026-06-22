#!/usr/bin/env bash
# Wrapper for job 983573625640 (爬虫-preprocess-batch-兜底)
# delegates to the real script under skills/ tree.
#
# scheduler resolves non-absolute script paths relative to HERMES_HOME/scripts/.
# The real script lives under HERMES_HOME/skills/ (not scripts/), so we need
# this wrapper in the scripts/ tree to bridge the path.
set -euo pipefail
exec /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_preprocess_batch.sh "$@"
