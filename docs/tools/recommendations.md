# Recommendations (FR-3)

Call `recommendations` (optionally passing `{"max_results": 10}`, bounded to `1..25`) for an authenticated principal with an active Google grant (`youtube.readonly`).

## Flow & Quota

1. Validates the caller's Google grant, `youtube.readonly` scope, and refresh token before any provider call; unlinked or expired grants return `AUTH_EXPIRED_OR_REVOKED` with a reconnect prompt pointing to `/oauth/google/start`.
2. Acquires the `PrincipalLimiter` workflow slot and reserves `QuotaPlanner` budget before the first provider call.
3. Loads up to `1,000` liked videos (`time_basis: video_published_at`; no `liked_at` or watch-history claims).
4. Builds a pure, token-only `InterestProfile` (`services/profile.py`) deduplicated by canonical ID with equal weight per signal (zero recency weighting). If no usable signals exist, returns `insufficient_data: true` (`insufficient_data_reason: "no_usable_signals"`) without spending `search.list` quota.
5. Gathers up to `50` candidates via `services/candidates.py`, excludes already-liked and unavailable videos, ranks with `VideoRankingEngine`, and sanitizes display/explanation text.

## Disclosures

Every result reports `signals_used`, `duplicates_collapsed`, per-kind `coverage`, `pool_limit` (`50`), `cap_disclosure` (the 1,000-like API cap), `qualifiers`, and explicit `provenance` stating that recommendations are not based on watch history. [Input schema](recommendations.input.schema.json) · [Output schema](recommendations.output.schema.json)
