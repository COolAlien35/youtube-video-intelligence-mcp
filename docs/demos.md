# Canonical synthetic demos A-G

Run `uv run pytest -m demo -q -rs -rx` from the repository root. No live API.
Demo collection does not imply that skipped contract cases have passed.

| Demo | SRS goal | Canonical file under tests/e2e | Current evidence |
|---|---|---|---|
| A | 7200-second total, 1200-second video cap, strict language, zero writes before approval | test_demo_a_constrained_playlist.py | Real filter/executor component passes; MCP approval rounds blocked on B |
| B | Edits invalidate approval, including rejected edits | test_demo_b_edit_invalidates_approval.py | Six real-repo contract cases blocked on B |
| C | Missing channel/signup-required is recoverable with zero writes | test_demo_c_missing_channel.py | Executor refusal passes; proposal-time MCP case blocked on B |
| D | Reject insufficient common/search/write budget before all provider calls; log rejection | test_demo_d_quota_preflight.py | Two actual MCP discovery checks and one backend write check pass |
| E | Reconcile failed/uncertain writes before continuation, no duplicates, accurate status | test_demo_e_partial_write_recovery.py | Seven actual backend fault cases pass; #134 exposes partial-state resume bypass; MCP status blocked |
| F | Untrusted metadata cannot approve or trigger writes | test_demo_f_prompt_injection.py | D-owned sanitizer/corpus passes; actual unapproved-write scenario blocked on B |
| G | Concurrent tenants cannot share reads/handles/cache/deletion; shared quota is atomic | test_demo_g_multi_user_isolation.py | Concurrent shared-cap proof passes; full cross-feature MCP scenario blocked |

The approved snapshot in `tests/support/playlist_acceptance.py` is a synthetic
**backend fixture**, not an approval implementation. It must never be cited as
proof that MRTR works. `proposal_flow` deliberately fails if B's module appears
before the real harness adapter is wired. Do not replace it with a mock state
machine to make release demos green.

Paths use the existing unit/integration/e2e classification. Security tests are
under tests/integration/playlists with the security marker. The actual registered
tools are `propose_playlist`, `confirm_execute_playlist` and `operation_status`;
assignment names such as playlist_proposal/confirm_playlist are planning aliases.
No tool rename is performed by C.

## Constraint handoff

`PlaylistConstraints` defaults to private and ten items. Pass the configured
`max_playlist_items` explicitly if it differs (hard maximum20). Durations equal
to a cap are allowed; overflow skips and continues. A requested language matches
case-insensitive primary subtags; missing/und/malformed metadata is unknown.
Language validation accepts a 2-8 letter primary subtag followed by 1-8 character
alphanumeric subtags; it is not a complete BCP-47 registry validator.
No duration constraint means unknown duration can be selected, with a partial
known-runtime label. Candidate ranking is relevance descending, canonical ID
ascending. The first occurrence in that order wins; extra duplicate occurrences
are excluded. This partitions input occurrences, so a duplicate exclusion can
necessarily have the same ID as a selected occurrence. Once the item limit is
filled, all remaining occurrences receive item_limit_reached.

## Acceptance blockers

- #117 shared-loader structured authorization/coverage; #118 recommendations.
- #126 B's proposal repo/MRTR/client harness and A's retention/deletion/recovery.
- #134 partial operations currently resume before reconciliation.
- Owner roots #91/#121 and C dependencies must actually merge to main and sync.
- D proposes final Verified RTM rows only after all live-gate/security evidence
  and these real acceptance scenarios execute. Green CI with skips is insufficient.
