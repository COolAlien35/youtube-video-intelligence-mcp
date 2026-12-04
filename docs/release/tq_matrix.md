# TQ evidence matrix

The supplied SRS groups these tests into ranges; it does not assign a separate
verbatim obligation to every number. This table preserves that grouping and
does not invent 36 detailed requirements. Phase assignments explicitly identify
TQ-10 approval, TQ-19 gates, TQ-29 isolation, TQ-32 shared cap and TQ-33 evaluation.

Every number is accounted for below against verified paths on `origin/main` (`fe22a52`).

| TQ | Baseline group | Evidence | Coordinating owners | Status / remaining external gate |
|---|---|---|---|---|
| TQ-1..TQ-4 | SRS unit/integration/MCP/negative group | `tests/unit/ranking`; `tests/unit/playlists`; `tests/unit/provider`; `tests/integration`; `tests/e2e` | A/B/C/D | Verified offline (Demos A-G + MCP protocol e2e pass) |
| TQ-5..TQ-6 | SRS fixture/network guard & retry group | `tests/unit/security/test_no_network.py`; `tests/unit/provider/test_fixtures_safety.py`; `tests/unit/provider/test_retry.py` | C/D/A | Verified offline (live APIs gated off via `POL-01`..`POL-08`) |
| TQ-7..TQ-8 | SRS skill trace & manual client group | `tests/unit/skill`; `scripts/validate_skill.py` | C/D/A | Implemented offline; manual MCP client check (Claude Desktop) pending |
| TQ-9..TQ-13 | SRS crypto/approval/injection/channel/recovery group | `tests/unit/security/test_crypto.py`; `tests/integration/playlists`; `tests/e2e/test_demo_c_missing_channel.py`; `tests/e2e/test_demo_e_partial_write_recovery.py`; `tests/e2e/test_demo_f_prompt_injection.py` | B/C/D/A | Verified offline (#126 and #134 resolved) |
| TQ-14..TQ-18 | SRS CI/quality group | `.github/workflows`; `scripts/local_check.ps1`; `scripts/validate_traceability.py`; `scripts/validate_skill.py`; `scripts/check_docs.py` | A/D/C | Verified across Ubuntu and Windows CI workflows |
| TQ-19..TQ-27 | SRS gates/retention/quota/language/cap/OAuth group | `tests/integration/policy/test_gate_matrix.py`; `tests/unit/retention/test_retention_and_ops.py`; `tests/unit/ops/test_ops_recovery.py`; `tests/unit/server/test_healthz_readyz.py`; `tests/unit/cache`; `tests/unit/playlists`; `tests/integration/test_engagement_flow.py`; `tests/integration/security` | A/B/C/D | Verified offline (#141 fixed; `RetentionRunner`, `RecoveryScan`, and health probes verified) |
| TQ-28..TQ-34 | SRS permissions/isolation/transport/shared-quota/ranking/release group | `tests/integration/security`; `tests/integration/account_security`; `tests/e2e/test_demo_g_multi_user_isolation.py`; `tests/unit/ranking/test_ranking_evaluation.py`; `tests/performance/test_ranking_benchmark.py` | A/B/C/D | Verified offline |
| TQ-35 | SRS CI/quality group | `.github/workflows`; `scripts/local_check.ps1`; `scripts/validate_traceability.py`; `scripts/validate_skill.py`; `scripts/check_docs.py` | A/D/C | Verified across Ubuntu and Windows CI workflows |
| TQ-36 | SRS release & security verification group | `tests/integration/security`; `tests/e2e`; `docs/release/evidence.md`; `docs/release/rtm_signoff.md` | A/B/C/D | Verified offline; live Render & `POL-01`..`POL-08` remain external gates |

TQ-33 has executable synthetic Precision/NDCG evidence in [ranking evaluation](ranking_eval.md).
TQ-32's barrier-synchronized quota test and cross-user isolation are verified under Demo G.
See [demo map](../demos.md), [strict status](rtm_strict_status.md), and [evidence](evidence.md).
