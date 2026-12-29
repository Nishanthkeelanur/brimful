"""Driving times, from OSRM.

Why this exists: haversine gives crow-flies distance, which lies. A station
across a railway line can be half a mile away and a ten minute drive. For
"is it worth the drive?" the road matters, not the straight line.

One /table request returns durations and distances from the origin to every
station at once, so adding a station costs no extra request. This is the same
approach as postcode-proximity-checker.

The public demo server is rate-limited and has no uptime guarantee. Every
failure here degrades to None rather than raising: the page still works with
crow-flies distances, just without drive times. Self-host OSRM before this
goes anywhere real.
"""

from __future__ import annotations

import httpx

OSRM_URL = "https://router.project-osrm.org"
TIMEOUT_SECONDS = 8.0
METRES_PER_MILE = 1609.344

# OSRM's demo server limits a table request to 100 coordinates.
MAX_DESTINATIONS = 99

# Rounding to ~11 m means small GPS jitter reuses a cached answer instead of
# making another request.
_CACHE_PRECISION = 4
_cache: dict[tuple, list[dict] | None] = {}


def _cache_key(origin, destinations):
    return (
        round(origin[0], _CACHE_PRECISION),
        round(origin[1], _CACHE_PRECISION),
        tuple((round(lat, _CACHE_PRECISION), round(lng, _CACHE_PRECISION))
              for lat, lng in destinations),
    )


def drive_table(
    origin: tuple[float, float],
    destinations: list[tuple[float, float]],
) -> list[dict] | None:
    """Drive time and road distance from `origin` to each destination.

    Returns a list the same length and order as `destinations`, each item
    ``{"minutes": float, "miles": float}``, or None for a destination OSRM
    could not reach. Returns None entirely if the request fails.
    """
    if not destinations:
        return []

    if len(destinations) > MAX_DESTINATIONS:
        destinations = destinations[:MAX_DESTINATIONS]

    key = _cache_key(origin, destinations)
    if key in _cache:
        return _cache[key]

    # OSRM wants lng,lat - the opposite order to Leaflet. Easy bug to write.
    points = [f"{origin[1]:.6f},{origin[0]:.6f}"]
    points += [f"{lng:.6f},{lat:.6f}" for lat, lng in destinations]
    url = f"{OSRM_URL}/table/v1/driving/{';'.join(points)}"

    try:
        response = httpx.get(
            url,
            params={"sources": "0", "annotations": "duration,distance"},
            timeout=TIMEOUT_SECONDS,
            headers={"User-Agent": "brimful/0.1 (portfolio project)"},
        )
        response.raise_for_status()
        body = response.json()
        if body.get("code") != "Ok":
            _cache[key] = None
            return None

        # Index 0 of each row is the origin to itself, so drop it.
        durations = body["durations"][0][1:]
        distances = body.get("distances", [[None] * (len(destinations) + 1)])[0][1:]

        result = []
        for seconds, metres in zip(durations, distances):
            if seconds is None:
                result.append(None)
            else:
                result.append({
                    "minutes": round(seconds / 60, 1),
                    "miles": round(metres / METRES_PER_MILE, 2) if metres is not None else None,
                })

        _cache[key] = result
        return result

    except Exception:
        # Network error, timeout, rate limit, bad JSON - all the same to the
        # caller: no drive times this time.
        _cache[key] = None
        return None
