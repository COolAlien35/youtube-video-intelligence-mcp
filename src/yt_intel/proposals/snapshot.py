"""Immutable proposal snapshots and canonical SHA-256 digest calculation."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from yt_intel.common import Principal
    from yt_intel.playlists.constraints import PlaylistConstraints


def _nfc(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, list | tuple):
        return [_nfc(v) for v in value]
    if isinstance(value, dict):
        return {_nfc(k): _nfc(v) for k, v in value.items()}
    return value


@dataclass(frozen=True)
class ProposalSnapshot:
    """Complete immutable specification of a proposed playlist."""

    title: str
    description: str
    privacy: str
    video_ids: tuple[str, ...]
    constraints: PlaylistConstraints
    channel_id: str
    google_sub: str


@dataclass(frozen=True)
class ApprovedSnapshot:
    """Approved, digest-verified snapshot passed to PlaylistExecutor."""

    proposal_id: str
    principal: Principal
    google_sub: str
    channel_id: str
    title: str
    description: str
    privacy: str
    video_ids: tuple[str, ...]
    digest: str


def digest(principal_key: str, snapshot: ProposalSnapshot) -> str:
    """Compute canonical SHA-256 hex digest over normalized snapshot + principal."""
    payload = _nfc(
        {
            "principal_key": principal_key,
            "google_sub": snapshot.google_sub,
            "channel_id": snapshot.channel_id,
            "title": snapshot.title,
            "description": snapshot.description,
            "privacy": snapshot.privacy,
            "video_ids": list(snapshot.video_ids),
            "constraints": asdict(snapshot.constraints),
        }
    )
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
