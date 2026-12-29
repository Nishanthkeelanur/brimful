# Brimful

**The cheapest fuel near you, on a map.** Search by postcode or device
location, see nearby forecourts ranked by price per litre, and find out how
far each one really is — by road, not as the crow flies.

Built with FastAPI and Leaflet against the UK Government's
[Fuel Finder](https://www.gov.uk/guidance/access-the-latest-fuel-prices-and-forecourt-data-via-api-or-email)
open fuel price data.

> **Status: in progress.** Steps 1–6 of 7 are complete. The site runs on
> **live Fuel Finder data — 8,141 UK forecourts**, refreshed every 15 minutes
> in about 3.5 seconds. Only deployment is left.

## What it does

- **Locate me** or a postcode, either one moves the map
- Fuel picker: E10 unleaded, E5 super, B7 diesel, premium diesel
- Distance picker from 1 to 25 miles
- Price-labelled pins on the map, cheapest in green
- A ranked list with price, **drive time and road distance**, and how old each
  price is
- Stale prices flagged in red; a Directions link per station

## Why drive time, not straight-line distance

Straight-line distance misleads. In the test data, Shell Narborough Road is
**1.09 miles away as the crow flies and 1.99 miles by road** — an 83%
understatement, because of where the river and railway are.

Brimful asks [OSRM](https://project-osrm.org/) for real driving times. One
`/table` request returns times to every station at once, so a search with 50
stations costs one request, not 50. Results are cached on coordinates rounded
to ~11 m, so GPS jitter reuses the answer.

If OSRM is slow or down, the page falls back to straight-line distance **and
says so** rather than quietly presenting one as the other.

## Running it

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run uvicorn app.main:app --reload --port 8000
```

Then open <http://127.0.0.1:8000>.

Open it at `127.0.0.1`, not by double-clicking `index.html`. Browsers only
allow geolocation on `https` or localhost, so **Locate me** will refuse to run
from a `file://` page — by design, with a message explaining why.

### Tests

```bash
uv run pytest
```

91 tests, and none of them touch the network: OSRM is faked, and the API tests
pass `drive=false`. A suite that needs the internet is a suite that fails on a
train.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /` | The map page |
| `GET /api/stations?lat=&lng=&fuel=E10&radius=5&drive=true` | Stations in range, cheapest first |
| `GET /api/fuels` | Fuel grades the front end may request |
| `GET /api/status` | Whether live data has loaded, and how old it is |

```bash
curl "http://127.0.0.1:8000/api/stations?lat=52.6369&lng=-1.1398&fuel=E10&radius=5"
```

Stations that don't sell the requested fuel are omitted rather than shown with
a blank price — no pump is different from no price. Ties on price break on
distance, so the nearer of two equally priced stations wins.

## Why there is a back end

The Fuel Finder client secret must never reach the browser, where anyone could
read it with F12. The browser talks to Brimful; only Brimful talks to Fuel
Finder. The back end also caches and refreshes prices on a timer, so a hundred
visitors cause one upstream fetch rather than a hundred.

## Decisions worth knowing about

- **Prices are stored as pence per litre** (`139.9`), matching the shape of the
  real API, so swapping fake data for live data is a swap and not a rewrite.
- **Fuel codes follow the live API**: `E10`, `E5`, `B7_STANDARD`,
  `B7_PREMIUM`. The portal's `unleaded` example does not appear in real data.
  `B10` and `HVO` exist but at a handful of forecourts, so v1 omits them.
- **Closed forecourts are dropped**, not ranked. A station flagged
  `temporary_closure` or `permanent_closure` must never be offered as the
  cheapest.
- **Prices are routinely days old, and that is normal.** The 30-minute rule
  covers reporting a *change*. Brimful flags a price only after 14 days.
- **Data is fetched once and cached**, refreshed every 15 minutes on a
  background thread. A failed refresh keeps the previous data rather than
  emptying the map. Without credentials the app serves built-in sample data,
  so steps 1–4 work for anyone cloning this repo. See
  [`docs/fuel-finder-notes.md`](docs/fuel-finder-notes.md).
- **Location is used and dropped.** Coordinates are used for the search only —
  never stored, never logged.
- **Station names are escaped** before going anywhere near `innerHTML`; they
  come from an external API.
- **The public OSRM demo server is rate-limited with no uptime guarantee.**
  Self-host it before this goes anywhere real.

## Build order

1. ✅ Map page with made-up stations
2. ✅ Locate me and postcode search, via [postcodes.io](https://postcodes.io)
3. ✅ FastAPI back end, with tests for the distance maths
4. ✅ Page wired to the back end — works end to end on fake data
5. ✅ Fuel Finder OAuth token flow
6. ✅ Real data, refreshed in the background
7. ⬜ Deploy

### Ideas beyond version 1

- **Is it worth the drive?** Subtract the fuel burned getting there, so "2p
  cheaper, 6 miles away" shows as the loss it is. The drive-time groundwork is
  already in.
- **Price history** — store each fetch and show whether prices nearby are
  rising or falling.

## Configuration

Copy `.env.example` to `.env` and fill it in:

```
FUEL_FINDER_CLIENT_ID=your_client_id
FUEL_FINDER_CLIENT_SECRET=your_client_secret
FUEL_FINDER_TOKEN_URL=https://.../token
FUEL_FINDER_API_BASE=https://.../v1
```

Get these from the Fuel Finder developer portal via the **information
recipients** journey — not the motor fuel trader one, which is for companies
that sell fuel and submit prices. Start with test credentials.

`.env`, `.env.*` and `*.env` are all gitignored. If you are on Windows, check
the file is named exactly `.env` and not `.env.txt` — Notepad adds the
extension silently, and a rule matching only `.env` will not catch it.

## Deploying to Render

[`render.yaml`](render.yaml) is a blueprint: in Render choose **New →
Blueprint**, point it at this repo, and it will read the build and start
commands. Then set four values in the dashboard — never in the repo:

```
FUEL_FINDER_CLIENT_ID
FUEL_FINDER_CLIENT_SECRET
FUEL_FINDER_TOKEN_URL
FUEL_FINDER_API_BASE
```

Notes on the free tier:

- **It sleeps after 15 idle minutes** and takes a moment to wake. On waking,
  the station cache reloads in about 3.5 seconds. While it does, the page
  shows a clear banner saying it is on sample data, and polls until real
  prices arrive — it never passes the sample off as real.
- **One worker, deliberately.** Each worker keeps its own cache and its own
  refresh thread, so two would double the upstream traffic and hold two
  copies of 8,000 stations in 512 MB.
- Render serves over HTTPS, so **Locate me** works in production.

## Licence and attribution

GOV.UK publishes its content under the **Open Government Licence v3.0**, and
the app footer carries the standard statement: *"Contains public sector
information licensed under the Open Government Licence v3.0."* The Fuel
Finder developer guidelines ask only that you "attribute data sources
appropriately" — no specific wording is required.

**One thing to settle before making this public:** those same guidelines say
*"Don't redistribute raw API data"*, which is not reconciled anywhere with
the OGL footer. Brimful serves derived data — filtered, sorted, joined to
drive times — rather than the raw feed, which is probably outside that
restriction, but the documentation does not settle it. Ask the Fuel Finder
team. See [`docs/fuel-finder-notes.md`](docs/fuel-finder-notes.md).

Rate limits are 100 requests a minute and one concurrent request. A full
fetch is ~34 requests; a price-only refresh is ~17.

## Credits

- Fuel price data: UK Government Fuel Finder, © Crown copyright
- Maps: [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors
- Routing: [OSRM](https://project-osrm.org/)
- Postcodes: [postcodes.io](https://postcodes.io)

Prices are shown as reported and may be out of date. Always check at the pump.
