"""Made-up station data for steps 3 and 4.

Shaped like the real Fuel Finder data so step 6 is a swap, not a rewrite:

  - Prices are pence per litre, as the real API gives them.
  - Fuels are keyed by the codes in the brief (E10, E5, B7). The portal's
    own examples use names like `unleaded`, so a mapping will be needed when
    the real data arrives - see docs/fuel-finder-notes.md.
  - A station may not sell every fuel. Missing is missing, not zero.
  - Every price carries the time it was recorded, because a stale price is
    worse than no price.
"""

from datetime import datetime, timedelta, timezone

FUELS = ("E10", "E5", "B7")

_NOW = datetime.now(timezone.utc)


def _ago(minutes: int) -> str:
    return (_NOW - timedelta(minutes=minutes)).isoformat()


STATIONS = [
    {
        "id": "FAKE-001",
        "name": "Shell Narborough Road",
        "brand": "Shell",
        "lat": 52.6250,
        "lng": -1.1570,
        "prices": {"E10": 139.9, "E5": 149.9, "B7": 144.9},
        "updated": _ago(12),
    },
    {
        "id": "FAKE-002",
        "name": "Tesco Hamilton",
        "brand": "Tesco",
        "lat": 52.6560,
        "lng": -1.0790,
        "prices": {"E10": 134.7, "E5": 144.7, "B7": 139.7},
        "updated": _ago(25),
    },
    {
        "id": "FAKE-003",
        "name": "BP Welford Road",
        "brand": "BP",
        "lat": 52.6150,
        "lng": -1.1340,
        # No E5 here on purpose: not every forecourt sells super.
        "prices": {"E10": 142.9, "B7": 147.9},
        "updated": _ago(200),
    },
    {
        "id": "FAKE-004",
        "name": "Asda Abbey Lane",
        "brand": "Asda",
        "lat": 52.6500,
        "lng": -1.1290,
        "prices": {"E10": 135.9, "E5": 145.9, "B7": 140.9},
        "updated": _ago(45),
    },
    {
        "id": "FAKE-005",
        "name": "Sainsbury's Melton Road",
        "brand": "Sainsbury's",
        "lat": 52.6700,
        "lng": -1.1050,
        "prices": {"E10": 136.9, "E5": 146.9, "B7": 141.9},
        "updated": _ago(8),
    },
    {
        # Coventry: ~20 miles out, so it should fall outside a 5 mile search.
        "id": "FAKE-006",
        "name": "Morrisons Coventry",
        "brand": "Morrisons",
        "lat": 52.4068,
        "lng": -1.5197,
        "prices": {"E10": 129.9, "E5": 139.9, "B7": 134.9},
        "updated": _ago(30),
    },
]
