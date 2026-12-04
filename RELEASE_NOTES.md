# Release Notes — `v1.0.0-rc.1`

> **Important:** **Live YouTube access is disabled** (`YT_INTEL_LIVE_YOUTUBE_ENABLED=false`, `YT_INTEL_PLAYLIST_WRITES_ENABLED=false`) until written `POL-01`–`POL-08` determinations arrive. Promote to `v1.0.0` only after written clearance is recorded in [`docs/policy/gate_status.md`](docs/policy/gate_status.md).

## Features by Functional Requirement
- **FR-1 (`similar_videos`):** Canonical seed resolution (`seed.metadata` labelled untrusted) and bounded `POOL=50` TF-IDF/metadata video discovery and ranking (`Precision@K`/`NDCG@K` synthetic evaluation & P95 benchmark passing).
- **FR-2 (`similar_channels`):** Exact channel ID/handle parsing and bounded ranked channel discovery.
- **FR-3 (`recommendations`):** Account-scoped recommendation service and tool handler over authorized account signals (`tests/integration/test_recommendations_flow.py` passing).
- **FR-4 (`engagement_analysis`):** Descriptive UTC-window metrics and duration bands over authorized account signals (`tests/integration/test_engagement_flow.py`, `tests/e2e/test_engagement_tool.py` passing).
- **FR-5 (`propose_playlist`, `confirm_execute_playlist`, `operation_status` & `video-to-playlist` skill):** Deterministic constraints, immutable SHA-256 proposal snapshots, hashed single-use 5-min MRTR approvals, idempotent executor & write reconciliation, `FixtureWritePlaylistProvider`, `sanitize_untrusted()`, `Capability.PLAYLIST_WRITE` gating, packaged `SKILL.md`, and Demos A–G e2e tests passing offline.

## Security Posture, Retention & Privacy
- **Authentication & Isolation:** Supabase JWKS (`ES256`/`RS256`), strict Origin allow-list, HTTPS enforcement in `prod`, principal-scoped SQLite/WAL & cache, AES-256-GCM encrypted Google grants with refresh-token rotation, HTTP hardening headers, and 1 MiB body size limit.
- **Retention & Startup Recovery (`DATA-22`–`26`, `OPS-01`–`12`):** `RetentionRunner` (`5m`/`24h`/`7d`/`30d` windows with DB lock row), `RecoveryScan` startup reclassification of interrupted writes without calling YouTube, unauthenticated `/healthz` and `/readyz` endpoints, `yt_intel.ops` CLI (`backup`, `integrity-check`, `quota-status`), [`docs/ops/runbook.md`](docs/ops/runbook.md), [`docs/data_inventory.md`](docs/data_inventory.md), and `render.yaml` (`/var/data`, `/healthz`).
- **External Content:** Disconnecting or deleting local data leaves playlists already created on YouTube in the user's YouTube account.

## Known Limitations & Quota Implications
- Shared daily caps: `2,000` common units (`50 + 50N` per playlist) and `20` `search.list` calls/day; account signal caps (`1,000` likes, `500` subscriptions, `200` playlists).
- Watch history is not available via YouTube Data API v3; metadata similarity does not assess factual quality.

## Gate Status & Verification Summary
- **Policy Gates:** All `POL-01`–`POL-08` gates remain `closed` (`YT_INTEL_LIVE_YOUTUBE_ENABLED=false`, `YT_INTEL_PLAYLIST_WRITES_ENABLED=false`; see [`docs/policy/gate_status.md`](docs/policy/gate_status.md)).
- **RTM Status:** `validate_traceability.py --strict` passes with `0` structural errors (`246` `Verified` offline, `16` `Implemented` pending manual Claude Desktop / live Render execution, `8` `Under Review` for `POL-01`–`08`). See [`docs/release/rtm_signoff.md`](docs/release/rtm_signoff.md) and [`docs/release/rtm_gap_report.md`](docs/release/rtm_gap_report.md).
- **Remaining External / Manual Steps:** Live Render deployment verification, manual Claude Desktop client skill evaluation ([`docs/skill_eval.md`](docs/skill_eval.md)), final release tagging, and written `POL-01`–`POL-08` determinations. See [`docs/release/evidence.md`](docs/release/evidence.md).
