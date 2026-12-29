"""The /api/stations endpoint."""

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

# Leicester city centre, the centre of the fake data.
LEICESTER = {"lat": 52.6369, "lng": -1.1398}


def get_stations(**params):
    # drive=false by default: these tests are about filtering and sorting, and
    # must not depend on OSRM being up. Drive times have their own tests.
    merged = {"drive": "false", **LEICESTER, **params}
    response = client.get("/api/stations", params=merged)
    assert response.status_code == 200, response.text
    return response.json()


def test_returns_stations_near_leicester():
    body = get_stations(fuel="E10", radius=5)
    assert body["count"] > 0
    assert body["fuel"] == "E10"


def test_sorted_cheapest_first():
    prices = [s["price"] for s in get_stations(fuel="E10", radius=10)["stations"]]
    assert prices == sorted(prices)


def test_cheapest_nearby_is_tesco():
    """Tesco Hamilton at 134.7p is the cheapest E10 within 10 miles."""
    first = get_stations(fuel="E10", radius=10)["stations"][0]
    assert first["name"] == "Tesco Hamilton"
    assert first["price"] == 134.7


def test_radius_excludes_coventry():
    """Morrisons Coventry is cheapest overall but ~20 miles away."""
    names_5 = [s["name"] for s in get_stations(fuel="E10", radius=5)["stations"]]
    names_30 = [s["name"] for s in get_stations(fuel="E10", radius=30)["stations"]]

    assert "Morrisons Coventry" not in names_5
    assert "Morrisons Coventry" in names_30
    # And once in range, it sorts to the top on price.
    assert names_30[0] == "Morrisons Coventry"


def test_station_without_that_fuel_is_omitted():
    """BP Welford Road sells no E5, so it must not appear in an E5 search."""
    e10 = [s["name"] for s in get_stations(fuel="E10", radius=10)["stations"]]
    e5 = [s["name"] for s in get_stations(fuel="E5", radius=10)["stations"]]

    assert "BP Welford Road" in e10
    assert "BP Welford Road" not in e5


def test_every_result_is_inside_the_radius():
    radius = 4
    for station in get_stations(fuel="E10", radius=radius)["stations"]:
        assert station["distance_miles"] <= radius


def test_tiny_radius_returns_nothing_but_still_succeeds():
    """No stations in range is an empty list, not an error."""
    body = get_stations(fuel="E10", radius=0.1)
    assert body["count"] == 0
    assert body["stations"] == []


def test_defaults_to_e10_at_5_miles():
    body = client.get("/api/stations", params={**LEICESTER, "drive": "false"}).json()
    assert body["fuel"] == "E10"
    assert body["radius_miles"] == 5


def test_drive_times_are_added_when_osrm_answers(monkeypatch):
    """Each station gains drive_minutes and drive_miles."""
    from app import main

    monkeypatch.setattr(
        main, "drive_table",
        lambda origin, dests: [{"minutes": 4.0 + i, "miles": 1.5 + i} for i in range(len(dests))],
    )

    body = get_stations(fuel="E10", radius=10, drive="true")
    assert body["drive_times_available"] is True
    for station in body["stations"]:
        assert station["drive_minutes"] is not None
        assert station["drive_miles"] is not None


def test_osrm_being_down_does_not_break_the_search(monkeypatch):
    """No drive times, but the stations still come back."""
    from app import main

    monkeypatch.setattr(main, "drive_table", lambda origin, dests: None)

    body = get_stations(fuel="E10", radius=10, drive="true")
    assert body["drive_times_available"] is False
    assert body["count"] > 0
    assert "drive_minutes" not in body["stations"][0]


def test_drive_times_are_skipped_when_not_asked_for(monkeypatch):
    from app import main

    def _should_not_be_called(origin, dests):
        raise AssertionError("OSRM must not be called when drive=false")

    monkeypatch.setattr(main, "drive_table", _should_not_be_called)
    assert get_stations(fuel="E10", radius=10)["drive_times_available"] is False


@pytest.mark.parametrize(
    "params",
    [
        {"lat": 91, "lng": 0},            # latitude past the north pole
        {"lat": 0, "lng": 181},           # longitude off the map
        {"lat": 52.6, "lng": -1.1, "fuel": "LPG"},     # fuel we don't serve
        {"lat": 52.6, "lng": -1.1, "fuel": "B7"},      # old code, now B7_STANDARD
        {"lat": 52.6, "lng": -1.1, "radius": 0},       # zero radius
        {"lat": 52.6, "lng": -1.1, "radius": -5},      # negative radius
        {"lat": 52.6, "lng": -1.1, "radius": 5000},    # absurd radius
        {"lng": -1.1},                                  # missing latitude
    ],
)
def test_bad_input_is_rejected(params):
    assert client.get("/api/stations", params=params).status_code == 422


def test_fuels_endpoint_lists_the_live_codes():
    """The live API splits diesel into standard and premium."""
    fuels = client.get("/api/fuels").json()["fuels"]
    assert [f["code"] for f in fuels] == ["E10", "E5", "B7_STANDARD", "B7_PREMIUM"]
    assert all(f["label"] for f in fuels)


def test_falls_back_to_sample_data_when_nothing_is_loaded():
    """No credentials, or first fetch still running: the map is never blank."""
    body = get_stations(fuel="E10", radius=10)
    assert body["live_data"] is False
    assert body["count"] > 0


def test_status_endpoint_reports_the_cache():
    body = client.get("/api/status").json()
    assert set(body) == {
        "loaded", "count", "loaded_at", "age_seconds", "last_error",
        "station_details_age_seconds",
    }


def test_failed_refresh_retries_quickly_then_backs_off():
    """A host that sleeps can time out its first fetch. Waiting the full
    15 minutes to retry would strand visitors on sample data."""
    from app.main import REFRESH_MINUTES, RETRY_SECONDS

    assert RETRY_SECONDS[0] <= 60, "first retry must be soon"
    assert all(
        RETRY_SECONDS[i] < RETRY_SECONDS[i + 1] for i in range(len(RETRY_SECONDS) - 1)
    ), "retries must back off"
    assert RETRY_SECONDS[-1] < REFRESH_MINUTES * 60, (
        "even the longest retry should beat the normal interval"
    )
