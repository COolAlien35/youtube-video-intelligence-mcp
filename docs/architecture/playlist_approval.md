# FR-5 Playlist Approval & Execution Architecture

## State Machine

`ProposalState` (`src/yt_intel/proposals/states.py`) implements the SRS lifecycle:

```
PROPOSED ──▶ APPROVED ──▶ CREATING ──▶ COMPLETED
   │            │            │
   │            ▼            ├──▶ PARTIALLY_COMPLETED ──▶ RECONCILIATION ──▶ CREATING / COMPLETED / PARTIALLY_COMPLETED / FAILED
   │            │            └──▶ OUTCOME_UNCERTAIN  ──▶ RECONCILIATION
   ▼            ▼
REJECTED / SUPERSEDED / EXPIRED
```

Terminal states (`COMPLETED`, `FAILED`, `REJECTED`, `SUPERSEDED`, `EXPIRED`) have no outgoing transitions.

## MRTR Approval Sequence

1. `propose_playlist` validates write scope, checks channel ownership (`get_my_channel`), gathers and ranks server-fetched candidates, applies `filter_candidates`, and stores a `PROPOSED` snapshot (`writes_made = false`).
2. `confirm_execute_playlist(proposal_id)` (Round 1) issues a 5-minute, single-use handle (`secrets.token_urlsafe(32)`), storing only its SHA-256 hash in `approvals` bound to `proposal_id`, `principal_key`, `account_ref`, `channel_id`, `digest`, and `request_id`.
3. `confirm_execute_playlist(proposal_id, decision="approve", approval_handle=...)` (Round 2) atomically verifies and consumes the handle in a different request, transitions `PROPOSED -> APPROVED`, and passes the immutable `ApprovedSnapshotCopy` to `PlaylistExecutor.execute`.

## Threat-to-Control Mapping

| Threat | Control | Verification |
| :--- | :--- | :--- |
| Stale or replayed approval | 5-minute TTL + atomic single-use `consumed_at` check | `tests/unit/proposals/test_proposal_repo.py` |
| Edited proposal after approval | `edit()` revokes active handles (even if rejected) and supersedes draft | `tests/unit/proposals/test_edit_invalidation.py` |
| Same-request self-approval | `request_id` bound at issue and rejected if equal at consume | `tests/unit/proposals/test_proposal_repo.py` |
| Cross-tenant access | `ScopedSession` + `principal_key` in compare-and-swap and handle checks | `tests/integration/playlists/test_proposal_isolation.py` |
| Prompt injection in metadata | `sanitize_untrusted` on all display fields; handles are random tokens | `tests/e2e/test_demo_f_prompt_injection.py` |

*Note on MRTR trust boundary:* Multi-round confirmation relies on the MCP client presenting the Round 1 prompt to a human user. Binding handles to short TTLs, single-use consumption, principal/account/channel identity, and the immutable SHA-256 snapshot digest limits the blast radius if a client misbehaves.
