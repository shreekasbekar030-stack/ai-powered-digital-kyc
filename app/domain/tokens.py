"""Applicant tokens. The raw token is returned once. The database stores a hash."""

import hashlib
import hmac
import secrets

_DUMMY_HASH = "0" * 64


def new_access_token() -> str:
    """32 URL-safe random bytes, encoded for an Authorization header."""
    return secrets.token_urlsafe(32)


def new_reference_code() -> str:
    return "KYC-" + secrets.token_hex(3).upper()


def hash_access_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def access_token_matches(stored_hash: str | None, presented_token: str) -> bool:
    """Compare hashes in constant time. A missing row still runs the comparison."""
    presented_hash = hash_access_token(presented_token)
    candidate = stored_hash if stored_hash is not None else _DUMMY_HASH
    if len(candidate) != len(presented_hash):
        return False
    matched = hmac.compare_digest(candidate, presented_hash)
    return bool(stored_hash is not None and matched)
