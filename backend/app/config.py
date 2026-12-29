"""Application configuration loaded from environment variables.

Fails fast at startup: any missing or malformed value raises ConfigError so a
misconfigured deployment never serves traffic.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlparse

_RATE_LIMIT_RE = re.compile(r"^\d+\s+per\s+(second|minute|hour|day)$", re.IGNORECASE)
# scheme://host[:port] — no paths, no wildcards.
_ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9.\-]+(?::\d+)?$")
# Subpaths in BASE_URL (e.g. https://host/signup) — link-safe characters only.
_BASE_PATH_RE = re.compile(r"^[A-Za-z0-9._~/-]*$")
# A path on the signup host: the bundled nginx CSP only allows same-origin media.
_LOGIN_VIDEO_RE = re.compile(r"^/(?!/)(?:[A-Za-z0-9._~/-]|\{lang\})+$")

# Arbitrary floor for generated secrets: 32 chars of base64 ≈ 190 bits.
_MIN_SECRET_LENGTH = 32


class ConfigError(Exception):
    """Raised when the environment configuration is invalid or incomplete."""


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is required")
    return value


def _secret(env: Mapping[str, str], name: str) -> str:
    value = _required(env, name)
    if len(value) < _MIN_SECRET_LENGTH:
        raise ConfigError(
            f"{name} must be at least {_MIN_SECRET_LENGTH} characters of random data "
            f"(generate with: python -c \"import secrets; print(secrets.token_urlsafe(32))\")"
        )
    return value


def _int_in_range(
    env: Mapping[str, str], name: str, default: int, minimum: int, maximum: int
) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from None
    if not minimum <= value <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}, got {value}")
    return value


def _rate_limit(env: Mapping[str, str], name: str, default: str) -> str:
    raw = env.get(name, "").strip() or default
    if not _RATE_LIMIT_RE.match(raw):
        raise ConfigError(
            f"{name} must look like '20 per minute' (second/minute/hour/day), got {raw!r}"
        )
    return raw


@dataclass(frozen=True)
class Config:
    """Immutable runtime configuration for the backend."""

    base_url: str
    ldap_url: str
    ldap_admin_dn: str
    ldap_admin_password: str
    ldap_base_dn: str
    ldap_allow_insecure: bool
    internal_api_key: str
    flask_secret_key: str
    cors_allowed_origins: tuple[str, ...]
    code_expiry_minutes: int
    max_failed_attempts: int
    rate_limit_validate: str
    rate_limit_submit: str
    database_path: str
    max_upload_mb: int
    proxy_trusted_count: int
    # Optional path (inside the container) to a CA bundle/PEM used to verify
    # the LLDAP certificate — e.g. an internal CA or LLDAP's own self-signed
    # cert. Empty = system trust store (Python also honors SSL_CERT_FILE).
    ldap_ca_cert: str = ""
    # LLDAP's GraphQL API (group membership must go through it; the LDAP
    # interface cannot modify groups). Derived from LDAP_URL (same host,
    # port 17170) when empty. Admin login user defaults to the uid in
    # LDAP_ADMIN_DN.
    lldap_http_url: str = ""
    lldap_admin_user: str = ""
    # Optional: shown to users ("<Platform> account created") and used in
    # Telegram registration notifications. Empty = generic wording.
    platform_name: str = ""
    # Optional: absolute URL the final screen links to (empty = no link).
    redirect_url: str = ""
    # Optional: path of a login video on the signup host, shown on the final
    # screen. "{lang}" becomes the interface language (en, fr).
    login_video_url: str = ""
    # Optional: when both are set, the backend messages the admin chats on
    # every successful registration (same token/IDs as the bot service).
    telegram_bot_token: str = ""
    telegram_admin_ids: frozenset[int] = frozenset()
    # Optional: when both are set, the backend asks PocketID to re-sync its
    # LDAP users right after a successful registration (PocketID otherwise
    # only syncs on startup and hourly) and gives the new user a one-time
    # link to add a passkey. The key is an admin API key created
    # in PocketID at /settings/admin/api-keys.
    pocketid_url: str = ""
    pocketid_api_key: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Config:
        env = os.environ if env is None else env

        base_url = _required(env, "BASE_URL")
        parsed = urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ConfigError(f"BASE_URL must be an absolute http(s) URL, got {base_url!r}")
        if parsed.query or parsed.fragment:
            raise ConfigError("BASE_URL must not contain a query string or fragment")
        base_path = parsed.path.rstrip("/")
        if not _BASE_PATH_RE.fullmatch(base_path):
            raise ConfigError(
                "BASE_URL path may only contain letters, digits, dots, underscores, "
                "hyphens and slashes"
            )
        # Keep an optional subpath (https://host/signup); trailing slash removed.
        base_url = f"{parsed.scheme}://{parsed.netloc}{base_path}"

        ldap_url = _required(env, "LDAP_URL").rstrip("/")
        parsed = urlparse(ldap_url)
        if parsed.scheme not in ("ldap", "ldaps") or not parsed.netloc:
            raise ConfigError(f"LDAP_URL must be an ldap(s)://host:port URL, got {ldap_url!r}")

        ldap_ca_cert = env.get("LDAP_CA_CERT", "").strip()
        if ldap_ca_cert and not os.path.isfile(ldap_ca_cert):
            raise ConfigError(f"LDAP_CA_CERT file not found: {ldap_ca_cert!r}")

        lldap_http_url = env.get("LLDAP_HTTP_URL", "").strip().rstrip("/")
        if lldap_http_url:
            parsed = urlparse(lldap_http_url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ConfigError(
                    f"LLDAP_HTTP_URL must be an absolute http(s) URL, got {lldap_http_url!r}"
                )

        raw_origins = env.get("CORS_ALLOWED_ORIGINS", "").strip()
        origins: tuple[str, ...] = ()
        if raw_origins:
            parts = [o.strip() for o in raw_origins.split(",") if o.strip()]
            for origin in parts:
                if origin == "*":
                    raise ConfigError(
                        "CORS_ALLOWED_ORIGINS must not contain '*' in production; "
                        "list explicit origins (or leave empty for same-origin deployments)"
                    )
                if not _ORIGIN_RE.match(origin):
                    raise ConfigError(
                        f"CORS_ALLOWED_ORIGINS contains an invalid origin: {origin!r}"
                    )
            origins = tuple(parts)

        platform_name = env.get("PLATFORM_NAME", "").strip()
        if len(platform_name) > 64 or any(ord(ch) < 32 for ch in platform_name):
            raise ConfigError("PLATFORM_NAME must be 0-64 printable characters")

        redirect_url = env.get("REDIRECT_URL", "").strip()
        if redirect_url:
            parsed = urlparse(redirect_url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ConfigError(
                    f"REDIRECT_URL must be an absolute http(s) URL, got {redirect_url!r}"
                )

        login_video_url = env.get("LOGIN_VIDEO_URL", "").strip()
        if login_video_url and not _LOGIN_VIDEO_RE.fullmatch(login_video_url):
            raise ConfigError(
                "LOGIN_VIDEO_URL must be an absolute path on the signup host, "
                f"got {login_video_url!r}"
            )

        pocketid_url = env.get("POCKETID_URL", "").strip().rstrip("/")
        if pocketid_url:
            parsed = urlparse(pocketid_url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ConfigError(
                    f"POCKETID_URL must be an absolute http(s) URL, got {pocketid_url!r}"
                )
        pocketid_api_key = env.get("POCKETID_API_KEY", "").strip()
        if bool(pocketid_url) != bool(pocketid_api_key):
            raise ConfigError(
                "POCKETID_URL and POCKETID_API_KEY must be set together "
                "(leave both empty to disable the PocketID sync trigger)"
            )

        raw_notify_ids = env.get("TELEGRAM_ADMIN_IDS", "").strip()
        notify_ids: frozenset[int] = frozenset()
        if raw_notify_ids:
            try:
                notify_ids = frozenset(
                    int(part.strip()) for part in raw_notify_ids.split(",") if part.strip()
                )
            except ValueError:
                raise ConfigError(
                    "TELEGRAM_ADMIN_IDS must be comma-separated numeric Telegram user IDs"
                ) from None

        return cls(
            base_url=base_url,
            ldap_url=ldap_url,
            ldap_admin_dn=_required(env, "LDAP_ADMIN_DN"),
            ldap_admin_password=_required(env, "LDAP_ADMIN_PASSWORD"),
            ldap_base_dn=_required(env, "LDAP_BASE_DN"),
            ldap_allow_insecure=env.get("LDAP_ALLOW_INSECURE", "false").strip().lower()
            in ("1", "true", "yes"),
            internal_api_key=_secret(env, "INTERNAL_API_KEY"),
            flask_secret_key=_secret(env, "FLASK_SECRET_KEY"),
            cors_allowed_origins=origins,
            code_expiry_minutes=_int_in_range(env, "CODE_EXPIRY_MINUTES", 0, 0, 525600),
            max_failed_attempts=_int_in_range(env, "MAX_FAILED_ATTEMPTS", 5, 1, 100),
            rate_limit_validate=_rate_limit(env, "RATE_LIMIT_VALIDATE", "20 per minute"),
            rate_limit_submit=_rate_limit(env, "RATE_LIMIT_SUBMIT", "5 per minute"),
            database_path=_required(env, "DATABASE_PATH"),
            max_upload_mb=_int_in_range(env, "MAX_UPLOAD_MB", 2, 1, 16),
            proxy_trusted_count=_int_in_range(env, "PROXY_TRUSTED_COUNT", 1, 0, 10),
            platform_name=platform_name,
            redirect_url=redirect_url,
            login_video_url=login_video_url,
            telegram_bot_token=env.get("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_admin_ids=notify_ids,
            ldap_ca_cert=ldap_ca_cert,
            lldap_http_url=lldap_http_url,
            lldap_admin_user=env.get("LLDAP_ADMIN_USER", "").strip(),
            pocketid_url=pocketid_url,
            pocketid_api_key=pocketid_api_key,
        )
