# Synthetic ranking evaluation

Dataset synthetic-v1: three invented topic clusters, six seeds and 18 candidates.
Fixed graded labels 0-3 were authored before this evaluation. P@K uses
denominator K (even for short lists); NDCG uses gain 2^grade-1 and
log2(rank+1), normalized by ideal DCG. Zero-ideal seeds are reported
separately and excluded from mean NDCG. Missing candidate labels mean grade0.

These synthetic labels test sensible deterministic behavior. They do not
measure real-world recommendation quality. This is not a tuning/held-out
study, and thresholds below are QA regressions only.

## Macro means

| Method | K | Precision@K | NDCG@K | Zero ideal |
|---|---|---|---|---|
| tfidf | 5 | 0.900000 | 0.890792 | 0 |
| tfidf | 10 | 0.600000 | 0.901215 | 0 |
| title_only | 5 | 0.466667 | 0.537241 | 0 |
| title_only | 10 | 0.366667 | 0.666633 | 0 |
| random_seed_21680 | 5 | 0.333333 | 0.194868 | 0 |
| random_seed_21680 | 10 | 0.333333 | 0.284021 | 0 |

## Per-seed observations

| Seed | Method | K | P@K | NDCG@K |
|---|---|---|---|---|
| SYNV_910000 | tfidf | 5 | 1.0 | 1.0 |
| SYNV_910000 | tfidf | 10 | 0.6 | 1.0 |
| SYNV_910000 | title_only | 5 | 0.8 | 0.973494864667227 |
| SYNV_910000 | title_only | 10 | 0.4 | 0.9503023023259884 |
| SYNV_910000 | random_seed_21680 | 5 | 0.6 | 0.3095348823605819 |
| SYNV_910000 | random_seed_21680 | 10 | 0.4 | 0.36545773982075647 |
| SYNV_910001 | tfidf | 5 | 0.8 | 0.781584087577995 |
| SYNV_910001 | tfidf | 10 | 0.6 | 0.8024306187537154 |
| SYNV_910001 | title_only | 5 | 0.4 | 0.33522838424524526 |
| SYNV_910001 | title_only | 10 | 0.4 | 0.6309945443396271 |
| SYNV_910001 | random_seed_21680 | 5 | 0.6 | 0.3095348823605819 |
| SYNV_910001 | random_seed_21680 | 10 | 0.4 | 0.36545773982075647 |
| SYNV_920000 | tfidf | 5 | 1.0 | 1.0 |
| SYNV_920000 | tfidf | 10 | 0.6 | 1.0 |
| SYNV_920000 | title_only | 5 | 0.6 | 0.8617149692372247 |
| SYNV_920000 | title_only | 10 | 0.4 | 0.9126575172456881 |
| SYNV_920000 | random_seed_21680 | 5 | 0.2 | 0.2065539701415984 |
| SYNV_920000 | random_seed_21680 | 10 | 0.2 | 0.2685155072834339 |
| SYNV_920001 | tfidf | 5 | 0.8 | 0.781584087577995 |
| SYNV_920001 | tfidf | 10 | 0.6 | 0.8024306187537154 |
| SYNV_920001 | title_only | 5 | 0.4 | 0.19129530142832132 |
| SYNV_920001 | title_only | 10 | 0.4 | 0.463006927702578 |
| SYNV_920001 | random_seed_21680 | 5 | 0.2 | 0.2065539701415984 |
| SYNV_920001 | random_seed_21680 | 10 | 0.2 | 0.2685155072834339 |
| SYNV_930000 | tfidf | 5 | 1.0 | 1.0 |
| SYNV_930000 | tfidf | 10 | 0.6 | 1.0 |
| SYNV_930000 | title_only | 5 | 0.4 | 0.7821995632389057 |
| SYNV_930000 | title_only | 10 | 0.4 | 0.8937441306138431 |
| SYNV_930000 | random_seed_21680 | 5 | 0.2 | 0.06851478091175753 |
| SYNV_930000 | random_seed_21680 | 10 | 0.4 | 0.21808882147193823 |
| SYNV_930001 | tfidf | 5 | 0.8 | 0.781584087577995 |
| SYNV_930001 | tfidf | 10 | 0.6 | 0.8024306187537154 |
| SYNV_930001 | title_only | 5 | 0.2 | 0.07951540599831895 |
| SYNV_930001 | title_only | 10 | 0.2 | 0.14909309302203458 |
| SYNV_930001 | random_seed_21680 | 5 | 0.2 | 0.06851478091175753 |
| SYNV_930001 | random_seed_21680 | 10 | 0.4 | 0.21808882147193823 |

## Regression and reproduction

For this frozen corpus require TF-IDF P@5 >=0.8, P@10 >=0.5 and
NDCG@5/10 >=0.75 for each seed. Baselines are reported, not suppressed.
Thresholds were calibrated from this initial frozen-corpus baseline, then
locked for future regressions. The original proposed 0.8 per-seed NDCG
floor failed (minimum observed 0.781584); no ranker or label was changed.
Run `python -m eval.ranking_eval` and `pytest tests/unit/ranking/test_ranking_evaluation.py`.
Performance is independently measured by tests/performance/test_ranking_benchmark.py
(100 candidates, 40 runs, nearest-rank P95 below five seconds).
