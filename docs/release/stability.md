# Offline suite stability and regression record

Source: combined C Phase 6/7 QA branch at `dd30c37`, with code tested from
`01e1866`. Three independent Python/pytest processes ran the unchanged suite.

| Run | Passed | Skipped | Strict expected failures | Pytest runtime | Process wall time |
|---|---|---|---|---|---|
| 1 | 614 | 26 | 4 | 27.83 s | 28.93 s |
| 2 | 614 | 26 | 4 | 28.14 s | 29.54 s |
| 3 | 614 | 26 | 4 | 28.85 s | 30.09 s |

Command: `uv run pytest -q --tb=short`. No observed intermittent failures and
no quarantines in these runs. Three green runs do not prove absence of all
flakiness. The skips/expected failures are known gates, not flaky tests.

An initial combined coverage run found a Windows CRLF/LF byte-comparison
failure in the new playlist fixture reproducibility test. Commit `e3c43f7`
compares normalized text content across checkout settings. It then passed the
fresh coverage run and all three stability runs. The corrected coverage run
had 614 passes, 26 skips and 4 strict expected failures in 58.97 seconds.

## Known regression inventory

| Defect | Evidence | Marker/status |
|---|---|---|
| #117 shared-loader coverage/reauthorization and account cache purge | tests/integration/account_security/test_shared_loader_gate.py | regression; one strict expected failure, purge passes |
| #134 partial write resumes before reconciliation | tests/integration/playlists/test_reconciliation_gate.py | regression; strict expected failure |
| #141 live constructors ignore written gate evidence | tests/integration/policy/test_gate_matrix.py | regression; two strict expected failures |
| Explicit empty channel topic falls back to unrelated data | tests/unit/provider/test_empty_channel_search.py | regression; passes with D's correction |
| Windows checkout newline breaks fixture reproducibility | tests/unit/provider/test_playlist_fixture_catalogue.py | regression; fixed |

Run `uv run pytest -m regression -q -rx` for this inventory. Marker-only
annotations for #117/newline were added after the three identical runs; they
do not change the test behavior. Earlier Phase 2/3 security controls remain
covered by tests/integration/security. An exhaustive historical bug registry
was not supplied; this table does not claim that every historical fix has an
individually traceable issue. Final release regression signoff stays pending.

## Remaining behavior gates

Nine skipped cases are FR-3 (#118). Seventeen are unavailable real proposal,
MRTR, injection or cross-feature MCP scenarios (#126). Four strict expected
failures cover #117, #134 and #141. Keep them visible and remove the markers
only when their actual behavior is corrected and the corresponding tests run.
