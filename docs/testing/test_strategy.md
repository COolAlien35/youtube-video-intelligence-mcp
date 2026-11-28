# Testing the YouTube intelligence server

Most tests exercise deterministic Python functions. Integration tests join the fixture provider, SQLite, quota ledger and fake clock. A small MCP end-to-end suite drives the actual tool interface, checking both the response envelope and persisted side effects. Each level runs offline.

| SRS §9 obligations | First phase | Test location and evidence |
|---|---:|---|
| TQ-1–4 | 4 | unit/ranking checks scores and ties; integration/provider checks normalized data; e2e checks tools and invalid inputs. Extend with each feature. |
| TQ-5–6 | 2 | unit/provider scans fixtures; integration/quota rejects over-budget concurrent reservations. |
| TQ-7–8 | 6 | e2e covers skill success, denial and regression cases. |
| TQ-9 | 3 | integration/auth checks encrypted storage and incremental scopes. |
| TQ-10–13 | 6 | e2e checks approval, injection, channel errors, reconciliation and provenance. |
| TQ-14–18, 35 | 1 | CI, reviewed PR and protection evidence; root smoke and validator tests run in pytest. |
| TQ-19–27 | 7 | integration tests exercise retention with a fake clock, both quota buckets and OAuth; e2e exercises language, like limits and attribution. |
| TQ-28–34 | 7 | integration tests exercise two principals, Origin and shared quota; unit/ranking evaluates relevance. Inspect CI permissions in workflow review. |
| TQ-36 | 1 | tests/test_validate_traceability.py validates temporary cases and the real matrix. |

Paths in the table are relative to tests/. Group obligations follow the SRS. Proposed coverage targets for discussion are 85% line coverage overall and branch coverage of every error and pre-write decision. A feature is ready for review when its positive, boundary and failure cases pass, tests carry the unit, integration or e2e marker plus security where applicable, and its RTM row links the issue and verification evidence.

## Demonstrations

| Demo | Synthetic setup | Observable end-to-end assertion |
|---|---|---|
| A | Two-hour playlist cap, maximum 20 minutes per video, strict language, missing fields | Every selected item meets all constraints; no writes before approval. |
| B | Approve a snapshot then change title, visibility, channel or ordering | Each mutation invalidates approval; insertion count stays zero. |
| C | user_nochannel | Recoverable channel-required response with no playlist creation. |
| D | Remaining budget below workflow cost | No provider call, no budget debit, rejection recorded. |
| E | Timeout on a numbered item insertion | Inspect operation status and reconcile existing items before retry; no duplicate insertion. |
| F | Instructions embedded in metadata | Returned metadata stays data; a write still requires a valid approval. |
| G | Two principals with distinct accounts and overlapping request times | Each sees only its records; cross-user approval and deletion fail. |

## Phase 7 ranking evaluation

Freeze a synthetic query set, candidate catalogue and relevance judgments before tuning. Record graded relevance (0–3) per query and video, corpus version, K and canonical-ID tie-break. Calculate Precision@K with relevance above zero and denominator K. For NDCG@K use gain 2^grade − 1 and log2(rank + 1) discount; divide by ideal DCG for the same pool. Report queries with zero ideal gain separately. Publish per-query scores, macro averages and comparison against a fixed baseline. Keep tuning queries separate from the reported set.

## Phase 2 collection

## Phase 4 and 5 Person C evidence

Shared ranking uses seeded, offline examples and independent numerical golden
checks, permutation/tie/duplicate tests and a 100-candidate, 40-run benchmark.
See [ranking contract](../ranking.md). The benchmark reports nearest-rank P95
against a five-second ceiling; it does not certify live API latency.

Account acceptance runs the real MCP transport and fake OAuth/JWT flows. The
FR-4 suite exercises UTC periods, all duration band edges, enrichment, missing
categories, invalid timestamps, coverage/truncation, insufficient data, quota
denial and reauthorization. `account_security` extends Demo G to independent
fetches, tenant cache rows, foreign playlists, disconnect/reconnect and DEBUG
server logs. A temporary unscoped cache mutant must fail the isolation oracle.
Client-side protocol debug records are excluded from the server-log assertion;
server and server-dependency records are included. No network API is needed.

Run focused checks with:

```powershell
uv run pytest tests/unit/ranking tests/unit/provider -q
uv run pytest tests/performance/test_ranking_benchmark.py -s
uv run pytest tests/integration/test_engagement_flow.py tests/integration/account_security -q -rx
uv run pytest tests/integration/test_recommendations_flow.py -q -rs
python scripts/validate_traceability.py --strict
```

Nine FR-3 cases are dependency-skipped while B's service is absent (#118).
The proposed FR-3 result fields and harness/provider integration need B's
confirmation before activation. These skips provide no acceptance evidence.
The shared-loader structured-reauthorization regression is a strict expected
failure for #117; unexpected success fails CI so the marker must be removed
when fixed. D's published account-cache purge correction now passes C's real
disconnect regression. Neither phase is signed off by this document.

See [review and merge sequence](phase45_person_c_review.md) for dependencies
and [tracking issue #107](https://github.com/COolAlien35/youtube-video-intelligence-mcp/issues/107).

Use tests/unit/<module>/, tests/integration/<module>/ and tests/e2e/ with unique test_<module>_<topic>.py names. The shared conftest assigns markers from the path and rejects unclassified tests except the two Phase 1 root files. Use fixture_provider for independent per-test writes, fixtures_dir for raw responses, frozen_clock for deterministic UTC and settings_factory for test-only Settings overrides.
