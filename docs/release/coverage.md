# Branch coverage report

Measured source revision: `fe22a52`.
Command: `uv run pytest --cov=yt_intel --cov-branch --cov-report=json:phase7-coverage.json`.
Coverage CLI uses the locked `pytest-cov` dependency against the full offline suite.

Overall coverage.py combined statement/branch percentage: 90.75%.
Statements and branches are also reported separately below, not conflated.

| Area | Statement coverage | Branch coverage |
|---|---|---|
| All available yt_intel code | 93.15% | 80.47% |
| account | 51.17% | 34.06% |
| analytics | 98.97% | 95.00% |
| cache | 92.66% | 76.92% |
| common | 99.34% | 100.00% |
| config | 98.97% | 98.04% |
| google_oauth | 99.12% | 94.44% |
| operations | 92.36% | 79.61% |
| ops | 97.65% | 80.00% |
| package root | 100.00% | n/a |
| playlists | 100.00% | 100.00% |
| policy | 99.06% | 87.50% |
| proposals | 93.98% | 81.25% |
| provider | 93.87% | 81.73% |
| quota | 96.97% | 94.74% |
| ranking | 100.00% | 100.00% |
| retention | 93.42% | 80.00% |
| security | 98.28% | 92.31% |
| server | 94.92% | 79.41% |
| services | 97.05% | 82.76% |
| storage | 99.69% | 89.13% |
| tools | 96.63% | 77.78% |

## Critical implemented modules

| Module | Statement coverage | Branch coverage |
|---|---|---|
| operations/executor.py | 91.27% | 77.03% |
| operations/reconciler.py | 95.24% | 89.47% |
| ops/recovery.py | 100.00% | n/a |
| playlists/constraints.py | 100.00% | 100.00% |
| retention/runner.py | 93.60% | 100.00% |
| security/crypto.py | 100.00% | 100.00% |

## Material limits and gaps

Offline unit, contract, and protocol end-to-end suites cover core analytics,
approval state machine, quota preflight/concurrency, `RetentionRunner`,
startup recovery (`RecoveryScan`), and `/healthz` + `/readyz` readiness probes.

Remaining uncovered branches are primarily:
- `provider/account_live.py` and `provider/write_live.py`: live HTTP transport paths kept
  gated while `YT_INTEL_LIVE_YOUTUBE_ENABLED=false` and
  `YT_INTEL_PLAYLIST_WRITES_ENABLED=false` (`POL-01`..`POL-08` remain closed).
- `account/loader.py`: additional Google Takeout CSV/JSON/HTML import branches.
- Live Render deployment checks and manual MCP client (Claude Desktop) skill checks.

Existing constraint, fault-matrix, quota-concurrency, crypto AAD/tamper, retention,
and recovery tests remain in the suite.
