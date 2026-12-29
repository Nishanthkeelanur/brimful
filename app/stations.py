"""Fallback station data.

Used when Fuel Finder credentials are absent or the first fetch has not
finished, so the site is never blank. Shaped exactly like a normalised live
station - see app/store.py - so nothing downstream cares which it is got.

Fuel codes are the live API's own: E10, E5, B7_STANDARD, B7_PREMIUM.
"""

from datetime import datetime, timedelta, timezone

from app.store import FUELS, FUEL_LABELS  # noqa: F401  (re-exported for convenience)

_NOW = datetime.now(timezone.utc)


def _ago(minutes: int) -> str:
    return (_NOW - timedelta(minutes=minutes)).isoformat()


def _same(fuels: dict, minutes: int) -> dict:
    return {fuel: _ago(minutes) for fuel in fuels}


def _station(id_, name, brand, lat, lng, postcode, prices, minutes, **flags):
    return {
        "id": id_,
        "name": name,
        "brand": brand,
        "lat": lat,
        "lng": lng,
        "postcode": postcode,
        "prices": prices,
        "updated_by_fuel": _same(prices, minutes),
        "motorway": flags.get("motorway", False),
        "supermarket": flags.get("supermarket", False),
    }


STATIONS = [
    _station("FAKE-001", "Shell Narborough Road", "Shell", 52.6250, -1.1570, "LE3 2FN",
             {"E10": 139.9, "E5": 149.9, "B7_STANDARD": 144.9}, 12),
    _station("FAKE-002", "Tesco Hamilton", "Tesco", 52.6560, -1.0790, "LE5 1TD",
             {"E10": 134.7, "E5": 144.7, "B7_STANDARD": 139.7}, 25, supermarket=True),
    # No E5 here on purpose: not every forecourt sells super.
    _station("FAKE-003", "BP Welford Road", "BP", 52.6150, -1.1340, "LE2 6BF",
             {"E10": 142.9, "B7_STANDARD": 147.9, "B7_PREMIUM": 159.9}, 200),
    _station("FAKE-004", "Asda Abbey Lane", "Asda", 52.6500, -1.1290, "LE4 5QZ",
             {"E10": 135.9, "E5": 145.9, "B7_STANDARD": 140.9}, 45, supermarket=True),
    _station("FAKE-005", "Sainsbury's Melton Road", "Sainsbury's", 52.6700, -1.1050, "LE4 7PD",
             {"E10": 136.9, "E5": 146.9, "B7_STANDARD": 141.9}, 8, supermarket=True),
    # Coventry: ~22 miles out, so it should fall outside a 5 mile search.
    _station("FAKE-006", "Morrisons Coventry", "Morrisons", 52.4068, -1.5197, "CV1 4AQ",
             {"E10": 129.9, "E5": 139.9, "B7_STANDARD": 134.9}, 30, supermarket=True),
]
