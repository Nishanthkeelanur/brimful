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

## Still to confirm

- Exact token endpoint URL (the portal showed only `POST:` with no host).
- Whether station details and prices really are separate endpoints paged at
  500 a time, and whether an incremental fetch exists.
- Rate limits and pagination - see "Developer guidelines".
- Fair use policy and the required data licence credit, before going public.
