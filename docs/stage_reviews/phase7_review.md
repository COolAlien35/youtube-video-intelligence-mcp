# Phase 7 stage review · Hardening, demos & release

**Gate decision: ready for release-candidate sign-off (`v1.0.0-rc.1`) in offline fixture mode.** All Phase 7 code, tests, Demos A–G, ranking evaluation, security hardening, retention/recovery runtime, operations runbooks, and strict RTM checks are implemented and passing offline. Live YouTube APIs remain disabled (`YT_INTEL_LIVE_YOUTUBE_ENABLED=false`, `YT_INTEL_PLAYLIST_WRITES_ENABLED=false`), and external/manual items (live Render deployment, manual Claude Desktop skill verification, and written `POL-01`–`POL-08` determinations) remain explicitly gated.

| Owner | Deliverable & Status | Remaining External / Manual Gate |
|---|---|---|
| A | `RetentionRunner` (`5m`/`24h`/`7d`/`30d`), `RecoveryScan`, `/healthz` & `/readyz`, `yt_intel.ops` CLI, `render.yaml` (`/var/data`, `/healthz`), [`docs/ops/runbook.md`](../ops/runbook.md), [`docs/data_inventory.md`](../data_inventory.md) | Live Render Singapore deployment & persistent disk verification |
| B | `ProposalRepo.expire_due`, `delete_data`, [Phase 7 Security Review](../security/final_review.md), MCP protocol e2e | Final release tag (`v1.0.0-rc.1`) after PR merges |
| C | Demos A–G e2e tests (`#148`), `Precision@K`/`NDCG@K` ranking eval, `validate_traceability.py --strict`, [`rtm_gap_report.md`](../release/rtm_gap_report.md) | Final team sign-off |
| D | `scripts/check_docs.py`, `scripts/policy_status.py`, `docs/change_control/`, `docs/policy/evidence_requests.md`, `docs/governance/audit.md`, `README.md`, `RELEASE_NOTES.md`, [`docs/release/evidence.md`](../release/evidence.md), [`docs/release/rtm_signoff.md`](../release/rtm_signoff.md) | Manual Claude Desktop skill client pass ([`docs/skill_eval.md`](../skill_eval.md)) |

## Carry-overs & Risks

- All baseline interpretations (`CR-01`–`CR-12`) are recorded in [`docs/change_control/log.md`](../change_control/log.md).
- Live YouTube API access remains disabled (`YT_INTEL_LIVE_YOUTUBE_ENABLED=false`, `YT_INTEL_PLAYLIST_WRITES_ENABLED=false`) until written `POL-01`–`POL-08` determinations arrive.
