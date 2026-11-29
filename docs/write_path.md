# Playlist write path

Phase 6 writes an approved playlist through the official Data API shapes, using the fixture provider until live gates are open. `OperationRepo` opens a short-lived SQLite transaction per method so a journal row is committed before quota, the principal limiter, or a provider call runs. Those other components take their own `engine.begin()` transactions; holding a write lock across them deadlocks SQLite WAL.

Live `playlists.insert` / `playlistItems.insert` stay disabled. `LivePlaylistWriteProvider` raises `PolicyGateClosedError` unless `pol_04_open`, `pol_05_open`, `pol_08_open`, `live_youtube_enabled`, and `playlist_writes_enabled` are all true, and even then its methods are not implemented.

## Sequence

```mermaid
sequenceDiagram
    participant Ex as PlaylistExecutor
    participant Tok as TokenSource
    participant Lim as PrincipalLimiter
    participant Q as QuotaPlanner
    participant Repo as OperationRepo
    participant YT as PlaylistWriteProvider
    participant Rec as Reconciler

    Ex->>Ex: gates, max items, 20% workflow cap
    Ex->>Tok: access token with youtube scope
    Ex->>Lim: acquire_workflow
    Ex->>Q: reserve 50 + 50N
    Ex->>YT: get_my_channel
    Ex->>Repo: create operation and pending items
    loop each video
        Ex->>Repo: journal INSERTING
        Ex->>YT: playlists.insert or playlistItems.insert
        Ex->>Repo: record INSERTED, FAILED, or UNCERTAIN
    end
    Ex->>Q: commit 50 times attempted writes
    Note over Ex,Rec: Uncertain or partial state
    Rec->>YT: find_playlists and list_playlist_items (retried reads)
    Rec->>Repo: adopt one playlist or leave pending
    Ex->>Q: resume reserves only remaining writes
```

## Journal and reconcile

| Remote playlists with the approved title | Exact title, description, and privacy | Action |
|---|---|---|
| 0 | 0 | Mark inserting/uncertain items pending. Outcome `CAN_RESUME`. Do not create a playlist here. |
| 1 | 1 | Adopt that playlist id, then reconcile items. |
| 1 | 0 (look-alike) | `ReconciliationAmbiguousError`. Do not create another playlist. |
| 2 or more | any | `ReconciliationAmbiguousError`. Do not create another playlist. |

Item reconciliation treats the remote list as the source of truth for a known playlist:

| Local outcome | Remote item with that video id | New outcome |
|---|---|---|
| any except a recorded failure with no remote row | present | `INSERTED` with the remote item id |
| `FAILED` | absent | stays `FAILED` |
| `INSERTING`, `UNCERTAIN`, or `INSERTED` | absent | `PENDING` so resume can retry the write that did not land |
| `PENDING` | absent | stays `PENDING` |

`COMPLETED` means every item is `INSERTED` and the playlist id is known. `CAN_RESUME` means at least one item is still `PENDING`. `PARTIAL` means some items failed and nothing is left pending. Resume accepts `CREATING`, `PARTIALLY_COMPLETED`, and `RECONCILIATION`. It refuses `OUTCOME_UNCERTAIN` until reconcile runs, and it refuses a terminal operation. `write_max_resumes` (default 2) bounds resume attempts. Resume reloads the stored snapshot, rejects a digest mismatch, and checks `get_my_channel` against `channel_id` again.

## Failure matrix

| Failure | When | Journal | Quota commit | Caller sees |
|---|---|---|---|---|
| Policy gate or `playlist_writes_enabled` closed | before token use | none | none | `PolicyGateClosedError` |
| Missing `youtube` scope | before reserve | none | none | `WriteScopeRequiredError` |
| Planned units above 20% of the daily common cap | before reserve | none | none | `QUOTA_EXCEEDED` (not retryable) |
| Shared daily remainder too small | `QuotaPlanner.reserve` | none | none | `QUOTA_EXCEEDED` (retryable) |
| No channel / `signup_required` | `get_my_channel` | none | 0 | `ChannelRequiredError` |
| Channel id ≠ approved channel | after `get_my_channel` | none | 0 | `FORBIDDEN` |
| Deadline elapsed before a write | before `insert` | `FAILED` if nothing was created, otherwise `PARTIALLY_COMPLETED` | `50 * attempted` | `RATE_LIMITED` |
| `invalid_grant` on a write | during create or insert | `FAILED` | attempted writes | `ReauthorizationRequiredError` |
| Permanent item error | `playlistItems.insert` | that item `FAILED`, operation `PARTIALLY_COMPLETED` | attempted writes | `UPSTREAM_ERROR` |
| Timeout or other retryable upstream error on a write | create or insert | `OUTCOME_UNCERTAIN` | attempted writes | `OutcomeUncertainError` |
| Second `execute` for the same proposal | before reserve | existing row kept | none | `INVALID_INPUT` |

Writes are not retried. Reads used by reconcile (`find_playlists`, `list_playlist_items`) go through `retry_transient_read`.

## Quota math

| Step | Common units |
|---|---|
| Reserve before the first execute | `50 + 50N` |
| Commit after execute | `50 * attempted write calls` |
| Reserve on resume | `50` when the playlist id is still unknown, plus `50` per `PENDING` item |
| Per-workflow cap | `daily_common_cap * 20 / 100` (400 when the daily cap is 2,000) |

`get_my_channel`, `find_playlists`, and `list_playlist_items` are reads and are not part of the `50 * attempted` settlement. A 10-item playlist is 550 units. That fits under `max_playlist_items` (default 10, hard max 20) and does not fit under the default 400-unit workflow cap, so execute stops before YouTube is called.
