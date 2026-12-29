"""The Fuel Finder OAuth flow, with the token endpoint faked.

Real credentials are never needed to run these, and never used.
"""

import time

import httpx
import pytest

from app.config import FuelFinderSettings
from app.fuel_finder import FuelFinderClient, FuelFinderError, NotConfigured

SETTINGS = FuelFinderSettings(
    client_id="test-id",
    client_secret="test-secret",
    token_url="https://example.test/token",
    api_base="https://example.test/v1",
    scope="fuelfinder.read",
)


def token_response(payload, status=200):
    def _post(url, **kwargs):
        return httpx.Response(status, json=payload, request=httpx.Request("POST", url))
    return _post


OK_TOKEN = {"access_token": "tok-abc", "token_type": "Bearer", "expires_in": 3600}


# -- configuration ------------------------------------------------------

def test_missing_credentials_names_what_is_missing():
    client = FuelFinderClient(FuelFinderSettings(None, None, None, None, "fuelfinder.read"))

    with pytest.raises(NotConfigured) as exc:
        client.get_token()

    message = str(exc.value)
    assert "FUEL_FINDER_CLIENT_ID" in message
    assert "FUEL_FINDER_CLIENT_SECRET" in message
    assert "FUEL_FINDER_TOKEN_URL" in message


def test_partial_configuration_is_not_configured():
    settings = FuelFinderSettings("id", "secret", None, None, "fuelfinder.read")
    assert settings.is_configured is False
    assert settings.missing() == ["FUEL_FINDER_TOKEN_URL"]


# -- the token flow -----------------------------------------------------

def test_fetches_a_token(monkeypatch):
    monkeypatch.setattr(httpx, "post", token_response(OK_TOKEN))
    assert FuelFinderClient(SETTINGS).get_token() == "tok-abc"


def test_sends_client_credentials_grant(monkeypatch):
    seen = {}

    def _post(url, **kwargs):
        seen["url"] = url
        seen["data"] = kwargs.get("data")
        return httpx.Response(200, json=OK_TOKEN, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", _post)
    FuelFinderClient(SETTINGS).get_token()

    assert seen["url"] == "https://example.test/token"
    assert seen["data"]["grant_type"] == "client_credentials"
    assert seen["data"]["scope"] == "fuelfinder.read"


def test_token_is_cached(monkeypatch):
    calls = []

    def _post(url, **kwargs):
        calls.append(url)
        return httpx.Response(200, json=OK_TOKEN, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", _post)
    client = FuelFinderClient(SETTINGS)
    client.get_token()
    client.get_token()

    assert len(calls) == 1, "the second call should reuse the cached token"


def test_expired_token_is_refetched(monkeypatch):
    calls = []

    def _post(url, **kwargs):
        calls.append(url)
        return httpx.Response(200, json=OK_TOKEN, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", _post)
    client = FuelFinderClient(SETTINGS)
    client.get_token()
    client._expires_at = time.time() - 1   # pretend it aged out
    client.get_token()

    assert len(calls) == 2


def test_token_expires_early_by_the_margin(monkeypatch):
    """A token valid 3600s is treated as valid for 3540s, so it can't die mid-flight."""
    monkeypatch.setattr(httpx, "post", token_response(OK_TOKEN))
    client = FuelFinderClient(SETTINGS)
    before = time.time()
    client.get_token()
    assert client._expires_at <= before + 3600 - 59


def test_rejected_credentials_give_a_useful_message(monkeypatch):
    monkeypatch.setattr(httpx, "post", token_response({"error": "invalid_client"}, status=401))

    with pytest.raises(FuelFinderError) as exc:
        FuelFinderClient(SETTINGS).get_token()

    message = str(exc.value)
    assert "401" in message
    assert "fuelfinder.read" in message      # points at the likely cause
    assert "test environment" in message


def test_response_without_a_token_is_an_error(monkeypatch):
    monkeypatch.setattr(httpx, "post", token_response({"token_type": "Bearer"}))
    with pytest.raises(FuelFinderError, match="no access_token"):
        FuelFinderClient(SETTINGS).get_token()


def test_network_failure_is_wrapped(monkeypatch):
    def _boom(url, **kwargs):
        raise httpx.ConnectError("dns failure")

    monkeypatch.setattr(httpx, "post", _boom)
    with pytest.raises(FuelFinderError, match="Couldn't reach"):
        FuelFinderClient(SETTINGS).get_token()


def test_the_secret_never_appears_in_an_error(monkeypatch):
    """A leaked secret in a stack trace is a leaked secret."""
    def _boom(url, **kwargs):
        raise httpx.ConnectError("failed sending test-secret to host")

    monkeypatch.setattr(httpx, "post", _boom)
    with pytest.raises(FuelFinderError) as exc:
        FuelFinderClient(SETTINGS).get_token()

    assert "test-secret" not in str(exc.value)
    assert "***" in str(exc.value)


# -- authorised requests ------------------------------------------------

class FakeSession:
    """Stands in for the client's pooled httpx.Client."""

    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responder(url, **kwargs)

    def close(self):
        pass


def test_get_sends_the_bearer_token(monkeypatch):
    monkeypatch.setattr(httpx, "post", token_response(OK_TOKEN))

    client = FuelFinderClient(SETTINGS)
    session = FakeSession(
        lambda url, **kw: httpx.Response(200, json={"ok": True}, request=httpx.Request("GET", url))
    )
    client._session = session

    assert client.get("/prices") == {"ok": True}
    assert session.calls[0][1]["headers"]["Authorization"] == "Bearer tok-abc"


def test_get_builds_the_url_from_the_api_base(monkeypatch):
    monkeypatch.setattr(httpx, "post", token_response(OK_TOKEN))

    client = FuelFinderClient(SETTINGS)
    session = FakeSession(
        lambda url, **kw: httpx.Response(200, json=[], request=httpx.Request("GET", url))
    )
    client._session = session

    client.get("/pfs", params={"batch-number": 2})
    url, kwargs = session.calls[0]
    assert url == "https://example.test/v1/pfs"
    assert kwargs["params"] == {"batch-number": 2}


def test_the_session_is_reused_across_requests(monkeypatch):
    """One pooled client, not a fresh TLS handshake per batch."""
    monkeypatch.setattr(httpx, "post", token_response(OK_TOKEN))
    client = FuelFinderClient(SETTINGS)
    assert client.session is client.session


def test_a_401_triggers_one_refresh_and_retry(monkeypatch):
    tokens = ["tok-old", "tok-new"]
    posts, gets = [], []

    def _post(url, **kwargs):
        posts.append(url)
        return httpx.Response(
            200,
            json={"access_token": tokens[len(posts) - 1], "expires_in": 3600},
            request=httpx.Request("POST", url),
        )

    def _get(url, **kwargs):
        gets.append(kwargs["headers"]["Authorization"])
        status = 401 if len(gets) == 1 else 200
        return httpx.Response(status, json={"ok": True}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "post", _post)
    client = FuelFinderClient(SETTINGS)
    client._session = FakeSession(_get)

    assert client.get("/prices") == {"ok": True}
    assert gets == ["Bearer tok-old", "Bearer tok-new"]


def test_a_second_401_gives_up(monkeypatch):
    monkeypatch.setattr(httpx, "post", token_response(OK_TOKEN))
    client = FuelFinderClient(SETTINGS)
    client._session = FakeSession(
        lambda url, **kw: httpx.Response(401, json={}, request=httpx.Request("GET", url))
    )

    with pytest.raises(FuelFinderError, match="401") as exc:
        client.get("/prices")
    assert exc.value.status == 401


def test_missing_api_base_is_reported():
    settings = FuelFinderSettings("id", "secret", "https://example.test/token", None, "s")
    with pytest.raises(NotConfigured, match="FUEL_FINDER_API_BASE"):
        FuelFinderClient(settings).get("/prices")


# -- the response envelope ----------------------------------------------

WRAPPED_TOKEN = {
    "success": True,
    "data": {"access_token": "tok-wrapped", "token_type": "Bearer", "expires_in": 3600},
}


def test_token_is_read_from_the_data_envelope(monkeypatch):
    """The live API returns {"success": true, "data": {...}}."""
    monkeypatch.setattr(httpx, "post", token_response(WRAPPED_TOKEN))
    assert FuelFinderClient(SETTINGS).get_token() == "tok-wrapped"


def test_expiry_is_read_from_the_envelope_too(monkeypatch):
    monkeypatch.setattr(httpx, "post", token_response(WRAPPED_TOKEN))
    client = FuelFinderClient(SETTINGS)
    before = time.time()
    client.get_token()
    after = time.time()
    # 3600 minus the 60s margin, not the 3600 default for a missing value.
    # Bounded by both clock reads: the expiry is set from a time.time() call
    # inside get_token, which is a shade later than `before`.
    assert before + 3540 <= client._expires_at <= after + 3540


def test_an_unwrapped_token_still_works(monkeypatch):
    """The portal's documented example put it at the top level."""
    monkeypatch.setattr(httpx, "post", token_response(OK_TOKEN))
    assert FuelFinderClient(SETTINGS).get_token() == "tok-abc"


def test_unwrap_returns_the_data_member():
    assert FuelFinderClient.unwrap({"success": True, "data": {"a": 1}}) == {"a": 1}
    assert FuelFinderClient.unwrap({"success": True, "data": [1, 2]}) == [1, 2]


def test_unwrap_passes_through_an_unwrapped_body():
    assert FuelFinderClient.unwrap({"a": 1}) == {"a": 1}


def test_a_403_also_triggers_a_token_refresh(monkeypatch):
    """Seen live: the data endpoints answer 403 after rapid fetches, and a
    fresh token clears it. Treated like a 401."""
    posts, gets = [], []

    def _post(url, **kwargs):
        posts.append(url)
        return httpx.Response(
            200,
            json={"access_token": f"tok-{len(posts)}", "expires_in": 3600},
            request=httpx.Request("POST", url),
        )

    def _get(url, **kwargs):
        gets.append(kwargs["headers"]["Authorization"])
        status = 403 if len(gets) == 1 else 200
        return httpx.Response(status, json=[], request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "post", _post)
    client = FuelFinderClient(SETTINGS)
    client._session = FakeSession(_get)

    assert client.get("/pfs") == []
    assert gets == ["Bearer tok-1", "Bearer tok-2"]


def test_a_persistent_403_gives_up_with_a_status(monkeypatch):
    monkeypatch.setattr(httpx, "post", token_response(OK_TOKEN))
    client = FuelFinderClient(SETTINGS)
    client._session = FakeSession(
        lambda url, **kw: httpx.Response(403, json={}, request=httpx.Request("GET", url))
    )

    with pytest.raises(FuelFinderError) as exc:
        client.get("/pfs")
    assert exc.value.status == 403


# -- misconfiguration is named, not guessed -----------------------------

def test_a_url_without_a_scheme_is_caught_and_named(monkeypatch):
    """Seen live on Render: a URL pasted from the address bar loses its
    https://, and httpx's own error does not say which setting is at fault."""
    settings = FuelFinderSettings(
        client_id="id",
        client_secret="secret",
        token_url="www.fuel-finder.service.gov.uk/api/v1/oauth/generate_access_token",
        api_base="https://example.test/v1",
        scope="fuelfinder.read",
    )
    assert settings.malformed() == ["FUEL_FINDER_TOKEN_URL"]

    with pytest.raises(NotConfigured) as exc:
        FuelFinderClient(settings).get_token()
    assert "FUEL_FINDER_TOKEN_URL" in str(exc.value)
    assert "https://" in str(exc.value)


def test_a_bad_api_base_is_caught_too():
    settings = FuelFinderSettings(
        "id", "secret", "https://example.test/token",
        "www.fuel-finder.service.gov.uk/api/v1", "fuelfinder.read",
    )
    assert settings.malformed() == ["FUEL_FINDER_API_BASE"]


def test_good_urls_are_not_flagged():
    assert SETTINGS.malformed() == []
    assert SETTINGS.problems() == []


def test_problems_lists_missing_and_malformed_together():
    settings = FuelFinderSettings(None, "secret", "example.test/token", None, "s")
    problems = " ".join(settings.problems())
    assert "FUEL_FINDER_CLIENT_ID is not set" in problems
    assert "FUEL_FINDER_TOKEN_URL has no http" in problems


# -- a slow batch must not lose the whole refresh -----------------------

def test_a_timeout_is_retried_and_then_succeeds():
    """Seen in production: the API slowed from a 3.5s full fetch to 87s, and
    one timed-out batch out of 34 threw away the other 33."""
    calls = {"n": 0}

    class FlakySession:
        def get(self, url, params=None, headers=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise httpx.ReadTimeout("too slow")
            return httpx.Response(
                200, json=[{"node-id": "1"}],
                request=httpx.Request("GET", url),
            )

    client = FuelFinderClient(SETTINGS)
    client._session = FlakySession()
    client._token = "cached"
    client._expires_at = time.time() + 3600

    import app.fuel_finder as ff
    original = ff.TIMEOUT_BACKOFF_SECONDS
    ff.TIMEOUT_BACKOFF_SECONDS = 0
    try:
        body = client.get("/pfs", {"batch-number": 1})
    finally:
        ff.TIMEOUT_BACKOFF_SECONDS = original

    assert body == [{"node-id": "1"}]
    assert calls["n"] == 2, "should have retried once and then succeeded"


def test_persistent_timeouts_eventually_give_up_with_a_clear_error():
    class DeadSession:
        def get(self, url, params=None, headers=None):
            raise httpx.ReadTimeout("gone")

    client = FuelFinderClient(SETTINGS)
    client._session = DeadSession()
    client._token = "cached"
    client._expires_at = time.time() + 3600

    import app.fuel_finder as ff
    original = ff.TIMEOUT_BACKOFF_SECONDS
    ff.TIMEOUT_BACKOFF_SECONDS = 0
    try:
        with pytest.raises(FuelFinderError) as exc:
            client.get("/pfs", {"batch-number": 1})
    finally:
        ff.TIMEOUT_BACKOFF_SECONDS = original

    assert "timed out" in str(exc.value)
    assert "attempts" in str(exc.value)
