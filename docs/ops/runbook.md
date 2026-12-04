# Operations Runbook

## Service Topology
- **Runtime:** Single Render Web Service in Singapore (`render.yaml`), Python `3.12`, FastAPI + Streamable HTTP MCP.
- **Storage:** SQLite in WAL mode at `/var/data/yt_intel.db` (`YT_INTEL_DATA_DIR=/var/data`).
- **Policy Gates:** `YT_INTEL_LIVE_YOUTUBE_ENABLED=false` and `YT_INTEL_PLAYLIST_WRITES_ENABLED=false` until written `POL-01`–`POL-08` determinations clear.

## Health & Readiness Endpoints
- `GET /healthz` (unauthenticated): Liveness check returning `{"status": "ok", "live_youtube": "disabled"}`.
- `GET /readyz` (unauthenticated): Verifies SQLite reachability, `WAL` journal mode, required tables, valid config, recent retention run, and zero overdue deletions. Returns `200 {"status": "ok", "live_youtube": "disabled"}` or `503 {"status": "degraded", "live_youtube": "disabled"}` (failure reasons are written to server logs only).

## Startup Recovery (`RecoveryScan`)
On every startup (`YT_INTEL_RECOVERY_ON_START=true`), `yt_intel.ops.RecoveryScan.run()`:
1. Reclassifies interrupted `INSERTING` items to `UNCERTAIN` and `CREATING` operations to `OUTCOME_UNCERTAIN`.
2. Expires due proposals (`ProposalRepo.expire_due`).
3. **Never calls YouTube** during startup recovery.

## Retention Cleanup (`RetentionRunner`)
- Background loop runs every `YT_INTEL_RETENTION_INTERVAL_SECONDS` (default `300`), guarded by a row lock in `retention_runs` so passes never overlap.
- Manual one-shot execution:
  ```bash
  uv run python -m yt_intel.retention run-once
  ```

## Operational CLI (`yt_intel.ops`)
```bash
# Check SQLite integrity and WAL mode
uv run python -m yt_intel.ops integrity-check

# Check Pacific-day quota consumption vs caps
uv run python -m yt_intel.ops quota-status

# Create an online SQLite backup
uv run python -m yt_intel.ops backup /var/data/backups/yt_intel-backup.db
```
