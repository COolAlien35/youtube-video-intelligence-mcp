# Operations Runbook

## Service Topology
- **Runtime:** Single Render Web Service in Singapore (`render.yaml`), Python `3.12`, FastAPI + Streamable HTTP MCP.
- **Storage:** SQLite in WAL mode at `/var/data/yt_intel.db` (`YT_INTEL_DATA_DIR=/var/data`).
- **Policy Gates:** `YT_INTEL_LIVE_YOUTUBE_ENABLED=false` and `YT_INTEL_PLAYLIST_WRITES_ENABLED=false` until written `POL-01`–`POL-08` determinations clear.

## Render Deployment Acceptance

1. In Render, sync `render.yaml` from the approved `main` revision. Review the Starter instance and persistent disk charges and enter the [required environment values](render_secrets_and_https.md) in the dashboard. Verify one instance, one worker, a disk mounted at `/var/data`, and all YouTube policy flags set to `false`. If the service already has a database, take a verified backup before changing its storage configuration.
2. Wait for the deploy to pass `/readyz`. Check public HTTPS `GET /healthz` and `GET /readyz` for HTTP `200` and `live_youtube: disabled`. From the running service shell, run `uv run --no-sync python -m yt_intel.ops integrity-check` and confirm `status: ok`, `integrity: ok`, and `journal_mode: wal`. Startup initializes SQLite on the attached disk. Render mounts that disk during runtime, so keep disk-dependent commands in the running service. [Render persistent disk documentation](https://render.com/docs/disks#disk-limitations-and-considerations)
3. From the service shell, run the following read-only query. Record the oldest completed retention run ID. Restart the service and rerun the query, integrity check, and HTTPS health checks. Confirm the same prior run ID is present after restart.

   ```sh
   uv run --no-sync python - <<'PY'
   import sqlite3

   with sqlite3.connect("file:/var/data/yt_intel.db?mode=ro", uri=True) as db:
       row = db.execute(
           "SELECT run_id FROM retention_runs WHERE status = 'completed' "
           "ORDER BY started_at, run_id LIMIT 1"
       ).fetchone()
   if row is None:
       raise SystemExit("No completed retention run found")
   print(row[0])
   PY
   ```

4. Record the Git SHA, Render deployment ID, mount path, health results, integrity and journal mode, and before/after run ID for `OPS-04`–`OPS-12` acceptance. Keep credentials and user data out of the evidence.

## Free Fixture Demo

1. Create a Free Supabase project in the specific Singapore region and select asymmetric JWT signing. Create a synthetic test user. Use the project issuer and public JWKS URL from the [Supabase acceptance instructions](render_secrets_and_https.md#4-supabase-oauth-client-acceptance).
2. In Render, choose **New → Blueprint**, connect this repository, and set the Blueprint Path to `render-demo.yaml`. Review that the plan is **Free** before applying. Set `YT_INTEL_SUPABASE_ISSUER` and `YT_INTEL_SUPABASE_JWKS_URL` from step 1. Set `YT_INTEL_ALLOWED_ORIGINS` to a JSON array of the exact HTTPS origins the demo client sends, or `[]` for a client that omits `Origin`. Render supplies the service URL automatically. [Render Blueprint setup](https://render.com/docs/infrastructure-as-code)
3. Verify HTTPS `/readyz` and an anonymous `/mcp` request returning `401`. Connect a test MCP client that can supply the synthetic user's Supabase access token. Call `similar_videos` with seed `SYNV_000000` and read `yt-intel://policy/status`. Keep the bearer token in the client and redact it from evidence. An OAuth-discovering client also needs the Supabase sign-in and consent UI described in the acceptance instructions.

The demo disables Google account linking and playlist writes, and uses synthetic catalog data. Render's free instance sleeps and can lose its ephemeral SQLite state on sleep, restart, or redeploy. The hosted demo can provide HTTPS and MCP authentication evidence. Persistent storage acceptance uses the paid Blueprint above. [Render free service limits](https://render.com/docs/free#free-web-services)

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
