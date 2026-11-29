"""Critical stored-token rejection paths found by branch coverage."""

import pytest

from yt_intel.common import AppError, Principal
from yt_intel.security.crypto import EncryptedBlob, KeyRing, decrypt_token, encrypt_token


@pytest.mark.parametrize("keys,active", [({}, 1), ({0: b"x" * 32}, 0), ({-1: b"x" * 32}, -1)])
def test_invalid_keyring_versions_fail_closed(keys, active):
    with pytest.raises(ValueError):
        KeyRing(keys, active_version=active)


@pytest.mark.parametrize(
    "nonce,ciphertext,version", [(b"short", b"x", 1), (b"x" * 12, b"", 1), (b"x" * 12, b"x", 2)]
)
def test_malformed_blob_or_unknown_key_never_returns_plaintext(nonce, ciphertext, version):
    with pytest.raises(AppError):
        decrypt_token(
            EncryptedBlob(version, nonce, ciphertext),
            principal=Principal("FAKE_issuer", "FAKE_user"),
            keyring=KeyRing({1: b"x" * 32}, active_version=1),
        )


def test_empty_token_cannot_be_encrypted():
    with pytest.raises(ValueError):
        encrypt_token(
            "",
            principal=Principal("FAKE_issuer", "FAKE_user"),
            keyring=KeyRing({1: b"x" * 32}, active_version=1),
        )
