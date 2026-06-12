#!/bin/bash
cd /Users/loyuruan/.hermes

# Run notify-review, capture output
raw=$(/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python -m skills.rainevo.wiki_manager notify-review --days 14 --limit 20 2>&1)

# If command failed, output nothing (silent)
if [[ $? -ne 0 ]]; then
  exit 0
fi

# Check total_stale from JSON; if 0, output nothing (silent = no notification)
total_stale=$(echo "$raw" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    print(d.get('total_stale', 0))
except:
    print(0)
" 2>/dev/null)

if [[ "$total_stale" == "0" ]]; then
  exit 0
fi

# Has stale pages — format human-readable summary
echo "$raw" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
except:
    sys.exit(0)

days = d.get('days_threshold', 14)
total = d.get('total_stale', 0)
print(f'📋 Wiki 待审提醒（>{days}天未审）共 {total} 篇')
print()

for domain_name, dom in d.get('domains', {}).items():
    stale = dom.get('top_stale', [])
    if not stale:
        continue
    print(f'【{domain_name}】')
    for item in stale[:10]:
        title = item.get('title', '?')
        days_old = item.get('days_since_review', '?')
        print(f'  • {title}（{days_old} 天未审）')
    print()
" 2>/dev/null
