"""Optional PocketID follow-up when an account is created.

PocketID (with LDAP enabled) imports LDAP users on startup and hourly only,
and it signs people in with passkeys, not with their LLDAP password. When
POCKETID_URL and POCKETID_API_KEY are configured, the backend syncs the new
user right after registration and asks for a one-time login link that opens
the page where they add their first passkey.

A PocketID outage must never fail a registration: every error is logged and
results in no link. The hourly sync still imports the user. Standard library
only.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlencode

if TYPE_CHECKING:
    from .config import Config

logger = logging.getLogger(__name__)

SYNC_PATH = "/api/application-configuration/sync-ldap"
TIMEOUT_SECONDS = 5
# PocketID issues 6-character codes up to 15 minutes and 12-character ones
# above that. The code sits in a URL, so take the long format.
LINK_TTL = "16m"

ApiCall = Callable[[str, str, "dict | None"], Any]


def create_passkey_link(config: Config, username: str, call: ApiCall | None = None) -> str:
    """Sync the new user and return their one-time passkey setup link.

    Returns "" when PocketID is not configured, fails, or does not hold a
    fresh account under that name. `call(method, path, body)` is injectable
    for tests.
    """
    if not config.pocketid_url or not config.pocketid_api_key:
        return ""
    call = call or _api(config.pocketid_url, config.pocketid_api_key)
    try:
        call("POST", SYNC_PATH, None)
        query = urlencode({"search": username, "pagination[limit]": 100})
        users = call("GET", f"/api/users?{query}", None)["data"]
        user = next((u for u in users if u["username"] == username), None)
        # The link signs its holder in. Only give it for the account that was
        # just imported from LLDAP, never for one that is already in use.
        if user is None or not user.get("ldapId") or user.get("isAdmin"):
            logger.warning("PocketID has no new LDAP user %s; no passkey link", username)
            return ""
        user_path = f"/api/users/{quote(user['id'], safe='')}"
        if call("GET", f"{user_path}/webauthn-credentials", None):
            logger.warning("PocketID user %s already has a passkey; no link", username)
            return ""
        token = call("POST", f"{user_path}/one-time-access-token", {"ttl": LINK_TTL})["token"]
        # POCKETID_URL may be an internal address; the issuer is the public one.
        issuer = call("GET", "/.well-known/openid-configuration", None)["issuer"].rstrip("/")
        return f"{issuer}/lc/{quote(token, safe='')}?redirect=/settings/account"
    except Exception:  # failures are logged, never raised
        logger.warning("PocketID follow-up at %s failed", config.pocketid_url, exc_info=True)
        return ""


def _api(url: str, api_key: str) -> ApiCall:
    def call(method: str, path: str, body: dict | None) -> Any:
        headers = {"X-API-Key": api_key}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(  # noqa: S310 - operator-configured URL
            f"{url}{path}", data=data, headers=headers, method=method
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            content = response.read()
        return json.loads(content) if content else None

    return call
