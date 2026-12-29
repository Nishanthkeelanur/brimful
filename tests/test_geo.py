"""Distance maths, checked against distances we can verify independently."""

import math

import pytest

from app.geo import haversine_km, haversine_miles

# Known points. Expected distances are derived from the coordinates
# themselves (degrees -> km, then Pythagoras over the short distances), not
# copied from the function under test.
LEICESTER_CLOCK_TOWER = (52.6355, -1.1335)
COVENTRY_CATHEDRAL = (52.4081, -1.5096)
LONDON_CHARING_CROSS = (51.5074, -0.1278)


def test_zero_distance_to_itself():
    lat, lng = LEICESTER_CLOCK_TOWER
    assert haversine_km(lat, lng, lat, lng) == 0.0


def test_leicester_to_coventry_is_about_22_miles():
    """Leicester to Coventry is ~22.3 miles as the crow flies.

    0.2274 deg of latitude is 25.3 km; 0.3761 deg of longitude at 52.5N is
    25.5 km. Hypotenuse 35.9 km = 22.3 miles. Road distance is ~25 miles,
    which is the gap between crow-flies and driving that version 2 cares about.
    """
    miles = haversine_miles(*LEICESTER_CLOCK_TOWER, *COVENTRY_CATHEDRAL)
    assert 22 < miles < 23


def test_leicester_to_london_is_about_90_miles():
    miles = haversine_miles(*LEICESTER_CLOCK_TOWER, *LONDON_CHARING_CROSS)
    assert 88 < miles < 93


def test_one_degree_of_latitude_is_about_111_km():
    """A degree of latitude is ~111 km anywhere on Earth. Good sanity check."""
    assert haversine_km(52.0, -1.0, 53.0, -1.0) == pytest.approx(111.19, abs=0.1)


def test_distance_is_symmetric():
    there = haversine_km(*LEICESTER_CLOCK_TOWER, *COVENTRY_CATHEDRAL)
    back = haversine_km(*COVENTRY_CATHEDRAL, *LEICESTER_CLOCK_TOWER)
    assert there == pytest.approx(back)


def test_miles_and_km_agree():
    km = haversine_km(*LEICESTER_CLOCK_TOWER, *COVENTRY_CATHEDRAL)
    miles = haversine_miles(*LEICESTER_CLOCK_TOWER, *COVENTRY_CATHEDRAL)
    assert km / miles == pytest.approx(1.609344)


def test_antipodes_is_half_the_circumference():
    """Opposite sides of the globe: half of ~40,030 km. Catches sign errors."""
    km = haversine_km(0.0, 0.0, 0.0, 180.0)
    assert km == pytest.approx(math.pi * 6371.0, rel=1e-9)


def test_crossing_the_prime_meridian():
    """A degree of longitude at 52N is ~68.5 km. Catches negative-longitude bugs."""
    km = haversine_km(52.0, -0.5, 52.0, 0.5)
    assert km == pytest.approx(68.5, abs=0.5)
