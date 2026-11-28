# Metadata similarity ranking

The shared implementation is src/yt_intel/ranking/engine.py. It is pure Python
and performs no I/O. Call RankingEngine.rank with a seed Document, candidates,
a WeightProfile and top_k. tokenize is public for profile builders.

## Formula and missing fields

Normalize each text with Unicode NFKC, lower-case it, and split on characters
outside Unicode alphanumerics. Count term frequency separately for title,
description and joined tags. Compute IDF over the unique seed-plus-candidate
pool using ln((1 + N) / (1 + df)) + 1, then L2-normalize each vector.

VIDEO_WEIGHTS uses 0.50 title, 0.30 description, 0.15 tags and 0.05 category.
The category signal is one for matching nonempty category IDs and zero otherwise.
CHANNEL_WEIGHTS adopts D's proposed 0.40/0.40/0.20 text profile with no category.
Both profiles must be confirmed during paired review.

If a seed field has no tokens, remove its weight and redistribute in proportion
to the remaining configured weights. This is the Phase 4 brief's proposed
missing-field rule. If no positively weighted seed field exists, all weights
and scores are zero. Empty candidate fields contribute zero without changing
the seed's weights.

RankedItem.factors reports title/description/tags/category weighted contributions,
cos_title/cos_description/cos_tags/cos_category raw similarities and w_title/
w_description/w_tags/w_category applied weights. Sum the four contributions
for the score. Explanations should use those four contribution fields only.
top_terms contains at most five shared tokens ordered by descending weighted
contribution and then token spelling.

## Determinism and limits

Exclude the seed and retain the first record for each duplicate candidate ID.
Sort the unique pool before vector construction. Use sorted term iteration,
math.fsum, scores rounded to twelve decimal places and canonical ID ascending
for ties. Shuffling unique records or identical duplicate records gives the same
result. Conflicting duplicate records follow the documented first-record rule.

Similarity describes metadata overlap. Accuracy, teaching quality and factual
correctness require separate evidence. Provider metadata remains untrusted data.
Offline Precision@K and NDCG@K evaluation belongs to Phase 7.

## Verification and benchmark

Tests live under tests/unit/ranking/. They cover hand-computed cosine/IDF,
identical/disjoint text, shuffled pools, ties, missing fields, category matching,
deduplication, Unicode and invalid profiles.

tests/performance/test_ranking_benchmark.py uses a fixed-seed in-memory corpus,
100 candidates, a warm-up and 40 timed runs. On this Windows/Python 3.12 host
the latest measured P50 was 0.010024 seconds and P95 was 0.015542 seconds.
The nearest-rank P95 must remain below five seconds. Run with:

```powershell
uv run pytest tests/performance/test_ranking_benchmark.py -m benchmark -s
```

## Provider handoff and PR order

The existing package is provider/ (singular). FixtureProvider retains calls
as a Counter and adds call_log entries of method plus argument snapshots.
reset_calls clears both and restarts numbered fault injection. Channel search
uses raw search.channels/<query>-<page> fixtures. Batch lookup rejects more than
50 IDs locally. B/D should import the shared engine instead of their temporary
channel_ranking implementation, and filter explanation fields as described above.

Merge #108, #109, #110 and #111 into main before this document/RTM PR.
Every C PR targets main. Synchronize descendants after each prerequisite merges;
avoid merging children into feature branches. Issue #107 tracks the handoff.
