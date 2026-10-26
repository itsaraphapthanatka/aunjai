"""
Shared-secret guard for the MAAC data API (BUG-045).

Every endpoint that returns contact data, tags, performance numbers or the
system settings (which hold the CrescLab API token and webhook secret), and
every endpoint that changes settings or starts a sync, depends on
``require_api_key``. Callers send the key in the ``X-API-Key`` header.

Rollout safety: when ``MAAC_API_KEY`` is unset or empty the guard lets every
request through and logs a warning once per process, so deploying this code
before the key exists changes nothing. Set the key only after every caller
(Aunjai ContactSync, the /admin dashboard) sends it.

The key is read from the environment on each request, so tests can change it
and a restart picks up a new value from .env (load_dotenv in maac_middleware).
"""
import hmac
import logging
import os
from typing import Optional

from fastapi import Header, HTTPException

logger = logging.getLogger("MAAC-Web-Middleware")

API_KEY_ENV = "MAAC_API_KEY"

_warned_unset = False


def _expected_key() -> str:
    return (os.getenv(API_KEY_ENV) or "").strip()


def warn_if_unset() -> None:
    """Log one warning per process while the API is still open."""
    global _warned_unset
    if _expected_key() or _warned_unset:
        return
    _warned_unset = True
    logger.warning(
        "%s is not set: /api/contacts, /api/tags, /api/performance, /api/settings "
        "and /sync/* are open to anyone (BUG-045). Set it in .env and restart.",
        API_KEY_ENV,
    )


async def require_api_key(x_api_key: Optional[str] = Header(None)) -> None:
    expected = _expected_key()
    if not expected:
        warn_if_unset()
        return
    supplied = (x_api_key or "").strip()
    # compare_digest on bytes: constant time, and safe for non-ASCII input
    if not supplied or not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid X-API-Key",
            headers={"WWW-Authenticate": "ApiKey"},
        )
