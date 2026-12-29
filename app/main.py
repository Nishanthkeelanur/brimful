"""Brimful's back end.

One job for now: answer "what fuel is near this point, cheapest first?"

Why a back end exists at all: from step 5 it holds the Fuel Finder client ID
and secret. Those must never reach the browser, where anyone could read them
with F12. The browser talks to us; only we talk to Fuel Finder.
"""

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse

from app.geo import haversine_miles
from app.routing import drive_table
from app.stations import FUELS, STATIONS

app = FastAPI(title="Brimful", version="0.1.0")

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@app.get("/api/stations")
def get_stations(
    lat: float = Query(..., ge=-90, le=90, description="Latitude of the search centre"),
    lng: float = Query(..., ge=-180, le=180, description="Longitude of the search centre"),
    fuel: Literal["E10", "E5", "B7"] = Query("E10", description="Fuel grade"),
    radius: float = Query(5, gt=0, le=50, description="Search radius in miles"),
    drive: bool = Query(True, description="Look up driving times from OSRM"),
) -> dict:
    """Stations within `radius` miles that sell `fuel`, cheapest first.

    Stations that don't sell the chosen fuel are left out rather than shown
    with a blank price - a forecourt with no E5 is not an E5 option.
    """
    found = []

    for station in STATIONS:
        price = station["prices"].get(fuel)
        if price is None:
            continue

        distance = haversine_miles(lat, lng, station["lat"], station["lng"])
        if distance > radius:
            continue

        found.append(
            {
                "id": station["id"],
                "name": station["name"],
                "brand": station["brand"],
                "lat": station["lat"],
                "lng": station["lng"],
                "price": price,
                "distance_miles": round(distance, 2),
                "updated": station["updated"],
            }
        )

    # Drive times, in one request for the whole set. If OSRM is slow or down
    # the page still works, just without them.
    drive_times_available = False
    if drive and found:
        table = drive_table((lat, lng), [(s["lat"], s["lng"]) for s in found])
        if table is not None:
            drive_times_available = True
            for station, entry in zip(found, table):
                station["drive_minutes"] = entry["minutes"] if entry else None
                station["drive_miles"] = entry["miles"] if entry else None

    # Cheapest first. Ties broken by distance, so the nearer of two equally
    # priced stations wins - which is what a driver would pick.
    found.sort(key=lambda s: (s["price"], s["distance_miles"]))

    return {
        "fuel": fuel,
        "radius_miles": radius,
        "centre": {"lat": lat, "lng": lng},
        "count": len(found),
        "drive_times_available": drive_times_available,
        "stations": found,
    }


@app.get("/api/fuels")
def get_fuels() -> dict:
    """The fuel grades the front end may ask for."""
    return {
        "fuels": [
            {"code": "E10", "label": "Unleaded (E10)"},
            {"code": "E5", "label": "Super unleaded (E5)"},
            {"code": "B7", "label": "Diesel (B7)"},
        ]
    }


@app.get("/")
def index() -> FileResponse:
    """Serve the map page.

    Serving the page from the same origin as the API means no CORS setup,
    and 127.0.0.1 counts as a secure context, so "Locate me" works.
    """
    return FileResponse(PROJECT_ROOT / "index.html")
