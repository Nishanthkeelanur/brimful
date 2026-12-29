"""Walking the batch endpoints.

The API gives no total and no next link, so knowing when to stop is the
whole job. These cover the ways it ends.
"""

import pytest

from app.fetcher import MAX_BATCHES, fetch_prices, fetch_stations
from app.fuel_finder import FuelFinderError


class FakeClient:
    """Serves prepared batches and records what was asked for."""

    def __init__(self, batches):
        self.batches = batches          # {batch number: list | FuelFinderError}
        self.calls = []

    def get(self, path, params=None):
        batch = params["batch-number"]
        self.calls.append((path, params))
        result = self.batches.get(batch)
        if result is None:
            raise FuelFinderError(f"Fuel Finder returned 404 for {path}.", status=404)
        if isinstance(result, Exception):
            raise result
        return result

    @staticmethod
    def unwrap(body):
        return body


def rows(n, start=0):
    return [{"node_id": f"node-{start + i}"} for i in range(n)]


def test_walks_until_a_404():
    client = FakeClient({1: rows(500), 2: rows(500, 500), 3: rows(500, 1000)})
    # Batch 4 is absent, so the fake raises a 404.
    assert len(fetch_stations(client)) == 1500
    assert [p["batch-number"] for _, p in client.calls] == [1, 2, 3, 4]


def test_a_short_batch_ends_the_walk_without_a_404():
    """Saves one wasted request: a batch under 500 is the last one."""
    client = FakeClient({1: rows(500), 2: rows(170, 500)})
    assert len(fetch_prices(client)) == 670
    assert [p["batch-number"] for _, p in client.calls] == [1, 2]


def test_an_empty_first_batch_returns_nothing():
    assert fetch_stations(FakeClient({1: []})) == []


def test_a_404_on_the_first_batch_is_not_an_error():
    assert fetch_stations(FakeClient({})) == []


def test_other_errors_propagate():
    """A 500 is a real failure and must not look like the end of the data."""
    client = FakeClient({1: rows(500), 2: FuelFinderError("boom", status=500)})
    with pytest.raises(FuelFinderError):
        fetch_stations(client)


def test_the_two_endpoints_are_different():
    stations = FakeClient({1: rows(1)})
    prices = FakeClient({1: rows(1)})
    fetch_stations(stations)
    fetch_prices(prices)

    assert stations.calls[0][0] == "/pfs"
    assert prices.calls[0][0] == "/pfs/fuel-prices"


def test_incremental_fetch_passes_the_timestamp():
    client = FakeClient({1: rows(1)})
    fetch_prices(client, since="2026-12-29T00:00:00Z")
    assert client.calls[0][1]["effective-start-timestamp"] == "2026-12-29T00:00:00Z"


def test_timestamp_is_omitted_for_a_full_fetch():
    client = FakeClient({1: rows(1)})
    fetch_prices(client)
    assert "effective-start-timestamp" not in client.calls[0][1]


def test_the_guard_stops_a_runaway_walk():
    """If the API never 404s, stop rather than loop forever."""
    client = FakeClient({n: rows(500) for n in range(1, MAX_BATCHES + 50)})
    assert len(fetch_stations(client)) == MAX_BATCHES * 500
