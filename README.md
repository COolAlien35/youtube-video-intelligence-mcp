# YouTube Video Intelligence MCP

A multi-tenant, authenticated Model Context Protocol (MCP) server that discovers related YouTube videos and channels, summarizes authorized account engagement, generates personalized recommendations, and creates constrained, user-approved playlists using official YouTube Data API v3 semantics and deterministic synthetic fixtures.

> **Live YouTube access is disabled** (`YT_INTEL_LIVE_YOUTUBE_ENABLED=false`, `YT_INTEL_PLAYLIST_WRITES_ENABLED=false`) until written `POL-01`–`POL-08` determinations arrive. See [`docs/policy/gate_status.md`](docs/policy/gate_status.md) and [`docs/policy/evidence_requests.md`](docs/policy/evidence_requests.md).

---

## Table of Contents

- [What It Is (and Is Not)](#what-it-is-and-is-not)
- [System Architecture](#system-architecture)
- [Key Features](#key-features)
- [MCP Tool Catalog](#mcp-tool-catalog)
- [HTTP Endpoints](#http-endpoints)
- [Playlist Proposal & Write State Machine](#playlist-proposal--write-state-machine)
- [Two-Step MRTR Confirmation Flow](#two-step-mrtr-confirmation-flow)
- [Quotas, Caps & Retention Windows](#quotas-caps--retention-windows)
- [Configuration (`YT_INTEL_*`)](#configuration-yt_intel_)
- [Repository Layout](#repository-layout)
- [Quickstart & Verification](#quickstart--verification)
- [Running Demos (E2E & Live Server)](#running-demos-e2e--live-server)
- [Playlist Skill (`video-to-playlist`)](#playlist-skill-video-to-playlist)
- [Documentation & Contributing](#documentation--contributing)

---

## What It Is (and Is Not)

- **Is:** A multi-tenant Streamable HTTP MCP server (`mcp==2.3.0`, FastAPI, SQLite in WAL mode) with JWT Bearer authentication, `Origin` allowlist enforcement, principal-scoped SQLite storage and caching, atomic Pacific-day quota preflight, AES-GCM encrypted Google OAuth grants, deterministic BM25-style/cosine metadata ranking, and human-in-the-loop playlist creation.
- **Is not:** A web scraper, an unauthenticated proxy, a transcript fabricator, or a watch-history reader (YouTube Data API v3 does not expose watch history). Metadata similarity measures title, description, and tag overlap—not factual quality or accuracy.

---

## System Architecture

```mermaid
flowchart LR
    Client["MCP Client / Browser"] -->|HTTP + Bearer JWT + Origin| Edge
    subgraph Edge["FastAPI Security Middleware"]
        ReqID["RequestIDMiddleware"] --> Origin["OriginMiddleware"] --> Auth["AuthMiddleware"]
    end

    Auth -->|/mcp| MCP["MCPServer (Streamable HTTP)"]
    Auth -->|/oauth/google/*| OAuth["Google OAuth PKCE Routes"]
    ReqID -->|/health| Health["Health Check"]

    MCP --> Tools["10 Registered MCP Tools"]
    Tools --> Discovery["Discovery & Ranking Services"]
    Tools --> Account["Recommendations & Engagement"]
    Tools --> Playlist["Proposal & MRTR Confirm Services"]
    Tools --> Privacy["Disconnect & Delete Data"]

    Discovery --> Quota["QuotaPlanner + PrincipalLimiter"]
    Account --> Quota
    Playlist --> Quota

    Playlist --> Proposals["ProposalRepo (5-min SHA-256 Snapshots)"]
    Playlist --> Ops["OperationRepo + Reconciler + Executor"]

    Quota --> DB[("SQLite (WAL Mode)\nPrincipal-Scoped Tables")]
    Proposals --> DB
    Ops --> DB
    OAuth --> DB

    Discovery --> Providers["Fixture / Gated YouTube Providers"]
    Account --> Providers
    Ops --> Providers
```

---

## Key Features

- **Deterministic Content Discovery & Ranking:**
  - `similar_videos` and `similar_channels` resolve seeds (`watch?v=`, `youtu.be/`, `@handle`, `/channel/UC...`, or IDs) and rank candidates using weighted field cosine similarity with proportional weight redistribution and explainable top-term factors.
  - Seed metadata is returned inside an explicit untrusted wrapper (`seed.metadata`) with bidi/control character sanitization.
- **Authorized Account Analytics & Recommendations:**
  - `engagement_analysis` computes descriptive UTC-window metrics and duration-band distributions across liked videos, subscriptions, and playlists.
  - `recommendations` builds a user interest profile from linked account signals, excludes already-liked videos via canonical deduplication, and skips upstream search when signals are insufficient.
- **Zero-Write Proposals & MRTR Approval:**
  - `propose_playlist` applies deterministic server-side constraints (`max_total_seconds`, `max_video_seconds`, `language`, `max_items`, `privacy="private"` default), computes the `50 + 50N` unit cost estimate, and stores an immutable SHA-256 snapshot digest with **zero writes**.
  - `confirm_execute_playlist` enforces two-step confirmation: Round 1 issues a single-use, 5-minute approval handle bound to `(principal, google_sub, channel_id, digest)`; Round 2 requires `decision="approve"` and that exact handle. Editing any proposal field supersedes the draft and invalidates prior handles.
- **Write-Before-Call Journaling & Reconciliation:**
  - Every `playlists.insert` and `playlistItems.insert` is journaled (`INSERTING`) in SQLite before calling the upstream provider. Ambiguous/uncertain outcomes transition to `OUTCOME_UNCERTAIN` / `PARTIALLY_COMPLETED` and must reconcile against YouTube state before any resume—writes are never blindly retried.
- **Multi-Tenant Security & Fail-Closed Gates:**
  - Every database query runs through `ScopedSession(session, principal)` enforcing principal isolation.
  - OAuth tokens are encrypted at rest with versioned `KeyRing` keys; prompt-injection strings in video/channel metadata are sanitized and cannot forge approvals or trigger writes.
  - Live YouTube calls remain blocked by default behind `POL-01`–`POL-08` policy gates.

---

## MCP Tool Catalog

| Tool | Purpose | Auth / Scope | Quota / Writes |
|---|---|---|---|
| `similar_videos` | Seed resolution (`seed.metadata`, untrusted) & bounded ranked video discovery | MCP Bearer | Read quota / None |
| `similar_channels` | Exact channel ref parsing & ranked similar channels | MCP Bearer | Read quota / None |
| `recommendations` | Personalized video recommendations from linked account signals | MCP Bearer + Google Read | Read quota / None |
| `engagement_analysis` | Descriptive UTC-window metrics & duration bands over account signals | MCP Bearer + Google Read | Read quota / None |
| `propose_playlist` | Constraint-filtered preview (`50 + 50N` estimate) + immutable SHA-256 digest | MCP Bearer + Google Read | None (local draft only) |
| `confirm_execute_playlist` | Round 1: issue 5-min single-use handle; Round 2: execute or reject | MCP Bearer + Google Write | `50 + 50N` / Writes playlist |
| `operation_status` | Principal-scoped execution progress & per-item reconciliation status | MCP Bearer | None |
| `disconnect_google` (`disconnect`) | Revoke Google grant, delete local grant, purge account cache | MCP Bearer | Revokes/unlinks local grant |
| `delete_data` | Principal-scoped local data deletion (`confirm=true` required) | MCP Bearer | Deletes all local principal data |

### MCP Resources

| Resource URI | MIME Type | Purpose |
|---|---|---|
| `yt-intel://policy/status` | `application/json` | Live YouTube read/write policy-gate status (`live_youtube_enabled`, `playlist_writes_enabled`, `mode`) |
| `yt-intel://quota/limits` | `application/json` | Configured daily quota caps, account signal bounds, and approval TTL |
| `yt-intel://skills/video-to-playlist` | `text/markdown` | Packaged `video-to-playlist` Agent Skill workflow specification |

---

## HTTP Endpoints

| Method & Path | Auth Required | Purpose |
|---|---|---|
| `GET /health` | No | Non-sensitive liveness check (`{"status": "ok", "version": "0.1.0"}`) |
| `GET /.well-known/oauth-protected-resource` | No | OAuth protected resource metadata for MCP clients |
| `GET /oauth/google/start` | Bearer JWT | Initiates Google OAuth 2.0 + PKCE flow (`302` redirect) |
| `GET /oauth/google/callback` | State-bound PKCE | Completes Google OAuth link and stores encrypted grant |
| `POST /mcp` (and `/mcp` Streamable HTTP) | Bearer JWT + `Origin` | Streamable HTTP MCP transport (`401` if unauth, `403` on disallowed `Origin`) |

---

## Playlist Proposal & Write State Machine

```mermaid
stateDiagram-v2
    [*] --> PROPOSED: propose_playlist
    PROPOSED --> APPROVED: confirm (Round 1 handle)
    PROPOSED --> REJECTED: confirm (reject)
    PROPOSED --> SUPERSEDED: edit()
    PROPOSED --> EXPIRED: 5 min TTL

    APPROVED --> CREATING: confirm (Round 2 approve)
    APPROVED --> REJECTED: confirm (reject)
    APPROVED --> SUPERSEDED: edit()
    APPROVED --> EXPIRED: 5 min TTL

    CREATING --> COMPLETED: all items inserted
    CREATING --> PARTIALLY_COMPLETED: item fault after partial writes
    CREATING --> OUTCOME_UNCERTAIN: timeout / ambiguous response
    CREATING --> FAILED: non-recoverable error before writes

    PARTIALLY_COMPLETED --> RECONCILIATION: reconcile()
    OUTCOME_UNCERTAIN --> RECONCILIATION: reconcile()
    RECONCILIATION --> CREATING: safe resume
    RECONCILIATION --> COMPLETED
    RECONCILIATION --> PARTIALLY_COMPLETED
    RECONCILIATION --> FAILED
```

Terminal states (`COMPLETED`, `FAILED`, `EXPIRED`, `REJECTED`, `SUPERSEDED`) cannot be resumed; only a new draft can proceed.

---

## Two-Step MRTR Confirmation Flow

```mermaid
sequenceDiagram
    actor User
    participant Client as MCP Client
    participant Server as YT Intel MCP
    participant DB as SQLite (Proposals & Ops)
    participant YT as Write Provider

    User->>Client: "Create playlist on optics"
    Client->>Server: propose_playlist(topic, constraints)
    Server->>DB: Save immutable snapshot + SHA-256 digest
    Server-->>Client: Preview (videos, warnings, 50+50N quota) [0 writes]
    Client-->>User: Show preview & ask confirmation

    User->>Client: Approve preview
    Client->>Server: confirm_execute_playlist(proposal_id) [Round 1]
    Server->>DB: Issue single-use 5-min handle (APPROVED)
    Server-->>Client: approval_handle + digest summary [0 writes]

    Client->>Server: confirm_execute_playlist(proposal_id, "approve", handle) [Round 2]
    Server->>DB: Consume handle atomically + reserve quota
    Server->>DB: Journal INSERTING before each API call
    Server->>YT: playlists.insert + playlistItems.insert
    YT-->>Server: Playlist & item IDs (or fault -> RECONCILIATION)
    Server-->>Client: OperationStatusOut (operation_id, items, units)
```

---

## Quotas, Caps & Retention Windows

### Quota & Account Limits

| Limit | Default | Scope | Notes |
|---|---|---|---|
| Daily common quota | `2,000` units | Shared | Resets on Pacific Time day (`YT_INTEL_QUOTA_COMMON_DAILY_CAP`) |
| Daily `search.list` calls | `20` calls | Shared | `YT_INTEL_QUOTA_SEARCH_DAILY_CAP` |
| Playlist write cost | `50 + 50N` units | Per workflow | Preflight rejected before any upstream call if over budget |
| Concurrent workflows | `2` | Per principal | `YT_INTEL_MAX_CONCURRENT_WORKFLOWS_PER_PRINCIPAL` |
| Workflow start rate | `5` / min | Per principal | `YT_INTEL_MAX_WORKFLOW_STARTS_PER_MINUTE` |
| Account signal caps | `1,000` likes / `500` subs / `200` playlists | Per account | `500` items per playlist; `5` playlists fetched per run |

### Retention Windows

| Window | Data Category | Rule |
|---|---|---|
| `5` minutes | Unexecuted proposals, approval handles, OAuth PKCE state | Expire / purge (`YT_INTEL_APPROVAL_TTL_SECONDS=300`) |
| `24` hours | Terminal proposals and terminal operations | Purge |
| `7` days | Data deletion requests & consent revocations | Immediate purge on `delete_data`; 7-day job backstop |
| `30` days | Cached YouTube API entries & derived fields | Purge at 30-day ceiling from `fetched_at` |

---

## Configuration (`YT_INTEL_*`)

All settings are loaded from environment variables prefixed with `YT_INTEL_` (see [`src/yt_intel/config/settings.py`](src/yt_intel/config/settings.py) and [`.env.example`](.env.example)):

| Variable | Default | Description |
|---|---|---|
| `YT_INTEL_ENVIRONMENT` | `"dev"` | Runtime mode (`dev`, `test`, `prod`) |
| `YT_INTEL_HOST` / `YT_INTEL_PORT` | `127.0.0.1` / `8000` | Uvicorn bind host and port |
| `YT_INTEL_ALLOWED_ORIGINS` | `["http://localhost:8000", ...]` | Strict `Origin` header allowlist for `/mcp` |
| `YT_INTEL_DATA_DIR` | `./var` | Local directory for SQLite DB and runtime files |
| `YT_INTEL_DATABASE_URL` | `""` | Optional SQLAlchemy DB URL (defaults to `sqlite:///<data_dir>/yt_intel.db`) |
| `YT_INTEL_LIVE_YOUTUBE_ENABLED` | `false` | Master switch for live YouTube reads (requires policy gates) |
| `YT_INTEL_PLAYLIST_WRITES_ENABLED` | `false` | Master switch for YouTube playlist writes (`POL-04/05/08`) |
| `YT_INTEL_SUPABASE_ISSUER` / `_JWKS_URL` / `_AUDIENCE` | `""` / `""` / `"authenticated"` | JWT verification settings for MCP Bearer tokens |
| `YT_INTEL_GOOGLE_CLIENT_ID` / `_SECRET` / `_REDIRECT_URI` | `""` | Google OAuth client credentials & callback URI |
| `YT_INTEL_TOKEN_KEYS` / `YT_INTEL_ACTIVE_TOKEN_KEY_VERSION` | `""` / `1` | Keyring for encrypting stored Google OAuth tokens |
| `YT_INTEL_REQUIRE_HTTPS` / `YT_INTEL_TRUST_PROXY_HEADERS` | `false` / `false` | TLS enforcement and reverse-proxy header handling |
| `YT_INTEL_APPROVAL_TTL_SECONDS` | `300` | Single-use approval handle & proposal TTL (5 minutes) |
| `YT_INTEL_MAX_PLAYLIST_ITEMS` | `10` | Default maximum items in a proposed playlist |
| `YT_INTEL_ACCOUNT_CACHE_TTL_HOURS` | `24` | Account signal cache TTL |
| `YT_INTEL_RETENTION_INTERVAL_SECONDS` | `300` | Background retention cleanup loop interval (`>= 10` seconds) |
| `YT_INTEL_RECOVERY_ON_START` | `true` | Reclassify interrupted writes on startup without calling YouTube |

---

## Repository Layout

| Path | Responsibility |
|---|---|
| `src/yt_intel/server/` | FastAPI app (`/health`, `/healthz`, `/readyz`), middleware (`AuthMiddleware`, `OriginMiddleware`, `RequestIDMiddleware`), OAuth routes |
| `src/yt_intel/tools/` | 10 MCP tool handlers, read-only MCP resources, and registry (`register_tools`) |
| `src/yt_intel/services/` | Discovery, channel/video ranking, profile, engagement, recommendations, proposal & confirm services |
| `src/yt_intel/proposals/` | Proposal state machine (`ProposalState`), canonical SHA-256 snapshots, `ProposalRepo` |
| `src/yt_intel/operations/` | Write-before-call `OperationRepo`, `PlaylistExecutor`, `Reconciler` |
| `src/yt_intel/playlists/` | Deterministic constraint filtering (`PlaylistConstraints`, duration/language/dedup) |
| `src/yt_intel/provider/` | Read/account/write provider interfaces, synthetic fixtures, and policy-gated live clients |
| `src/yt_intel/quota/` | Pacific-day `QuotaService`, atomic `QuotaPlanner`, `PrincipalLimiter` |
| `src/yt_intel/policy/` | `POL-01`–`POL-08` gate checks and compliance ledger |
| `src/yt_intel/retention/` | Automated 5m/24h/7d/30d cleanup (`RetentionRunner`) with DB row lock & CLI |
| `src/yt_intel/ops/` | Startup `RecoveryScan` and operational CLI (`backup`, `integrity-check`, `quota-status`) |
| `src/yt_intel/storage/` | SQLite/WAL engine, ORM models, `ScopedSession`, `GrantRepo` |
| `src/yt_intel/security/` | Versioned AES-GCM `KeyRing` crypto & secret redaction |
| `skills/video-to-playlist/` | Packaged Claude/MCP skill (`SKILL.md`), evaluation traces, and trace validator |
| `.github/workflows/` | Offline PR/push `ci.yml` + separate scheduled `live-api-smoke.yml` (TQ-5 fixed quota budget) |
| `tests/` | Unit, integration, security, performance, and Demo A–G E2E suites |

---

## Quickstart & Verification

Prerequisites: Python `3.12` and pinned [`uv` `0.11.32`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/COolAlien35/youtube-video-intelligence-mcp.git
cd youtube-video-intelligence-mcp
uv sync --locked

# Full check suite: ruff lint + format, mypy, pytest
scripts/local_check.sh
# Windows PowerShell:
# powershell -ExecutionPolicy Bypass -File scripts\local_check.ps1

# Skill, trace, RTM, docs, and policy checks
uv run python scripts/validate_traceability.py --strict
uv run python scripts/validate_skill.py
uv run python scripts/check_skill_traces.py skills/video-to-playlist/evals/traces/good_happy.json
uv run python scripts/check_docs.py
uv run python scripts/policy_status.py
```

---

## Running Demos (E2E & Live Server)

### 1. Run the Automated Demo A–G & MCP E2E Suite

```bash
uv run pytest tests/e2e/ -v
```

| Demo | File | What It Proves |
|---|---|---|
| **Demo A** | [`tests/e2e/test_demo_a_constrained_playlist.py`](tests/e2e/test_demo_a_constrained_playlist.py) | Deterministic constraint filtering + zero writes on proposal & Round 1 |
| **Demo B** | [`tests/e2e/test_demo_b_edit_invalidates_approval.py`](tests/e2e/test_demo_b_edit_invalidates_approval.py) | Editing title, privacy, channel, order, or items invalidates prior handles |
| **Demo C** | [`tests/e2e/test_demo_c_missing_channel.py`](tests/e2e/test_demo_c_missing_channel.py) | Missing channel / `youtubeSignupRequired` returns recoverable `CHANNEL_REQUIRED` |
| **Demo D** | [`tests/e2e/test_demo_d_quota_preflight.py`](tests/e2e/test_demo_d_quota_preflight.py) | Quota exhaustion rejects workflow before any upstream provider call |
| **Demo E** | [`tests/e2e/test_demo_e_partial_write_recovery.py`](tests/e2e/test_demo_e_partial_write_recovery.py) | Write faults reconcile before resume and disclose partial counts via `operation_status` |
| **Demo F** | [`tests/e2e/test_demo_f_prompt_injection.py`](tests/e2e/test_demo_f_prompt_injection.py) | Prompt injection in metadata is sanitized and cannot bypass approval |
| **Demo G** | [`tests/e2e/test_demo_g_multi_user_isolation.py`](tests/e2e/test_demo_g_multi_user_isolation.py) | Concurrent multi-tenant isolation, foreign handle denial, and `delete_data` |
| **MCP E2E** | [`tests/e2e/mcp_protocol/test_mcp_e2e.py`](tests/e2e/mcp_protocol/test_mcp_e2e.py) | Real Streamable HTTP `ClientSession` handshake, `401`/`403` enforcement, concurrency |

### 2. Start the Live Server & Operational CLIs

```bash
uv run uvicorn yt_intel.server.app:create_app --factory --host 127.0.0.1 --port 8000

# Operational & retention utilities (Phase 7)
uv run python -m yt_intel.retention run-once
uv run python -m yt_intel.ops integrity-check
uv run python -m yt_intel.ops quota-status
```

See [`docs/release/mcp_e2e_runbook.md`](docs/release/mcp_e2e_runbook.md) for the manual client verification walkthrough (`GET /health`, `GET /healthz`, `GET /readyz`, unauthenticated `401`, disallowed `Origin` `403`, `list_tools`, `similar_videos`, `propose_playlist` → `confirm_execute_playlist`, and `delete_data`).

---

## Playlist Skill (`video-to-playlist`)

Install or load [`skills/video-to-playlist/SKILL.md`](skills/video-to-playlist/SKILL.md) into your MCP client. It enforces the six-step workflow (`similar_videos` → metadata synopsis → `propose_playlist` preview → explicit user confirmation → `confirm_execute_playlist` → `operation_status`) and stops without writes on any failure, denial, or untrusted metadata injection attempt.

- [`docs/tools/playlist_workflow.md`](docs/tools/playlist_workflow.md) — FR-5 playlist creation, approval flow, and `video-to-playlist` skill
- [`docs/policy/write_gating.md`](docs/policy/write_gating.md) — `POL-04/05/07/08` and `PLAYLIST_WRITES_ENABLED` write gating
- [`docs/skill_eval.md`](docs/skill_eval.md) — manual skill evaluation protocol and scenario matrix

---

## Documentation & Contributing

- [`docs/index.md`](docs/index.md) — full documentation index
- [`docs/ops/render_secrets_and_https.md`](docs/ops/render_secrets_and_https.md) & [`docs/ops/infra_prerequisites.md`](docs/ops/infra_prerequisites.md) — deployment & ops guides
- [`CONTRIBUTING.md`](CONTRIBUTING.md) & [`AGENTS.md`](AGENTS.md) — workflow, paired reviews (`A↔B`, `C↔D`), and conventions
- [`RELEASE_NOTES.md`](RELEASE_NOTES.md) — release candidate notes
