# EoinAir

Flight finder for Irish school holiday travel.

## Stack

- Backend: FastAPI, Python 3.13, `uv`, Google Flights via `swoop` and `fast-flights`, Ryanair, Aer Lingus, optional open-source easyJet, SerpApi and Duffel.
- Frontend: Next.js 16, React 19, TypeScript, Tailwind CSS.

## Setup

Create `.env` from the example. No key is required.

```bash
cp .env.example .env
```

### Backend

```bash
cd backend
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. The frontend proxies `/api` to `http://127.0.0.1:8000` by default.

## Make targets

```bash
make install     # install backend and frontend dependencies
make dev         # run backend and frontend together
make test        # backend tests
make lint        # frontend ESLint
make typecheck   # frontend TypeScript check
make build       # frontend production build
make test-live   # optional live provider smoke tests
make e2e         # Playwright browser smoke test
```

## Providers

- `auto` runs Google Flights, fast-flights, Ryanair, Aer Lingus, easyJet (when `EASYJET_COOKIES` is configured), SerpApi Google Travel Explore (when configured), and Duffel (when configured), then merges the results.
- `google_flights` is the free no-key provider using `swoop.search()`. It fans out over real origin/destination route pairs and calls the exact-date Google Flights shopping endpoint, so dates, outbound times, and roundtrip prices are real. It does not expose return departure times.
- `fast_flights` is a second free Google Flights provider using `fast-flights`. It exposes return departure times, so it can satisfy return-time filters. It is subject to Google's consent/rate limits.
- `ryanair` is fast and includes outbound and return times, but its fare feed only lists flights already on sale, so far-future dates may not appear yet.
- `serpapi` uses Google Travel Explore. It searches origin/date/destination targets and returns deals with prices, stops, duration, airline and a Google Flights link. Country targets use `arrival_area_id`, city and airport targets use `arrival_id`. It has no departure times, so time filters skip it. `fast` samples one date pair, `thorough` three, and `max` six per origin, capped by `SERPAPI_MAX_REQUESTS`; with several date windows, fast mode still reserves one date pair per window up to the cap.
- `duffel` uses the official Duffel API and can return bookable fares from carriers such as easyJet and Aer Lingus. It requires `DUFFEL_API_KEY`.
- `aerlingus` uses Aer Lingus’s public Sputnik fare service. It combines cached one-way outbound and return fares, returns direct-only results without departure times, and is skipped for time filters or indirect-only searches. The Sputnik key can be overridden with `AERLINGUS_API_KEY`.
- `easyjet` is the open-source provider adapted from the MIT-licensed splitfare project. It uses easyJet’s Akamai-gated homepage fare-calendar endpoint and needs `EASYJET_COOKIES` exported from a real browser session on a residential IP. Without cookies it returns a clear setup notice.
- `swoop` remains available as a legacy deals provider. The old deals feed ignores requested dates and is no longer used by `auto`.
- `fast` search depth checks up to 18 real routes per departure airport. `thorough` checks up to 60 per airport with more date pairs and takes longer. `max` uses the full discovered route universe from current airline schedules, capped by `ROUTE_UNIVERSE_LIMIT`.
- When route or provider request caps leave part of the search uncovered, the response includes a coverage notice explaining what was checked.
- Responses include a `recommendations` list: the cheapest sensible separate round trip for each destination, choosing the cheapest selected origin if several serve the same place. Each recommended trip returns to its own departure airport. The UI shows these above the full result list with a combined total.
- Destination modes are `regions`, `countries`, `cities`, `airports`, and `anywhere`. Countries accept names or ISO codes, cities match airports in that city, and airports use IATA codes. Explicit destinations override the region filter, including allowing UK airports when selected directly. Country Travel Explore targeting uses `data/country_kgmids.json` (Freebase ids from Wikidata).
- `flexible` date mode searches the selected weekdays inside the holiday window. `exact` date mode searches only the two dates shown in the UI. `range` date mode searches every outbound date against every return date in each date window; the UI can add several separate date windows, all required to sit inside the holiday window.
- For teachers and long school breaks, the summer trip-length presets include `5 days-3 weeks`; choose all weekdays to allow any trip of that length inside the selected window.
- easyJet is available through the optional open-source provider and through Duffel when configured; Google may also include easyJet fares.
- Responses are cached briefly and the in-memory cache is bounded by `CACHE_MAX_ENTRIES`.
- Responses include `provider_stats` with per-provider result counts and elapsed seconds.

## Route data

All search depths combine several route sources:

- `data/airline_routes.json`, a bundled snapshot of the weekly [Jonty airline-route-data](https://github.com/Jonty/airline-route-data) feed containing routes from DUB, NOC, BFS, BHD, LDY and SNN. It refreshes from GitHub every seven days into `data/airline_routes.cache.json`.
- `data/official_routes.json`, supplements parsed from the departure airports' own destination pages and sitemaps (Dublin, Shannon, Ireland West, City of Derry, Belfast International and Belfast City). Seasonal and charter routes are cached in `data/official_routes.cache.json`.
- SerpApi Google Travel Explore is also used for origin-only destination discovery. It only keeps direct results and caches each origin for seven days in `data/serpapi_routes.cache.json`; without `SERPAPI_API_KEY` it is skipped.

Live Ryanair route data is still merged in, and the older OpenFlights snapshot remains as an additional fallback. If a remote source is unavailable, the bundled snapshot or last successful cache is used.

Tune this with `AIRLINE_ROUTES_*`, `OFFICIAL_ROUTES_*`, `SERPAPI_ROUTES_*`, `ROUTE_UNIVERSE_LIMIT`, and the per-airport `GOOGLE_FLIGHTS_FAST_LIMIT` / `GOOGLE_FLIGHTS_THOROUGH_LIMIT` route caps.

## Holiday data

`data/holidays.json` contains 2026/27 and 2027/28 Irish school holiday windows. Dates are the first and last days off, with `reopen` storing the first school day back. Custom dates can be entered in the UI.

## Tests

```bash
make test
```

Backend tests cover date windows, destination targeting, holiday data, filters, provider normalization, fallback, and caching. They do not make live network calls.

Live provider checks are marked `live` and skipped unless requested:

```bash
make test-live
```

Frontend browser smoke tests use Playwright:

```bash
cd frontend
npx playwright install chromium
npx playwright install-deps chromium   # may require root
npm run test:e2e
```
