# Data Inventory & Retention Schedule

| Table | Data Category | Retention Window & Rule |
|---|---|---|
| `principals` | Principal identity keys (`issuer + subject`) | Retained while active; purged on `delete_data` |
| `google_grants` | AES-GCM encrypted Google OAuth grants | Active until revoked/disconnected; non-active purged after `7` days |
| `daily_quotas` | Aggregate Pacific-day quota counters (no PII) | Retained for daily quota accounting |
| `quota_reservations` | In-flight quota reservation ledger | Released/committed per workflow |
| `workflow_limits` | Per-principal rate/concurrency counters | Ephemeral window counters |
| `cache_entries` | Cached YouTube API metadata & derived results | Purged at `30`-day ceiling from `fetched_at` |
| `proposals` | Playlist proposal snapshots (`5`-min expiry) | Expired at `5` min; terminal rows purged after `24` h |
| `proposal_items` | Ordered video items for a proposal | Cascades on `proposals` deletion (`24` h terminal purge) |
| `approvals` | Hashed single-use MRTR approval handles (`5`-min TTL) | Purged `5` min after expiry; cascades on `proposals` deletion |
| `operations` | Playlist write execution ledger | Non-terminal > `24` h marked `FAILED`; terminal purged after `24` h |
| `operation_items` | Per-item external write & reconciliation journal | Cascades on `operations` deletion (`24` h terminal purge) |
| `deletion_requests` | Principal data-deletion requests (`7`-day SLA) | Completed immediately on `delete_data`; `7`-day backstop job |
| `policy_compliance_ledger` | Append-only policy gate & consent audit trail | Retained for compliance auditability |
| `retention_runs` | DB lock & execution timestamps for retention passes | Non-sensitive operational metadata |
