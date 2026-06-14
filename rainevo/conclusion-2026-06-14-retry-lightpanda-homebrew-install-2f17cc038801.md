---
type: note
title: 'rainevo: conclusion:2026-06-14:retry-lightpanda-homebrew-install'
user_id: shared
auto_link: true
created_at: '2026-06-14T04:07:36.480590+00:00'
source_file: pending_fusion_write.jsonl
source_type: conclusion
metadata_json: >-
  {"created_at": "2026-06-14T04:07:36.480590+00:00", "routing_tags": {"domain":
  "infra", "is_core": true, "route": "skip", "route_reason": "low_fitness",
  "topic": ["rainevo", "auto_crystallize"], "type": "conclusion"},
  "source_file": "pending_fusion_write.jsonl", "source_memory_id":
  "conclusion:2026-06-14:retry-lightpanda-homebrew-install", "source_type":
  "conclusion", "user_id": "shared"}
source_memory_id: 'conclusion:2026-06-14:retry-lightpanda-homebrew-install'
ingested_via: put_page
ingested_at: '2026-06-14T04:07:37.343Z'
source_kind: put_page
tags:
  - auto-crystallize
  - conclusion
  - fusion
  - infra
  - rainevo
---

# 任务经验结晶：retry Lightpanda Homebrew install（2026-06-14）
- [infra] Retried installing lightpanda-io/browser/lightpanda after removing cached failed downloads and confirming tap origin/main is current
- [infra] install still fails because formula sha256 8f60a5ccaaaa4804a146711a8453ea542576922e1293bb61657259b18677db32 does not match downloaded GitHub nightly asset b353e99635a34ec45d3f594be2ed9903d9a0c976ac652d6ce827ecd3f59a68a7
- [infra] formula is binary-only nightly with no source-build fallback in the tap
- [infra] did not bypass checksum or patch formula locally, so Lightpanda remains not installed and scripts/lightpanda_fetch.py will use urllib fallback until upstream tap updates.
