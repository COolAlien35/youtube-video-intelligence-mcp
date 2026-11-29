# Harsh's Phase 5 audit and Phase 6/7 handoff

All earlier C PRs #108-#120 are merged into main. Phase 5 is not accepted:
#117 shared-loader authorization/coverage and #118 recommendations remain open.
Commits in this work use Harsh Kumar's configured identity. Codex assisted the
implementation/review; human approval and merge remain required.

## Teammate PR review results

| PR | Actual review | Recommendation |
|---|---|---|
| [#62](https://github.com/COolAlien35/youtube-video-intelligence-mcp/pull/62) | Approved; empty-topic regression + five channel-service tests pass | Merge after current required checks and branch sync |
| [#91](https://github.com/COolAlien35/youtube-video-intelligence-mcp/pull/91) | Approved after focused lint correction28f944e; contract/skill tests pass | Merge foundational contracts/skill; skipped full Demo F remains a separate gate |
| [#69](https://github.com/COolAlien35/youtube-video-intelligence-mcp/pull/69) | Changes requested | Fix #117; green CI does not close shared-loader behavior |
| [#121](https://github.com/COolAlien35/youtube-video-intelligence-mcp/pull/121) | Changes requested | Fix #134 reconciliation-before-resume and #141 evidence-bound live constructors |
| [#106](https://github.com/COolAlien35/youtube-video-intelligence-mcp/pull/106) | Review comment; focused docs checks pass | Add documented-tool-name validation or narrow/track the claim; no release signoff |

Suggested #62/#91 approval wording: "Reviewed the focused diff and the recorded
component tests. The reported correction is addressed and required CI is green.
Approved for this component; the separately tracked release gates remain open."

Suggested #69/#121 wording: "Changes requested: fix the linked reproducible
regression, rerun it without the expected-failure marker, and preserve all
other tenant, quota and write-order controls. Current green CI with an expected
failure does not establish acceptance."

Suggested #106 wording: "Link/settings checks pass, but registry tool names
are currently parsed and discarded. Please validate explicit documented tool
references, or narrow the claimed checker scope and track the missing check.
Final evidence and manual skill signoff remain pending."

## C PRs and merge sequence

All PR bases are main. Independent deliverables can be reviewed now. Draft
dependency PRs must wait for owner implementations to reach main, then sync
and inspect the resulting diff. Merging into a feature branch is insufficient.

| PR | Deliverable | Dependencies / gate |
|---|---|---|
| #127 | Phase 5 status audit + Phase 7 RTM gap report | Independent |
| #128 | Immutable constraint API, closed scaffold | Independent; full filter follows |
| #129 | Complete constraint selection + invariants | #128 and D #91 |
| #130 | Playlist fixture catalogue + deterministic builder | Independent |
| #131 | Global non-loopback/DNS and inherited-credential guard | Independent |
| #132 | Precision/NDCG synthetic evaluation + metric tests | Independent; shared ranker already in main |
| #133 | Demo A/C component checks + real-MCP contracts | #129/#130, D #91, A #121, B services |
| #135 | Demo E fault matrix + strict reconciliation regression | #133; #134 must be fixed |
| #136 | Six edit-invalidation acceptance contracts | B repo/MRTR harness; draft |
| #137 | Principal isolation + approval expiry/single-use contracts | B repo/MRTR harness; draft |
| #138 | MCP quota Demo D + shared-cap concurrency + Demo F inclusion | Previous dependencies; full G/F still blocked |
| #139 | Phase 6 RTM + canonical demo map | C/owner dependencies; no Verified claims |
| #140 | Exactly-seven demo inventory/marker/RTM guard | #139 and demo modules |
| #142 | Policy matrix + strict live-constructor regressions | #141 must be fixed |
| #143 | TQ1-36 evidence matrix + combined owner integrations | Prior C PRs, #62/#91/#106/#121 |
| #144 | Critical-path coverage tests and measured report | Combined implementation; missing modules disclosed |
| #145 | Three stable suite runs and known regressions | #144; skips/xfails remain visible |
| Final traceability/handoff PR | Strict RTM evidence and this handoff | All above; retain draft while release gates are open |

## Verification

- Full combined suite: 614 passed, 26 skipped, 4 strict expected failures.
- Three unchanged runs: 27.83s / 28.14s / 28.85s; identical outcomes.
- Branch-aware coverage:87.06% combined,90.07% statements,74.96% branches.
- Ranking benchmark:100 candidates /40 runs, P95=0.012049s in the recorded run.
- Ruff/format, mypy, strict RTM, docs checker and skill checks have dedicated
  recorded runs. Hosted CI must be checked again after any branch update.
- Initial Windows fixture newline and inherited formatter failures were fixed
  and backported to affected PRs; do not rely on their superseded failed runs.

See [coverage](../release/coverage.md), [stability](../release/stability.md),
[TQ matrix](../release/tq_matrix.md), [ranking evaluation](../release/ranking_eval.md)
and [demo map](../demos.md).

## Owner handoffs and acceptance limits

B must publish ProposalRepo, actual MRTR/confirmation and the real MCP client
adapter for proposal_flow. Current contract cases deliberately fail once B's
module appears until that adapter is bound. Backend synthetic approved snapshots
are component inputs, not approval evidence.

A owns retention/deletion/recovery, config/lock/CI and persistent coverage
configuration. #126 records those requests. C did not implement another person's
approval or retention system to manufacture passing demos.

#117, #118, #126, #134 and #141 block final acceptance. Four xfails represent
#117, #134 and both constructors in #141;26 skips represent missing real features.
No live YouTube access is enabled, no release tag is cut, and no requirement is
promoted to Verified on the strength of test scaffolds or structural CSV success.
