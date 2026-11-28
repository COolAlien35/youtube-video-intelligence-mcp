# Privacy policy for YouTube Video Intelligence

**Phase 6 development edition · 28 November 2026.** The current service runs with synthetic fixtures. Live YouTube access and live playlist writes (`PLAYLIST_WRITES_ENABLED=false`) are disabled. The information below describes the authorized service design and the rights users must have before a live release.

## What the service uses

The service uses the issuer and subject from your verified sign-in to separate your records from other users. Connecting Google links your account to that identity. The authorized design stores the scopes you grant and an encrypted refresh token to maintain your connection. Read access is requested first. Playlist creation requires an additional write scope (requested via incremental consent) and your explicit per-proposal approval of the exact preview via `propose_playlist` and `confirm_execute_playlist`.

With permission, the service can use video and channel metadata, liked videos, subscriptions and playlist items to find related educational material, describe engagement and prepare playlists. For playlist workflows, the service stores proposal snapshots (title, description, visibility, target channel ID, ordered video IDs, constraints, and SHA-256 digest), single-use approval handles, and operation status records (per-item execution state and outcomes for `operation_status`). YouTube does not provide watch history through this workflow. Request identifiers support diagnostics. Credentials, OAuth codes, callback state and raw account payloads must stay out of logs.

## Storage, access and deadlines

Only your authorized operations may use your account data. Platform-wide quotas and compliance determinations are shared. The journal keeps minimal event types, timestamps and evidence references. Account events use an opaque reference with a separate association that operators remove during deletion.

- Unexecuted proposals expire after five minutes. Terminal proposals and completed or failed operation records are removed within 24 hours.
- Stored YouTube API data must be refreshed or deleted within 30 days. Revocation and deletion requests start an earlier deadline.
- The service must purge associated data as soon as possible and within seven calendar days of revocation or a deletion request. Disconnecting stops future authorized access. Deleting local records leaves YouTube-hosted playlists and videos in your YouTube account.

## Account analytics

In the fixture build, engagement analysis caches normalized account signals and selected video details under your verified service identity. These can include channel, category, playlist and video identifiers, durations and source timestamps. The account-signal cache defaults to 24 hours. The API exposes up to 1,000 recent likes; dates on those entries describe video publication. Access tokens remain transient. A disconnect removes this analytics cache immediately, including when remote revocation cannot be confirmed. Other local data subject to a deletion request must be purged within seven calendar days.

## Disconnecting or requesting deletion

The authenticated disconnect and disconnect_google tools revoke and remove the selected account grant, immediately purge its cached account signals, account-data caches and video details, and report whether Google confirmed revocation. The delete_data tool remains a stub in this development build. Contact the deployment operator privately for a receipt and completion confirmation when requesting removal of other associated local records. Keep account identifiers and credentials out of public project issues. See the [deletion guide](data_deletion.md).

You can independently revoke access in [Google Account permissions](https://security.google.com/settings/security/permissions). The live service uses YouTube API Services and is subject to the [YouTube Terms of Service](https://www.youtube.com/t/terms) and [Google Privacy Policy](https://policies.google.com/privacy). Before taking real accounts, the operator must publish a private contact channel and verify the deletion flow.
