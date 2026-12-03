# Runtime Configuration

All runtime settings are defined in `yt_intel.config.Settings` using `pydantic-settings` with the `YT_INTEL_` environment variable prefix. Local development reads `.env` if present.

## Variables

| Variable | Type | Default | Description | Who reads it |
|---|---|---|---|---|
| `YT_INTEL_ENVIRONMENT` | `"dev" \| "test" \| "prod"` | `"dev"` | Runtime environment mode | `server`, `config` |
| `YT_INTEL_HOST` | `str` | `"127.0.0.1"` | Bind host | `server` |
| `YT_INTEL_PORT` | `int` | `8000` | Bind port (1–65535) | `server` |
| `YT_INTEL_ALLOWED_ORIGINS` | `list[str]` | `["http://localhost:8000", "http://127.0.0.1:8000"]` | Exact-match Origin allow-list (TBC for Claude Desktop) | `server` |
| `YT_INTEL_LOG_LEVEL` | `str` | `"INFO"` | Logging level | `server`, `common` |
| `YT_INTEL_DATA_DIR` | `Path` | `./var` | Directory for persistent SQLite DB (`/var/data` in `prod`) | `storage` |
| `YT_INTEL_DATABASE_URL` | `str` | `sqlite:///<data_dir>/yt_intel.db` | SQLAlchemy DB URL (derived from `data_dir` if empty) | `storage` |
| `YT_INTEL_FIXTURES_DIR` | `Path \| None` | `None` | Directory containing synthetic fixtures | `provider` |
| `YT_INTEL_QUOTA_COMMON_DAILY_CAP` | `int` | `2000` | Daily common YouTube quota cap (SRS §6.1, 20% cap) | `quota` |
| `YT_INTEL_QUOTA_SEARCH_DAILY_CAP` | `int` | `20` | Daily `search.list` call cap (SRS §6.1) | `quota` |
| `YT_INTEL_MAX_CONCURRENT_WORKFLOWS_PER_PRINCIPAL` | `int` | `2` | Max active workflows per principal (ADR-09) | `storage` / workflow |
| `YT_INTEL_MAX_WORKFLOW_STARTS_PER_MINUTE` | `int` | `5` | Max workflow starts per minute per principal (ADR-09) | `storage` / workflow |
| `YT_INTEL_LIVE_YOUTUBE_ENABLED` | `bool` | `False` | Fail-closed live API gate (remains `False` until `POL-01`–`08` clear) | `provider`, `config` |
| `YT_INTEL_PLAYLIST_WRITES_ENABLED` | `bool` | `False` | Fail-closed live playlist write gate (`POL-04`/`05`/`07`/`08`) | `policy`, `operations` |
| `YT_INTEL_REQUIRE_HTTPS` | `bool` | `False` | Require HTTPS scheme and redirect URIs (`True` required in `prod`) | `server`, `config` |
| `YT_INTEL_TRUST_PROXY_HEADERS` | `bool` | `False` | Trust reverse-proxy `X-Forwarded-Proto` header on Render | `server` |
| `YT_INTEL_MAX_PLAYLIST_ITEMS` | `int` | `10` | Default item cap per playlist (`1`–`20`, bounds write cost) | `playlists`, `config` |
| `YT_INTEL_APPROVAL_TTL_SECONDS` | `int` | `300` | Single-use MRTR approval handle & proposal expiry window | `proposals`, `ops` |
| `YT_INTEL_RETENTION_INTERVAL_SECONDS` | `int` | `300` | Background retention cleanup interval (`>= 10` seconds) | `retention`, `server` |
| `YT_INTEL_RECOVERY_ON_START` | `bool` | `True` | Run `RecoveryScan` during FastAPI lifespan startup | `ops`, `server` |

## Startup Validation

`validate_settings(settings)` is called at startup and fails fast if:
- `port` is outside `1..65535`
- Any quota or concurrency/rate cap is `<= 0`
- `environment == "prod"` and `data_dir` is relative (must be absolute, e.g. `/var/data`)
- Any entry in `allowed_origins` contains a wildcard (`*`) or is not a valid `http`/`https` origin
- `live_youtube_enabled` is `True` (prohibited in Phase 2)
