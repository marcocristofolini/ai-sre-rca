from __future__ import annotations

import base64
import hashlib
from cryptography.fernet import Fernet, InvalidToken


_ENC_PREFIX = "enc:v1:"


def _derive_fernet_key(master_key: str) -> bytes:
    digest = hashlib.sha256(master_key.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def secret_fingerprint(secret: str) -> str:
    """Return a non-reversible short SHA-256 fingerprint safe for display/audit."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()[:12]


def encrypt_secret(plaintext: str, master_key: str | None) -> str:
    """Encrypt a secret using Fernet when a master key is configured.

    When master_key is empty (local/demo mode), returns plaintext unchanged.
    """
    if not master_key:
        return plaintext
    token = Fernet(_derive_fernet_key(master_key)).encrypt(plaintext.encode("utf-8"))
    return f"{_ENC_PREFIX}{token.decode('ascii')}"


def decrypt_secret(stored: str, master_key: str | None) -> str:
    """Decrypt a stored secret, failing closed if encrypted without a valid key."""
    if not stored.startswith(_ENC_PREFIX):
        return stored
    if not master_key:
        raise RuntimeError(
            "CONTROL_PLANE_ENCRYPTION_KEY is required to decrypt stored secrets"
        )
    token = stored[len(_ENC_PREFIX):].encode("ascii")
    try:
        return Fernet(_derive_fernet_key(master_key)).decrypt(token).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError("Stored secret could not be decrypted with current key") from exc
