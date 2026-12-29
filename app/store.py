"""The station cache.

Fetching 8,000+ stations takes a while, so it happens on a timer in the
background and every visitor is served from memory. A hundred people
searching causes zero upstream requests, not a hundred.

Why both endpoints: /pfs has the locations, /pfs/fuel-prices has the prices.
Neither is useful alone. They join on node_id.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

from app.fetcher import fetch_prices, fetch_stations
from app.fuel_finder import FuelFinderClient

log = logging.getLogger(__name__)

# The codes the live API actually uses. The brief said E10/E5/B7; the real
# feed splits diesel into standard and premium.
FUELS = ("E10", "E5", "B7_STANDARD", "B7_PREMIUM")

FUEL_LABELS = {
    "E10": "Unleaded (E10)",
    "E5": "Super unleaded (E5)",
    "B7_STANDARD": "Diesel (B7)",
    "B7_PREMIUM": "Premium diesel",
}

# B10 and HVO exist but appear at only a handful of forecourts, so they are
# not offered in version 1.

# Fuel Finder's developer guidelines suggest caching station data for an
# hour and prices for 15 minutes. Forecourt names and locations barely
# change; prices do. Re-fetching both every 15 minutes would pull 8,000
# station records four times an hour for nothing.
STATION_TTL_SECONDS = 3600


def _normalise(station: dict, prices_by_node: dict[str, list[dict]]) -> dict | None:
    """Turn one API station into our shape, or None if it is unusable.

    Dropped: anything closed, anything without coordinates, and anything with
    no price for a fuel we show. A closed forecourt must never be offered as
    the cheapest option.
    """
    if station.get("permanent_closure") or station.get("temporary_closure"):
        return None

    location = station.get("location") or {}
    lat, lng = location.get("latitude"), location.get("longitude")
    if lat is None or lng is None:
        return None

    node_id = station.get("node_id")
    prices: dict[str, float] = {}
    updated: dict[str, str] = {}

    for entry in prices_by_node.get(node_id, []):
        fuel = entry.get("fuel_type")
        price = entry.get("price")
        if fuel in FUELS and isinstance(price, (int, float)):
            prices[fuel] = float(price)
            stamp = entry.get("price_last_updated")
            if stamp:
                updated[fuel] = stamp

    if not prices:
        return None

    return {
        "id": node_id,
        "name": (station.get("trading_name") or "Unnamed forecourt").title(),
        "brand": (station.get("brand_name") or "").title(),
        "lat": float(lat),
        "lng": float(lng),
        "postcode": location.get("postcode") or "",
        "prices": prices,
        "updated_by_fuel": updated,
        "motorway": bool(station.get("is_motorway_service_station")),
        "supermarket": bool(station.get("is_supermarket_service_station")),
    }


class StationStore:
    """Holds the current station list and refreshes it in the background."""

    def __init__(self, client: FuelFinderClient | None = None):
        self._client = client
        self._stations: list[dict] = []
        self._loaded_at: float | None = None
        self._last_error: str | None = None
        self._lock = threading.Lock()
        # Raw station records are kept so a price-only refresh can reuse them.
        self._raw_stations: list[dict] = []
        self._stations_fetched_at: float | None = None

    def _stations_are_stale(self) -> bool:
        if not self._raw_stations or self._stations_fetched_at is None:
            return True
        return (time.time() - self._stations_fetched_at) > STATION_TTL_SECONDS

    # -- state ----------------------------------------------------------

    @property
    def stations(self) -> list[dict]:
        return self._stations

    @property
    def is_loaded(self) -> bool:
        return bool(self._stations)

    def status(self) -> dict:
        loaded_at = (
            datetime.fromtimestamp(self._loaded_at, timezone.utc).isoformat()
            if self._loaded_at
            else None
        )
        return {
            "loaded": self.is_loaded,
            "count": len(self._stations),
            "loaded_at": loaded_at,
            "age_seconds": round(time.time() - self._loaded_at) if self._loaded_at else None,
            "last_error": self._last_error,
            "station_details_age_seconds": (
                round(time.time() - self._stations_fetched_at)
                if self._stations_fetched_at else None
            ),
        }

    # -- refreshing -----------------------------------------------------

    def refresh(self, force_stations: bool = False) -> int:
        """Refresh prices, and station details when they are an hour old.

        Returns the station count. The new list is built first and swapped in
        at the end, so a failed refresh leaves the previous data serving
        rather than emptying the map.
        """
        client = self._client or FuelFinderClient()

        with self._lock:
            try:
                if force_stations or self._stations_are_stale():
                    self._raw_stations = fetch_stations(client)
                    self._stations_fetched_at = time.time()
                    log.info("Fetched %s station records", len(self._raw_stations))

                raw_stations = self._raw_stations
                raw_prices = fetch_prices(client)

                prices_by_node: dict[str, list[dict]] = {}
                for row in raw_prices:
                    node_id = row.get("node_id")
                    if node_id:
                        prices_by_node[node_id] = row.get("fuel_prices") or []

                built = [
                    station
                    for station in (
                        _normalise(raw, prices_by_node) for raw in raw_stations
                    )
                    if station is not None
                ]

                if not built:
                    raise RuntimeError("Fetch returned no usable stations")

                self._stations = built
                self._loaded_at = time.time()
                self._last_error = None
                log.info(
                    "Loaded %s stations from %s fetched, %s priced",
                    len(built), len(raw_stations), len(raw_prices),
                )
                return len(built)

            except Exception as exc:
                self._last_error = str(exc)
                log.warning("Station refresh failed: %s", exc)
                raise


store = StationStore()
