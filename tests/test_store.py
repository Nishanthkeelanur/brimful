"""Turning raw Fuel Finder records into stations we can serve."""

import pytest

from app.store import FUELS, StationStore, _normalise

OPEN_STATION = {
    "node_id": "abc123",
    "trading_name": "TESCO LEICESTER EXTRA",
    "brand_name": "TESCO",
    "permanent_closure": False,
    "temporary_closure": False,
    "is_supermarket_service_station": True,
    "is_motorway_service_station": False,
    "location": {"latitude": 52.6, "longitude": -1.1, "postcode": "LE1 1AA"},
}

PRICES = {
    "abc123": [
        {"fuel_type": "E10", "price": 139.9, "price_last_updated": "2026-12-29T04:00:00.000Z"},
        {"fuel_type": "B7_STANDARD", "price": 148.9, "price_last_updated": "2026-12-29T04:00:00.000Z"},
    ]
}


def test_normalises_an_open_station():
    station = _normalise(OPEN_STATION, PRICES)

    assert station["id"] == "abc123"
    assert station["prices"] == {"E10": 139.9, "B7_STANDARD": 148.9}
    assert station["postcode"] == "LE1 1AA"
    assert station["supermarket"] is True


def test_shouty_names_are_title_cased():
    """The feed is all caps. 'TESCO LEICESTER EXTRA' is not a readable label."""
    assert _normalise(OPEN_STATION, PRICES)["name"] == "Tesco Leicester Extra"


@pytest.mark.parametrize("flag", ["permanent_closure", "temporary_closure"])
def test_closed_stations_are_dropped(flag):
    """A closed forecourt must never be offered as the cheapest option."""
    assert _normalise({**OPEN_STATION, flag: True}, PRICES) is None


def test_station_without_coordinates_is_dropped():
    station = {**OPEN_STATION, "location": {"postcode": "LE1 1AA"}}
    assert _normalise(station, PRICES) is None


def test_station_with_no_prices_is_dropped():
    assert _normalise(OPEN_STATION, {}) is None


def test_unknown_fuel_types_are_ignored():
    """B10 and HVO exist in the feed but are too rare to show."""
    prices = {"abc123": [
        {"fuel_type": "HVO", "price": 180.0},
        {"fuel_type": "E10", "price": 139.9},
    ]}
    assert _normalise(OPEN_STATION, prices)["prices"] == {"E10": 139.9}


def test_station_with_only_rare_fuels_is_dropped():
    prices = {"abc123": [{"fuel_type": "B10", "price": 150.0}]}
    assert _normalise(OPEN_STATION, prices) is None


def test_non_numeric_price_is_ignored():
    prices = {"abc123": [
        {"fuel_type": "E10", "price": None},
        {"fuel_type": "E5", "price": 149.9},
    ]}
    assert _normalise(OPEN_STATION, prices)["prices"] == {"E5": 149.9}


def test_missing_name_gets_a_placeholder():
    station = _normalise({**OPEN_STATION, "trading_name": None}, PRICES)
    assert station["name"] == "Unnamed Forecourt"


def test_each_fuel_keeps_its_own_timestamp():
    prices = {"abc123": [
        {"fuel_type": "E10", "price": 139.9, "price_last_updated": "2026-12-29T04:00:00.000Z"},
        {"fuel_type": "E5", "price": 149.9, "price_last_updated": "2026-12-28T09:00:00.000Z"},
    ]}
    updated = _normalise(OPEN_STATION, prices)["updated_by_fuel"]
    assert updated["E10"] != updated["E5"]


# -- the store ----------------------------------------------------------

def test_store_starts_empty():
    store = StationStore()
    assert store.is_loaded is False
    assert store.status()["count"] == 0


def test_failed_refresh_keeps_the_previous_data(monkeypatch):
    """A broken fetch must not empty the map."""
    from app import store as store_module

    store = StationStore(client=object())
    monkeypatch.setattr(store_module, "fetch_stations", lambda c, since=None: [OPEN_STATION])
    monkeypatch.setattr(
        store_module, "fetch_prices",
        lambda c, since=None: [{"node_id": "abc123", "fuel_prices": PRICES["abc123"]}],
    )
    assert store.refresh() == 1

    # Prices are fetched on every refresh, so break that: station details
    # are cached for an hour and would be skipped.
    def _boom(client, since=None):
        raise RuntimeError("API down")

    monkeypatch.setattr(store_module, "fetch_prices", _boom)
    with pytest.raises(RuntimeError):
        store.refresh()

    assert store.is_loaded is True
    assert len(store.stations) == 1
    assert "API down" in store.status()["last_error"]


def test_refresh_with_no_usable_stations_raises(monkeypatch):
    """An empty result is a failure, not a valid 'no stations anywhere'."""
    from app import store as store_module

    store = StationStore(client=object())
    monkeypatch.setattr(store_module, "fetch_stations", lambda c, since=None: [])
    monkeypatch.setattr(store_module, "fetch_prices", lambda c, since=None: [])

    with pytest.raises(RuntimeError, match="no usable stations"):
        store.refresh()


def test_fuel_codes_match_the_live_api():
    assert FUELS == ("E10", "E5", "B7_STANDARD", "B7_PREMIUM")


# -- station details are cached for longer than prices ------------------

def _fake_feeds(monkeypatch, station_calls, price_calls):
    from app import store as store_module

    def _stations(client, since=None):
        station_calls.append(1)
        return [OPEN_STATION]

    def _prices(client, since=None):
        price_calls.append(1)
        return [{"node_id": "abc123", "fuel_prices": PRICES["abc123"]}]

    monkeypatch.setattr(store_module, "fetch_stations", _stations)
    monkeypatch.setattr(store_module, "fetch_prices", _prices)


def test_prices_refresh_without_refetching_station_details(monkeypatch):
    """Names and locations barely change; prices do. Don't pull 8,000
    station records four times an hour for nothing."""
    stations, prices = [], []
    _fake_feeds(monkeypatch, stations, prices)

    store = StationStore(client=object())
    store.refresh()
    store.refresh()
    store.refresh()

    assert len(stations) == 1, "station details should be fetched once"
    assert len(prices) == 3, "prices should be fetched every time"


def test_station_details_are_refetched_once_stale(monkeypatch):
    stations, prices = [], []
    _fake_feeds(monkeypatch, stations, prices)

    store = StationStore(client=object())
    store.refresh()
    store._stations_fetched_at -= 3601   # an hour and a second ago
    store.refresh()

    assert len(stations) == 2


def test_force_stations_refetches_immediately(monkeypatch):
    stations, prices = [], []
    _fake_feeds(monkeypatch, stations, prices)

    store = StationStore(client=object())
    store.refresh()
    store.refresh(force_stations=True)

    assert len(stations) == 2
