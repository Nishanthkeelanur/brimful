"""Distance maths.

Haversine gives the great-circle ("as the crow flies") distance between two
points on a sphere. It is not driving distance - a station 2 miles away across
a river may be a 6 mile drive. That is a known limitation of version 1 and the
seed of the "is it worth the drive?" idea in the brief.
"""

import math

EARTH_RADIUS_KM = 6371.0
KM_PER_MILE = 1.609344


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two points, in kilometres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def haversine_miles(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two points, in miles.

    Miles because UK drivers think in miles, and the brief's distance picker
    starts at 5 miles.
    """
    return haversine_km(lat1, lng1, lat2, lng2) / KM_PER_MILE
