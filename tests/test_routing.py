"""Drive times, with OSRM faked.

These must not hit the network: a test suite that needs the internet is a
test suite that fails on a train.
"""

import httpx
import pytest

from app import routing


@pytest.fixture(autouse=True)
def clear_cache():
    routing._cache.clear()
    yield
    routing._cache.clear()


def fake_response(payload, status=200):
    def _get(url, **kwargs):
        return httpx.Response(
            status_code=status, json=payload, request=httpx.Request("GET", url)
        )
    return _get


OK_PAYLOAD = {
    "code": "Ok",
    # Row 0 is the origin; index 0 of it is origin-to-itself.
    "durations": [[0, 300, 600]],
    "distances": [[0, 3218.688, 8046.72]],   # 2 miles, 5 miles
}


def test_empty_destinations_needs_no_request():
    assert routing.drive_table((52.6, -1.1), []) == []


def test_parses_durations_and_distances(monkeypatch):
    monkeypatch.setattr(httpx, "get", fake_response(OK_PAYLOAD))
    result = routing.drive_table((52.6, -1.1), [(52.65, -1.08), (52.4, -1.5)])

    assert result == [
        {"minutes": 5.0, "miles": 2.0},
        {"minutes": 10.0, "miles": 5.0},
    ]


def test_origin_column_is_dropped(monkeypatch):
    """The first entry is the origin to itself and must not be returned."""
    monkeypatch.setattr(httpx, "get", fake_response(OK_PAYLOAD))
    result = routing.drive_table((52.6, -1.1), [(52.65, -1.08), (52.4, -1.5)])
    assert len(result) == 2


def test_coordinates_are_sent_lng_lat(monkeypatch):
    """OSRM wants lng,lat - the opposite of Leaflet. Easy bug to write."""
    seen = {}

    def _get(url, **kwargs):
        seen["url"] = url
        return httpx.Response(200, json=OK_PAYLOAD, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", _get)
    routing.drive_table((52.6369, -1.1398), [(52.6560, -1.0790)])

    # Longitude first, latitude second, for both points.
    assert "-1.139800,52.636900;-1.079000,52.656000" in seen["url"]


def test_unreachable_destination_is_none(monkeypatch):
    monkeypatch.setattr(httpx, "get", fake_response({
        "code": "Ok",
        "durations": [[0, None]],
        "distances": [[0, None]],
    }))
    assert routing.drive_table((52.6, -1.1), [(52.65, -1.08)]) == [None]


def test_osrm_error_code_returns_none(monkeypatch):
    monkeypatch.setattr(httpx, "get", fake_response({"code": "NoRoute"}))
    assert routing.drive_table((52.6, -1.1), [(52.65, -1.08)]) is None


def test_network_failure_returns_none(monkeypatch):
    def _boom(url, **kwargs):
        raise httpx.ConnectError("no network")

    monkeypatch.setattr(httpx, "get", _boom)
    assert routing.drive_table((52.6, -1.1), [(52.65, -1.08)]) is None


def test_http_error_returns_none(monkeypatch):
    monkeypatch.setattr(httpx, "get", fake_response({"code": "Ok"}, status=429))
    assert routing.drive_table((52.6, -1.1), [(52.65, -1.08)]) is None


def test_second_identical_call_is_cached(monkeypatch):
    calls = []

    def _get(url, **kwargs):
        calls.append(url)
        return httpx.Response(200, json=OK_PAYLOAD, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", _get)
    routing.drive_table((52.6, -1.1), [(52.65, -1.08), (52.4, -1.5)])
    routing.drive_table((52.6, -1.1), [(52.65, -1.08), (52.4, -1.5)])

    assert len(calls) == 1, "the second call should come from the cache"


def test_tiny_gps_jitter_reuses_the_cache(monkeypatch):
    """Coordinates are rounded, so a few metres of drift is not a new request."""
    calls = []

    def _get(url, **kwargs):
        calls.append(url)
        return httpx.Response(200, json=OK_PAYLOAD, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", _get)
    routing.drive_table((52.63690, -1.13980), [(52.65, -1.08), (52.4, -1.5)])
    routing.drive_table((52.636901, -1.139802), [(52.65, -1.08), (52.4, -1.5)])

    assert len(calls) == 1
