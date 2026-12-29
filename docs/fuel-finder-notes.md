# Fuel Finder API notes

Observed in the Fuel Finder Developer Portal on 2026-12-29. The portal needs
a GOV.UK One Login, so these are written down rather than re-read each time.
Anything here should still be checked against the portal before step 5.

## Access route

Two journeys exist, and they are easy to confuse:

- **Motor fuel trader** - companies that *sell* fuel and submit prices.
  Requires an organisation admin to register the company and invite you.
  Cannot be self-registered. **Not us.**
- **Information recipient** - applications that *consume* the data. **This is
  Brimful.** Within it, choose the API rather than the emailed file, because
  the back end refreshes on a timer.

Landing on "Unauthorised access - Organisation: Not recognised" means you went
down the trader journey by mistake.

## Authentication

OAuth 2.0 client credentials, in both test and production:

```
POST (token endpoint)
Content-Type: application/x-www-form-urlencoded

grant_type=client_credentials
&client_id=YOUR_CLIENT_ID
&client_secret=YOUR_CLIENT_SECRET
&scope=fuelfinder.read
```

Response: `{ "access_token": "eyJhbGciOi...", "token_type": "Bearer", "expires_in": 3600 }`

Then `Authorization: Bearer ACCESS_TOKEN` on each request. A missing, expired
or invalid token gives **401**, not the 403 mentioned on a forum - that was
most likely a wrong scope or a test/production mismatch.

Tokens last ~3600s, so cache and refresh rather than fetching one per request.

## Corrections to the brief

- The brief uses fuel codes **E10 / E5 / B7**. The portal's own example is
  `GET /v1/prices?fuel_type=unleaded`, so the API names fuels differently.
  **A mapping is needed.** Confirm the exact accepted values against the
  "API fields guide" before step 5.
- Environments are **test** and **production** with separate credentials.
  Build against test.

## Confirmed by a live call, 2026-12-29

Token endpoint (verified working):

    POST https://www.fuel-finder.service.gov.uk/api/v1/oauth/generate_access_token

API base:

    https://www.fuel-finder.service.gov.uk/api/v1

**Responses are wrapped in an envelope**, which the portal's documented
example did not show:

    {"success": true, "data": {"access_token": "...", "token_type": "Bearer",
     "expires_in": 3600, "refresh_token": "..."}}

The client reads `data` when present and falls back to the top level.

Other observations from the live response:

- The access token is a JWT. Its payload carries `client_id`,
  `info_recipient_id` and `kind: public` - so a token is not opaque, and
  must be treated as a credential, not logged or printed.
- A `refresh_token` is issued as well. Not used: re-running the client
  credentials grant is simpler, and the token lasts an hour.
- `expires_in` is 3600, matching the documentation.

## The data endpoints, confirmed live 2026-12-29

Both take `batch-number` (1-based) and `effective-start-timestamp`. Any other
query parameter is a 400, and the error names the allowed ones - a useful way
to discover the API.

| Endpoint | What it holds |
| --- | --- |
| `GET /pfs?batch-number=N` | Station details: name, brand, location, amenities, opening times |
| `GET /pfs/fuel-prices?batch-number=N` | Prices per station |

- **500 records a batch**, as the brief guessed. Batch 17 was the last and
  held 170 rows, so about **8,170 stations** with prices.
- **There is no pagination metadata**: no total, no next link, no header.
  Walk batches until a 404. The last batch is a short one.
- Both responses are a **bare JSON list**, not the `{"success", "data"}`
  envelope the token endpoint uses. Errors *are* enveloped, and nested three
  deep. Handle both.
- **Join key is `node_id`**, a 64-character hex string, present in both.
- `effective-start-timestamp` is the incremental fetch: use the last run's
  time to pull only what changed.

### Fuel codes - the brief was right, the portal example was not

Real values seen in one batch of 500 stations:

| Code | Stations | Meaning |
| --- | --- | --- |
| `E10` | 499 | Unleaded |
| `B7_STANDARD` | 496 | Diesel |
| `E5` | 413 | Super unleaded |
| `B7_PREMIUM` | 287 | Premium diesel |
| `B10` | 5 | High-blend biodiesel |
| `HVO` | 4 | Hydrotreated vegetable oil |

So the brief's `E10`/`E5`/`B7` is nearly right. **`fuel_type=unleaded` from
the portal's authentication example does not appear in the live data** - that
example was misleading. The only mapping needed is `B7` -> `B7_STANDARD`,
with `B7_PREMIUM` as a possible fourth option for the picker. `B10` and `HVO`
are too rare to show in version 1.

Prices are **pence per litre** as floats (`143.9`), confirming the brief.
Each price carries `price_last_updated` and
`price_change_effective_timestamp` as ISO 8601 with a `Z` suffix.

### Station record shape

`/pfs` gives `node_id`, `trading_name`, `brand_name`, `public_phone_number`,
`temporary_closure`, `permanent_closure`, `is_motorway_service_station`,
`is_supermarket_service_station`, `amenities`, `opening_times`, and a
`location` object with `address_line_1`, `city`, `county`, `postcode`,
`latitude` and `longitude`.

Note `temporary_closure` and `permanent_closure`: a closed forecourt must not
be offered as the cheapest option.

## Price freshness in practice

Live data shows most prices are **days old**, not minutes: around Leicester,
timestamps ranged from 5 to 13 days. The 30-minute reporting rule covers
reporting a *change*, so an untouched price means the price has not moved,
not that the feed is broken.

A short staleness threshold therefore paints every result red and teaches
people to ignore the flag. Brimful marks a price doubtful only after
**14 days**.

## Performance

A full fetch is ~34 requests (17 batches from each endpoint). With a pooled
`httpx.Client` that takes **about 3.5 seconds**. Calling `httpx.get` directly
instead, so every request pays for its own TLS handshake, took 21 seconds
standalone and over a minute under the server - a 6x to 18x difference for
one pooled client.

## Licence, attribution and limits (checked 2026-12-29)

Read from the GOV.UK guidance page and the developer portal's public pages.

**Licence.** The GOV.UK page footer says "All content is available under the
Open Government Licence v3.0, except where otherwise stated", with Crown
copyright. No page states a licence specifically for the price data, and
nothing says "otherwise stated" for it.

**Attribution.** No required wording anywhere. The developer guidelines say
only "Attribute data sources appropriately". Brimful uses the standard OGL
statement in the page footer.

**Rate limits** (developer guidelines):

- 100 requests per minute per client
- **1 concurrent request** per client
- Exceeding them returns HTTP 429

A full fetch is ~34 requests, well inside 100/minute, and the fetcher is
sequential so concurrency is 1. In practice a **403** has also been seen from
`/pfs` after several full fetches in quick succession; a fresh token cleared
it immediately, so the client retries once with a new token on 401 and 403.

**Suggested cache TTLs**: station data 1 hour, prices 15 minutes. Brimful
follows this - station details are reused for an hour while prices refresh
every 15 minutes, halving each cycle from ~34 requests to ~17.

**Test credentials** "must not be used for performance testing or
high-volume traffic". Switch to production credentials before deploying.

### Unresolved: "Don't redistribute raw API data"

The developer guidelines say this plainly, and it is not reconciled anywhere
with the OGL v3.0 footer, which would normally permit redistribution.

Brimful serves derived data - filtered by location and fuel, sorted by
price, joined to drive times - not the raw feed. That is probably outside
"raw", but it is a judgement call, not something the documentation settles.

**Ask the Fuel Finder team before making the site public.** No terms-of-use
document is linked from any page, so there is nothing else to read.

### Not stated anywhere

Commercial use, advertising, how long data may be stored, whether a
staleness warning is required, and whether derived data counts as "raw".

## Still to confirm

- Exact token endpoint URL (the portal showed only `POST:` with no host).
- Whether station details and prices really are separate endpoints paged at
  500 a time, and whether an incremental fetch exists.
- Rate limits and pagination - see "Developer guidelines".
- Fair use policy and the required data licence credit, before going public.
