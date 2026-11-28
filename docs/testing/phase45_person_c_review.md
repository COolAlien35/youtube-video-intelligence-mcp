# Person C Phase 4 and 5 review handoff

All PRs target `main`. A child merging into a feature branch does not satisfy
the project gate. Keep draft dependency PRs draft until the parent implementation
is merged to main, sync the child, inspect its resulting diff and rerun CI.
Commits are authored as Harsh Kumar with the configured GitHub-linked email.
This work was assisted by Codex; a human paired reviewer must approve/merge.

## Phase 4 sequence

| PR | Deliverable | Dependency |
|---|---|---|
| #108 | Ranking contracts and provider call evidence | Merged to main |
| #109 | Deterministic TF-IDF engine and tests | #108; review the full implementation |
| #110 | Synthetic video discovery catalogue | Merged to main |
| #111 | Ranking P95 benchmark | #109 |
| #112 | Ranking documentation and RTM | #109, #110, #111 |

Person B and D must adopt `yt_intel.ranking` rather than keep a separate ranking
algorithm. The shared factors include both contributions and diagnostics (`w_*`,
`cos_*`); an explanation must not present all entries as score contributions.
The channel profile is proposed as .4 title/.4 description/.2 keywords; D must
confirm that handoff. These integration obligations remain open in #107.

## Phase 5 sequence

| PR | Deliverable | Dependency/status |
|---|---|---|
| #113 | Small raw fixtures and seeded large-set builder | Independent; merge first |
| #114 | Shared-parser and invalid-field checks | #113 |
| #115 | Real MCP FR-4 acceptance | #113/#114 and D's root engagement PR #69 |
| #116 | Tenant isolation and server-log checks | #115 |
| #119 | FR-3 acceptance contract | #116 plus B's missing service; blocked #118 |
| Final docs PR | Combined integration, RTM and strategy | All above; retain draft until blockers resolved |

The final integration branch includes D's latest root `feat/p5-d-analytics-engine`
changes, including its account-cache purge fix. Earlier acceptance branches
must sync the final reviewed D implementation before merge. Their green legacy
fixture-loader tests do not establish shared-loader acceptance.

## Open gates

1. #117: A's coverage uses `source=provider` and `unit=liked_videos`; D's adapter
   currently validates this directly against a source literal, causing an
   unstructured MCP error. Translate coverage semantics without losing provenance.
   Ensure stored grants, read scopes and refresh are validated before cache reads
   on the shared-loader path. The default fixture loader does this separately.
2. #117 purge regression now passes with D's latest root change: all four
   `account_*` categories are removed for the disconnected principal. Preserve
   that change when merging and rerun both legacy and shared-cache tests.
3. #118: `recommendations` is still a stub. Nine skipped contract cases need the
   real B service, confirmed output schema and actual account-provider wiring.
4. D/B discovery integration must import the shared ranking engine. Current
   C engine tests establish the ranking contract, not full FR-1/FR-2 acceptance.
5. All relevant CI checks, paired review and actual main merges are required.
   RTM rows remain under review; none is promoted to Verified by test scaffolds.

## Suggested review wording

For independent fixtures: “Reviewed the raw synthetic catalogue, deterministic
builder, parser semantics and fixture-safety checks. No real account data is
included. Approved after required CI passes.”

For ranking after #109 and checks: “Reviewed TF-IDF/cosine calculations, missing
field weight redistribution, deterministic ID ties and contribution factors.
Golden and edge-case tests pass. Approved for the shared ranking component.”

For blocked acceptance PRs: “Changes requested: retain draft status until #117
and/or #118 are resolved, synchronize the owner dependencies into main and rerun
the real MCP acceptance suites without the relevant skips/expected failure.
Current green fixture-mode checks do not close the Phase 5 integration gate.”

These are suggested messages, not evidence that a human has reviewed the code.
