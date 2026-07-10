#!/bin/bash
cd /Users/loyuruan/.hermes
/usr/bin/python3 -m skills.rainevo.wiki_manager notify-review --days 14 --limit 20 2>&1 || echo "No pending reviews"
