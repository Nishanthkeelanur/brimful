"""Brimful's back end.

One job for now: answer "what fuel is near this point, cheapest first?"

Why a back end exists at all: from step 5 it holds the Fuel Finder client ID
and secret. Those must never reach the browser, where anyone could read them
with F12. The browser talks to us; only we talk to Fuel Finder.
"""

import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse

from app.config import load_settings

from app.geo import haversine_miles
from app.routing import drive_table
from app.stations import STATIONS as FALLBACK_STATIONS
from app.store import FUEL_LABELS, FUELS, store

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# How often to re-fetch. Forecourts must report a change within 30 minutes,
# so 15 keeps us comfortably fresh without hammering the API. One fetch
# serves every visitor - never fetch per request.
REFRESH_MINUTES = int(os.getenv("BRIMFUL_REFRESH_MINUTES", "15"))

# After a failed refresh, try again soon rather than waiting the full
# interval. On a host that sleeps, the first fetch after waking can time out,
# and waiting 15 minutes to retry would leave visitors on sample data for a
# quarter of an hour. Backs off on repeated failures so a sustained outage
# is not hammered.
RETRY_SECONDS = (30, 60, 120, 300)

_stop_refreshing = threading.Event()


def _refresh_loop() -> None:
    """Refresh now, then every REFRESH_MINUTES, until shutdown.

    A failure retries quickly and backs off, instead of waiting the whole
    interval - otherwise one timed-out fetch strands visitors on sample data.
    """
    failures = 0

    while not _stop_refreshing.is_set():
        try:
            count = store.refresh()
            log.info("Station cache refreshed: %s stations", count)
            failures = 0
            wait = REFRESH_MINUTES * 60
        except Exception as exc:
            # Keep serving whatever we already have, and try again soon.
            wait = RETRY_SECONDS[min(failures, len(RETRY_SECONDS) - 1)]
            failures += 1
            log.warning(
                "Station refresh failed (attempt %s), retrying in %ss: %s",
                failures, wait, exc,
            )

        _stop_refreshing.wait(wait)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start background refreshing if Fuel Finder is configured.

    Without credentials the app still runs, on the built-in sample data -
    steps 1 to 4 must keep working for anyone who clones this repo.
    """
    thread = None
    if load_settings().is_configured:
        thread = threading.Thread(target=_refresh_loop, daemon=True, name="brimful-refresh")
        thread.start()
        log.info("Background refresh started, every %s minutes", REFRESH_MINUTES)
    else:
        log.info("Fuel Finder not configured: serving the built-in sample data")

    yield

    _stop_refreshing.set()
    if thread:
        thread.join(timeout=5)


app = FastAPI(title="Brimful", version="0.1.0", lifespan=lifespan)


@app.get("/api/stations")
def get_stations(
    lat: float = Query(..., ge=-90, le=90, description="Latitude of the search centre"),
    lng: float = Query(..., ge=-180, le=180, description="Longitude of the search centre"),
    fuel: Literal["E10", "E5", "B7_STANDARD", "B7_PREMIUM"] = Query(
        "E10", description="Fuel grade, as the Fuel Finder API names them"
    ),
    radius: float = Query(5, gt=0, le=50, description="Search radius in miles"),
    drive: bool = Query(True, description="Look up driving times from OSRM"),
) -> dict:
    """Stations within `radius` miles that sell `fuel`, cheapest first.

    Stations that don't sell the chosen fuel are left out rather than shown
    with a blank price - a forecourt with no E5 is not an E5 option.
    """
    # Live data when it has loaded, the built-in sample otherwise, so the
    # map is never blank while the first fetch is running.
    source = store.stations if store.is_loaded else FALLBACK_STATIONS
    found = []

    for station in source:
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
                "postcode": station.get("postcode", ""),
                "price": price,
                "distance_miles": round(distance, 2),
                "updated": station.get("updated_by_fuel", {}).get(fuel),
                "motorway": station.get("motorway", False),
                "supermarket": station.get("supermarket", False),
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
        "live_data": store.is_loaded,
        "stations": found,
    }


@app.get("/api/fuels")
def get_fuels() -> dict:
    """The fuel grades the front end may ask for."""
    return {"fuels": [{"code": code, "label": FUEL_LABELS[code]} for code in FUELS]}


@app.get("/api/status")
def get_status() -> dict:
    """Whether live data has loaded, and how old it is."""
    return store.status()


@app.get("/")
def index() -> FileResponse:
    """Serve the map page.

    Serving the page from the same origin as the API means no CORS setup,
    and 127.0.0.1 counts as a secure context, so "Locate me" works.
    """
    return FileResponse(PROJECT_ROOT / "index.html")
