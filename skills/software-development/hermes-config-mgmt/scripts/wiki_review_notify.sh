#!/bin/bash
cd /Users/loyuruan/.hermes
/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python -m skills.rainevo.wiki_manager notify-review --days 14 --limit 20 2>&1 || echo "No pending reviews"
