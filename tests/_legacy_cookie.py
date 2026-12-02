"""Construct fixed-expiry native pairing cookies issued by older servers."""

import hashlib
import hmac


def legacy_session_cookie(
    token: str, device_id: str, expires: int, *, nonce: str = "a" * 32
) -> str:
    """Build an old fixed-expiry cookie for compatibility tests and fixtures."""
    payload = f"{expires}.{device_id}.{nonce}"
    signature = hmac.new(token.encode("utf-8"), payload.encode("ascii"), hashlib.sha256)
    return f"{payload}.{signature.hexdigest()}"
