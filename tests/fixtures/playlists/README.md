# Synthetic playlist scenarios

`candidates.json` covers the exact 1200-second per-video boundary, 1201-second
exclusion, six videos totaling exactly 7200 seconds, missing durations/languages,
`und`, language variants, duplicate canonical IDs, more than ten candidates and
an untrusted injection title. `constraints.json` supplies Demo A limits.
`principals.json` distinguishes an account with a channel from one without;
`lookalikes.json` supplies two deliberately ambiguous playlist summaries.

Rebuild with `python -c "from pathlib import Path; from tests.support.playlist_fixture_builder import build; build(Path('tests/fixtures/playlists'))"`.
These are domain scenarios, not recorded YouTube API traffic. No live data.
