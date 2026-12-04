# Offline suite stability and regression record

Source: `origin/main` at `fe22a52` (Phase 7 retention, ops/recovery, health probes,
RTM alignment, and acceptance wiring merged).

- Offline suite (`uv run pytest -q --tb=short`): **735 passed, 1 skipped, 0 failed/xfailed**.
- Why 1 test is skipped: `tests/unit/tools/test_tools_registry.py:36` reports an empty
  parametrized list of stub handlers (`got empty parameter set for (handler)`), confirming
  all registered MCP tool handlers have concrete implementations.
- Earlier 3-run baseline (`dd30c37` / `01e1866`): 614 passed, 26 skipped, 4 strict expected
  failures across 3 consecutive runs (27.83 s, 28.14 s, 28.85 s). All 26 prior skips (#118,
  #126) and 4 expected failures (#117, #134, #141) have now been resolved and verified green.

## Known regression inventory

| Defect | Evidence | Marker/status |
|---|---|---|
| #117 shared-loader coverage/reauthorization and account cache purge | `tests/integration/account_security/test_shared_loader_gate.py` | regression; resolved and passing |
| #134 partial write resumes before reconciliation | `tests/integration/playlists/test_reconciliation_gate.py` | regression; resolved and passing |
| #141 live constructors ignore written gate evidence | `tests/integration/policy/test_gate_matrix.py` | regression; resolved and passing |
| Explicit empty channel topic falls back to unrelated data | `tests/unit/provider/test_empty_channel_search.py` | regression; resolved and passing |
| Windows checkout newline breaks fixture reproducibility | `tests/unit/provider/test_playlist_fixture_catalogue.py` | regression; resolved and passing |

Run `uv run pytest -m regression -q -rx` for this inventory (`7 passed, 729 deselected`
on `fe22a52`). Earlier Phase 2/3 security controls remain covered by
`tests/integration/security`.

## Remaining external/manual gates

- `POL-01`..`POL-08` remain `closed` (`YT_INTEL_LIVE_YOUTUBE_ENABLED=false`,
  `YT_INTEL_PLAYLIST_WRITES_ENABLED=false`) until written policy approvals are recorded.
- Live Render deployment verification (`OPS-04`..`OPS-12`) and manual MCP client
  evaluation (`SK-01`..`SK-05`, `TQ-7`, `TQ-8`) require external runtime credentials/UI.
