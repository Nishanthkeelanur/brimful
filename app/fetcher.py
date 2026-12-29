"""Walking the Fuel Finder batch endpoints.

Both data endpoints hand out 500 records at a time via `batch-number`, and
there is no total, no next link and no header to tell you when to stop: a
batch past the end is a 404. So we walk until one 404s.

As of 2026-12-29 that is 17 batches, about 8,170 stations. The limit below
is a guard against walking forever if the API changes, not a real bound.
"""

from __future__ import annotations

import logging

from app.fuel_finder import FuelFinderClient, FuelFinderError

log = logging.getLogger(__name__)

STATIONS_PATH = "/pfs"
PRICES_PATH = "/pfs/fuel-prices"

# ~17 batches today. 200 leaves room for the network to triple in size
# before anyone has to think about this again.
MAX_BATCHES = 200


def _walk(client: FuelFinderClient, path: str, since: str | None = None) -> list[dict]:
    """Every record from `path`, following batch-number until a 404."""
    records: list[dict] = []

    for batch in range(1, MAX_BATCHES + 1):
        params: dict[str, object] = {"batch-number": batch}
        if since:
            params["effective-start-timestamp"] = since

        try:
            page = client.get(path, params=params)
        except FuelFinderError as exc:
            # A 404 is how the API says "that was the last one".
            if exc.status == 404:
                break
            raise

        page = FuelFinderClient.unwrap(page) if isinstance(page, dict) else page
        if not page:
            break

        records.extend(page)

        # A short batch is the last one, so stop without spending a 404.
        if len(page) < 500:
            break
    else:
        log.warning("Stopped at the %s batch guard for %s", MAX_BATCHES, path)

    return records


def fetch_stations(client: FuelFinderClient, since: str | None = None) -> list[dict]:
    """Station details: name, brand, location, opening times."""
    return _walk(client, STATIONS_PATH, since)


def fetch_prices(client: FuelFinderClient, since: str | None = None) -> list[dict]:
    """Fuel prices per station."""
    return _walk(client, PRICES_PATH, since)
