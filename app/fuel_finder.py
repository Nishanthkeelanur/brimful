"""Fuel Finder API client: OAuth 2.0 client credentials.

The flow, from the developer portal:

    POST <token_url>
    Content-Type: application/x-www-form-urlencoded
    grant_type=client_credentials&client_id=...&client_secret=...&scope=fuelfinder.read

    -> { "access_token": "...", "token_type": "Bearer", "expires_in": 3600 }

Then `Authorization: Bearer <token>` on each request. A missing, expired or
invalid token gives 401.

Tokens last about an hour, so they are cached and reused. Fetching a token
per request would be slow and would burn rate limit for nothing.

The secret never leaves this process. It is read from .env, sent only to the
token endpoint, and never logged - see `_redact`.
"""

from __future__ import annotations

import logging
import time

import httpx

from app.config import FuelFinderSettings, load_settings

log = logging.getLogger(__name__)

# 15s was too tight on a free host waking from sleep, and 30s was still too
# tight when the API itself slowed down: a full price fetch went from 3.5s
# to 87s in a single morning. A generous timeout costs nothing when the API
# is healthy, because a healthy response returns immediately.
TIMEOUT_SECONDS = 60.0
# Refresh slightly early, so a token can't expire mid-flight.
EXPIRY_MARGIN_SECONDS = 60

# Fuel Finder allows 100 requests a minute and one concurrent request per
# client, and answers 429 when you exceed that. A full fetch is ~34 requests
# in a burst, so we are inside the limit, but a retry costs nothing to add
# and a 429 should never take the whole refresh down.
RATE_LIMIT_RETRIES = 3
RATE_LIMIT_BACKOFF_SECONDS = 5

# A slow batch must not throw away a whole refresh. Fetching every station
# takes dozens of requests, so one timeout out of 34 would otherwise lose
# the other 33 and leave visitors on sample data.
TIMEOUT_RETRIES = 2
TIMEOUT_BACKOFF_SECONDS = 3


class FuelFinderError(RuntimeError):
    """Something went wrong talking to Fuel Finder.

    `status` carries the HTTP status where there was one, so callers can
    branch on it instead of matching on the message text. A 404 from a batch
    endpoint means "no more batches", which is not really an error.
    """

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class NotConfigured(FuelFinderError):
    """Credentials or the token URL are missing from .env."""


def _redact(text: str, settings: FuelFinderSettings) -> str:
    """Strip credentials out of anything headed for a log or an error."""
    for secret in (settings.client_secret, settings.client_id):
        if secret:
            text = text.replace(secret, "***")
    return text


class FuelFinderClient:
    """Holds a cached access token and uses it to call the API."""

    def __init__(self, settings: FuelFinderSettings | None = None):
        self.settings = settings or load_settings()
        self._token: str | None = None
        self._expires_at: float = 0.0
        self._session: httpx.Client | None = None

    @property
    def session(self) -> httpx.Client:
        """A pooled client, so the ~34 batch requests share one connection.

        Without this each request pays for its own TLS handshake, which
        tripled a full fetch from roughly 20 seconds to over a minute.
        """
        if self._session is None:
            self._session = httpx.Client(
                timeout=TIMEOUT_SECONDS,
                headers={"User-Agent": "brimful/0.1 (portfolio project)"},
                limits=httpx.Limits(max_keepalive_connections=4, max_connections=8),
            )
        return self._session

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None

    # -- tokens ---------------------------------------------------------

    def _token_is_fresh(self) -> bool:
        return bool(self._token) and time.time() < self._expires_at

    def get_token(self, force_refresh: bool = False) -> str:
        """A valid access token, from cache when possible."""
        if not force_refresh and self._token_is_fresh():
            return self._token

        settings = self.settings
        problems = settings.problems()
        if problems:
            raise NotConfigured(
                "Fuel Finder is not configured properly: "
                + "; ".join(problems)
                + ". Check your .env file, or the environment variables on "
                "your host - see the README."
            )

        try:
            response = httpx.post(
                settings.token_url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": settings.client_id,
                    "client_secret": settings.client_secret,
                    "scope": settings.scope,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=TIMEOUT_SECONDS,
            )
        except httpx.HTTPError as exc:
            raise FuelFinderError(
                f"Couldn't reach the Fuel Finder token endpoint: {_redact(str(exc), settings)}"
            ) from None  # from None: the original may carry the request body.

        if response.status_code in (400, 401, 403):
            # Wrong credentials, wrong scope, or test keys against production.
            raise FuelFinderError(
                f"Fuel Finder rejected the credentials ({response.status_code}). "
                "Check the client ID and secret, that the scope is "
                f"'{settings.scope}', and that test keys are going to the test "
                "environment.",
                status=response.status_code,
            )
        if response.status_code >= 400:
            raise FuelFinderError(
                f"Fuel Finder token request failed ({response.status_code}).",
                status=response.status_code,
            )

        body = response.json()

        # Fuel Finder wraps its payload: {"success": true, "data": {...}}.
        # The portal's own example showed the token at the top level, so
        # accept either shape rather than depending on which is current.
        payload = body.get("data") if isinstance(body.get("data"), dict) else body
        token = payload.get("access_token")
        if not token:
            raise FuelFinderError("Token response contained no access_token.")

        # Default to 3600s if the server doesn't say, as the portal example does.
        expires_in = int(payload.get("expires_in", 3600))
        self._token = token
        self._expires_at = time.time() + max(expires_in - EXPIRY_MARGIN_SECONDS, 0)
        return token

    # -- requests -------------------------------------------------------

    @staticmethod
    def unwrap(body: dict) -> dict:
        """Return the payload from Fuel Finder's {"success", "data"} envelope.

        Responses that are not wrapped come back untouched.
        """
        data = body.get("data")
        return data if isinstance(data, (dict, list)) else body

    def _get_with_retry(self, url: str, params: dict | None, token: str):
        """GET, retrying a timeout instead of losing the whole refresh.

        Fetching every station takes dozens of requests. One slow batch out of
        34 would otherwise throw away the other 33 and strand visitors on
        sample data - which is exactly what happened in production when the
        API slowed from a 3.5s full fetch to 87s in one morning.
        """
        headers = {"Authorization": f"Bearer {token}"}

        for attempt in range(TIMEOUT_RETRIES + 1):
            try:
                return self.session.get(url, params=params, headers=headers)
            except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.ReadError) as exc:
                if attempt >= TIMEOUT_RETRIES:
                    raise FuelFinderError(
                        f"Fuel Finder timed out on {url} after "
                        f"{attempt + 1} attempts: {exc}"
                    ) from exc
                log.warning(
                    "Timeout on %s (attempt %s of %s), retrying in %ss",
                    url, attempt + 1, TIMEOUT_RETRIES + 1, TIMEOUT_BACKOFF_SECONDS,
                )
                time.sleep(TIMEOUT_BACKOFF_SECONDS)

        raise AssertionError("unreachable")  # pragma: no cover

    def get(self, path: str, params: dict | None = None) -> dict | list:
        """GET a path under the API base, retrying once on a 401.

        Returns whatever the endpoint gives: the data endpoints return a bare
        list, while errors and the token endpoint use an envelope.

        A 401 usually means the token expired earlier than advertised, so one
        forced refresh and retry is worth it. A second 401 is a real problem.
        """
        if not self.settings.api_base:
            raise NotConfigured(
                "FUEL_FINDER_API_BASE is not set. Add it to .env - see the README."
            )

        url = f"{self.settings.api_base.rstrip('/')}/{path.lstrip('/')}"

        for attempt in (1, 2):
            token = self.get_token(force_refresh=(attempt == 2))
            response = self._get_with_retry(url, params, token)

            # Back off and retry on 429 rather than losing the refresh.
            for retry in range(RATE_LIMIT_RETRIES):
                if response.status_code != 429:
                    break
                wait = int(response.headers.get("Retry-After") or
                           RATE_LIMIT_BACKOFF_SECONDS * (retry + 1))
                log.warning("Rate limited on %s, waiting %ss", path, wait)
                time.sleep(wait)
                response = self._get_with_retry(url, params, token)

            # 401 is the documented "bad token". A 403 has also been seen
            # from the data endpoints after several fetches in quick
            # succession, and a fresh token cleared it, so treat both the
            # same: one forced refresh, then one retry.
            if response.status_code in (401, 403) and attempt == 1:
                log.info("Got %s on %s, refreshing the token and retrying",
                         response.status_code, path)
                continue
            if response.status_code >= 400:
                raise FuelFinderError(
                    f"Fuel Finder returned {response.status_code} for {path}.",
                    status=response.status_code,
                )
            return response.json()

        raise FuelFinderError(f"Still unauthorised for {path} after refreshing.", status=403)
