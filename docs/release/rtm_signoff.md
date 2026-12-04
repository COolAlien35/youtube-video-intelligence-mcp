# RTM Sign-Off (`v1.0.0-rc.1`)

- **RTM Source:** [`docs/rtm/requirements_rtm.csv`](../rtm/requirements_rtm.csv) (`270` total rows: `246` `Verified` offline, `16` `Implemented` pending external/manual execution, `8` `Under Review` for `POL-01`–`POL-08`).
- **Validator:** `uv run python scripts/validate_traceability.py --strict` (`0` structural errors).
- **Gap Report:** [`docs/release/rtm_gap_report.md`](rtm_gap_report.md) (generated via `python -m scripts.report_traceability_gaps`).
- **Status:** **Offline verification complete (`v1.0.0-rc.1`); external/manual sign-offs and `POL-01`–`POL-08` clearance remain open.**

## Sign-Off Table

| Role | Owner | Scope Reviewed | Sign-Off | Date |
|---|---|---|---|---|
| RTM & Verification | Person C | `--strict` validation, Demos A–G (`#148`), `Precision@K`/`NDCG@K` ranking eval | Offline verified; final sign-off pending | 2026-12-04 |
| Process & Docs | Person D | Governance (`DEV-AI-01`–`30`), change-control (`CR-01`–`12`), release evidence & runbooks | Prepared (`check_docs.py` passes) | 2026-12-04 |
| Security & Auth | Person B | `SEC-*`, `IF-*`, [Phase 7 Security Review](../security/final_review.md), release tag pending | RC security review signed off | 2026-12-04 |
| Ops & Retention | Person A | `DATA-22`–`26`, `OPS-01`–`12`, `RetentionRunner`, `RecoveryScan`, `/healthz`, `/readyz`, `render.yaml` | Offline verified; live Render deploy pending | 2026-12-04 |
