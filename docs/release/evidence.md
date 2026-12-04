# Release Evidence Pack (`v1.0.0-rc.1`)

## Evidence Index

| Area | Artifact / Evidence | Status |
|---|---|---|
| Product & Release | [README](../../README.md) · [Release Notes](../../RELEASE_NOTES.md) · [Docs Index](../index.md) | Updated for Phase 7 RC |
| Policy & Gates | [Gate Status](../policy/gate_status.md) · [Evidence Requests](../policy/evidence_requests.md) · [Write Gating](../policy/write_gating.md) | All `POL-01`–`08` closed (`YT_INTEL_LIVE_YOUTUBE_ENABLED=false`, `YT_INTEL_PLAYLIST_WRITES_ENABLED=false`) |
| Governance & Change Control | [Governance Audit (`DEV-AI-01`–`30`)](../governance/audit.md) · [Change Control Log](../change_control/log.md) | Audited (`CR-01`–`12`) |
| Stage Reviews | [Phase 1](../stage_reviews/phase1_review.md) · [Phase 2](../stage_reviews/phase2_review.md) · [Phase 3](../stage_reviews/phase3_review.md) · [Phase 6](../stage_reviews/phase6_review.md) · [Phase 7](../stage_reviews/phase7_review.md) · [Consolidated](../stage_reviews/consolidated_review.md) | Updated for Phase 7 RC |
| Demos & Acceptance | [Demo A–G e2e tests](../../tests/e2e/test_demo_inventory.py) · [MCP E2E Runbook](mcp_e2e_runbook.md) · [Ranking Eval](ranking_eval.md) | Demos A–G & synthetic ranking eval passing offline |
| Skill & Trace Eval | [Skill Eval](../skill_eval.md) · [Playlist Workflow](../tools/playlist_workflow.md) | Scripted traces passing; manual Claude Desktop pass pending |
| RTM Sign-Off | [RTM Sign-Off](rtm_signoff.md) · [RTM Gap Report](rtm_gap_report.md) · [RTM CSV](../rtm/requirements_rtm.csv) | `--strict` passing (`246` `Verified`, `16` `Implemented`, `8` `Under Review`) |
| Ops, Retention & Security | [Ops Runbook](../ops/runbook.md) · [Data Inventory](../data_inventory.md) · [Infra Prerequisites](../ops/infra_prerequisites.md) · [Render Secrets & HTTPS](../ops/render_secrets_and_https.md) · [Final Security Review](../security/final_review.md) | Retention, recovery, `/healthz`, `/readyz`, `render.yaml` verified offline; live Render deploy pending |

## Running Verification Locally

```bash
scripts/local_check.sh
uv run python scripts/validate_skill.py
uv run python scripts/check_docs.py
uv run python scripts/validate_traceability.py --strict
uv run python scripts/policy_status.py
uv run pytest -q
```
