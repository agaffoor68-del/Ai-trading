"""Process-local Fyers authentication state shared by startup, WebSocket and status API.

Fyers tokens expire daily at 06:30 IST.  When a restart happens with an expired
token, the WebSocket must not spawn a reconnecting SDK thread.  We flip this
flag once (with de-duplicated logging) so the status endpoint can immediately
tell the frontend to show the "Reconnect Fyers" button instead of the backend
spamming authentication errors on every poll/restart.

Only the helpers below should mutate the state: importing ``is_fyers_auth_valid``
directly would capture a stale boolean value.
"""

import logging

logger = logging.getLogger(__name__)

# Public global state.
is_fyers_auth_valid: bool = True
fyers_auth_invalid_reason: str | None = None


def mark_fyers_auth_invalid(reason: str) -> None:
    """Mark Fyers auth invalid, logging the reason only when it changes."""
    global is_fyers_auth_valid, fyers_auth_invalid_reason
    if not is_fyers_auth_valid and fyers_auth_invalid_reason == reason:
        return
    is_fyers_auth_valid = False
    fyers_auth_invalid_reason = reason
    logger.warning("Fyers auth invalid: %s", reason)


def mark_fyers_auth_valid() -> None:
    """Clear a previous auth failure (fresh token or successful validation)."""
    global is_fyers_auth_valid, fyers_auth_invalid_reason
    if is_fyers_auth_valid and fyers_auth_invalid_reason is None:
        return
    is_fyers_auth_valid = True
    fyers_auth_invalid_reason = None
    logger.info("Fyers auth state restored to valid")


def get_fyers_auth_state() -> dict:
    """Snapshot exposed by ``/api/v1/fyers/status`` and ``/api/fyers/status``."""
    return {
        "is_fyers_auth_valid": is_fyers_auth_valid,
        "reason": fyers_auth_invalid_reason,
        "reconnect_required": not is_fyers_auth_valid,
    }


__all__ = [
    "get_fyers_auth_state",
    "is_fyers_auth_valid",
    "mark_fyers_auth_invalid",
    "mark_fyers_auth_valid",
]
