# Branch coverage report

Measured source revision: `01e1866`.
Command: `uv run pytest --cov=yt_intel --cov-branch --cov-report=json:phase67-coverage.json`.
Coverage CLI uses the existing locked pytest-cov dependency; persistent A-owned
coverage configuration is still an owner handoff, not edited by C.

Overall coverage.py combined statement/branch percentage: 87.06%.
Statements and branches are also reported separately below, not conflated.

| Area | Statement coverage | Branch coverage |
|---|---|---|
| All available yt_intel code | 90.07% | 74.96% |
| account | 51.17% | 34.06% |
| analytics | 98.97% | 95.00% |
| cache | 92.66% | 76.92% |
| common | 99.00% | 98.44% |
| config | 87.50% | 79.41% |
| google_oauth | 84.96% | 77.78% |
| operations | 90.76% | 75.24% |
| package root | 100.00% | n/a |
| playlists | 100.00% | 100.00% |
| policy | 99.06% | 87.50% |
| provider | 88.93% | 73.56% |
| quota | 96.10% | 92.11% |
| ranking | 100.00% | 100.00% |
| security | 96.55% | 88.46% |
| server | 92.20% | 72.86% |
| services | 96.71% | 81.63% |
| storage | 98.37% | 80.43% |
| tools | 96.43% | 64.29% |

## Critical implemented modules

| Module | Statement coverage | Branch coverage |
|---|---|---|
| operations/executor.py | 90.39% | 75.68% |
| operations/reconciler.py | 85.71% | 68.42% |
| playlists/constraints.py | 100.00% | 100.00% |
| security/crypto.py | 100.00% | 100.00% |

## Material limits and gaps

B's approval/state-machine implementation and A's retention/deletion/recovery
modules are absent, so they contribute no executable lines to the denominator.
That absence must never be reported as 100% coverage. Stub tool handlers can
show 100% while still returning NOT_IMPLEMENTED. Their acceptance remains blocked.
#117/#118/#126/#134/#141 prevent release signoff despite high measured coverage.

Added tests cover malformed/unknown token keys, invalid nonce/ciphertext,
empty-token rejection, nonfinite relevance, foreign executor snapshots/status
and refusal to resume/reconcile terminal operations. Existing seeded constraints,
fault matrix, quota concurrency and crypto AAD/tamper tests remain in the suite.

No mandatory threshold was added without A's configuration review. An 80%
overall target is a proposal, not a substitute for the literal demo/security gates.
