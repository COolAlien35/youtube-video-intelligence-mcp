# Canonical synthetic demos A-G

Run `uv run pytest -m demo -q -rs -rx` from the repository root. No live API.
Demo collection does not imply that skipped contract cases have passed.

| Demo | SRS goal | Canonical file under tests/e2e | Current evidence |
|---|---|---|---|
| A | 7200-second total, 1200-second video cap, strict language, zero writes before approval | test_demo_a_constrained_playlist.py | Passing end-to-end via `ProposalFlowAdapter` and `FixtureWritePlaylistProvider` (`#148`) |
| B | Edits invalidate approval, including rejected edits | test_demo_b_edit_invalidates_approval.py | Passing end-to-end across title, privacy, channel, order, item edits & rejection (`#148`) |
| C | Missing channel/signup-required is recoverable with zero writes | test_demo_c_missing_channel.py | Passing end-to-end with recoverable `CHANNEL_REQUIRED` and zero writes (`#148`) |
| D | Reject insufficient common/search/write budget before all provider calls; log rejection | test_demo_d_quota_preflight.py | Passing across MCP discovery and backend playlist preflight checks (`#148`) |
| E | Reconcile failed/uncertain writes before continuation, no duplicates, accurate status | test_demo_e_partial_write_recovery.py | Passing end-to-end across fault injection, reconciliation, and remaining-only resume (`#147`/`#148`) |
| F | Untrusted metadata cannot approve or trigger writes | test_demo_f_prompt_injection.py | Passing end-to-end across shared injection corpus and handle rejection (`#148`) |
| G | Concurrent tenants cannot share reads/handles/cache/deletion; shared quota is atomic | test_demo_g_multi_user_isolation.py | Passing end-to-end across concurrent tenants, foreign handle denial, and `delete_data` (`#148`) |

The approved snapshot in `tests/support/playlist_acceptance.py` and the wired `ProposalFlowAdapter` in `tests/support/proposal_flow.py` drive the real `ProposalRepo`, `PlaylistProposalService`, `PlaylistConfirmService`, `OperationRepo`, `Reconciler`, and `PlaylistExecutor` end-to-end in offline fixture mode.

Paths use the existing unit/integration/e2e classification. Security tests are
under tests/integration/playlists with the security marker. The actual registered
tools are `propose_playlist`, `confirm_execute_playlist` and `operation_status`;
assignment names such as playlist_proposal/confirm_playlist are planning aliases.
No tool rename is performed by C.

## Constraint handoff

`PlaylistConstraints` defaults to private and ten items. Pass the configured
`max_playlist_items` explicitly if it differs (hard maximum 20). Durations equal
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

## Status Summary

- `#117`, `#118`, `#134`, and `#141` are resolved and merged (`#147`).
- `#126` `proposal_flow` acceptance adapter and Demos A–G are wired and passing offline (`#148`).
- Live YouTube APIs remain disabled (`YT_INTEL_LIVE_YOUTUBE_ENABLED=false`, `YT_INTEL_PLAYLIST_WRITES_ENABLED=false`) while `POL-01`–`POL-08` determinations remain pending.
