"""PocketID follow-up: LDAP sync and the one-time passkey link."""

from __future__ import annotations

import json
import logging

import pytest

from app import pocketid
from app.pocketid import create_passkey_link
from tests.conftest import make_config

SYNC = ("POST", pocketid.SYNC_PATH, None)


def pocketid_config(tmp_path, **overrides):
    overrides.setdefault("pocketid_url", "http://10.0.0.5:1411")
    overrides.setdefault("pocketid_api_key", "pid-test-key")
    return make_config(tmp_path, **overrides)


class FakePocketID:
    """Answers the calls create_passkey_link makes and records them."""

    def __init__(self, users=None, passkeys=(), fail_on=""):
        if users is None:
            users = [
                {"id": "u-2", "username": "alice2", "ldapId": "alice2"},
                {"id": "u-1", "username": "alice", "ldapId": "alice", "isAdmin": False},
            ]
        self.users = users
        self.passkeys = list(passkeys)
        self.fail_on = fail_on
        self.calls = []

    def __call__(self, method, path, body):
        self.calls.append((method, path, body))
        if self.fail_on and self.fail_on in path:
            raise OSError("network down")
        if path == pocketid.SYNC_PATH:
            return None
        if path.startswith("/api/users?"):
            return {"data": self.users}
        if path.endswith("/webauthn-credentials"):
            return self.passkeys
        if path.endswith("/one-time-access-token"):
            return {"token": "ABCDEFGHJKLM"}
        if path == "/.well-known/openid-configuration":
            return {"issuer": "https://id.example.com"}
        raise AssertionError(f"unexpected call {method} {path}")

    @property
    def issued(self):
        return [path for _, path, _ in self.calls if path.endswith("/one-time-access-token")]


def test_link_for_new_user_uses_the_public_address(tmp_path):
    api = FakePocketID()
    link = create_passkey_link(pocketid_config(tmp_path), "alice", call=api)
    assert link == "https://id.example.com/lc/ABCDEFGHJKLM?redirect=/settings/account"
    assert api.calls[0] == SYNC  # the user must exist before the lookup
    assert ("POST", "/api/users/u-1/one-time-access-token", {"ttl": "16m"}) in api.calls


@pytest.mark.parametrize("missing", ["pocketid_url", "pocketid_api_key"])
def test_disabled_without_configuration(tmp_path, missing):
    api = FakePocketID()
    assert create_passkey_link(pocketid_config(tmp_path, **{missing: ""}), "alice", api) == ""
    assert api.calls == []


@pytest.mark.parametrize(
    "users",
    [
        [],
        [{"id": "u-2", "username": "alice2", "ldapId": "alice2"}],
        [{"id": "u-1", "username": "alice", "ldapId": None}],
        [{"id": "u-1", "username": "alice", "ldapId": "alice", "isAdmin": True}],
    ],
    ids=["absent", "other name", "local account", "admin"],
)
def test_no_link_for_another_account(tmp_path, users):
    api = FakePocketID(users=users)
    assert create_passkey_link(pocketid_config(tmp_path), "alice", api) == ""
    assert api.issued == []


def test_no_link_when_the_account_already_has_a_passkey(tmp_path):
    api = FakePocketID(passkeys=[{"id": "pk-1"}])
    assert create_passkey_link(pocketid_config(tmp_path), "alice", api) == ""
    assert api.issued == []


@pytest.mark.parametrize(
    "path", ["sync-ldap", "/api/users?", "webauthn", "one-time", "openid-configuration"]
)
def test_failures_are_logged_and_give_no_link(tmp_path, caplog, path):
    with caplog.at_level(logging.WARNING):
        link = create_passkey_link(pocketid_config(tmp_path), "alice", FakePocketID(fail_on=path))
    assert link == ""
    assert "http://10.0.0.5:1411" in caplog.text
    assert "pid-test-key" not in caplog.text


@pytest.mark.parametrize(
    ("body", "answer", "expected"),
    [(None, b"", None), ({"ttl": "16m"}, b'{"token": "x"}', {"token": "x"})],
)
def test_http_call(monkeypatch, body, answer, expected):
    seen = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return answer

    def fake_urlopen(request, timeout=None):
        # urllib stores "X-API-Key" as "X-api-key".
        seen.append((request.full_url, request.get_method(), request.data,
                     request.headers.get("X-api-key"), timeout))
        return FakeResponse()

    monkeypatch.setattr(pocketid.urllib.request, "urlopen", fake_urlopen)
    assert pocketid._api("https://id.example.com", "k")("POST", "/api/x", body) == expected
    data = None if body is None else json.dumps(body).encode()
    assert seen == [("https://id.example.com/api/x", "POST", data, "k", pocketid.TIMEOUT_SECONDS)]
