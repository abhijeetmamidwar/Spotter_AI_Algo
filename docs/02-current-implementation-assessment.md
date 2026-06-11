# 02 — Current Implementation Assessment

A frank audit of what is already in the repo, what works, and the specific
defects that must be fixed to meet the requirements.

## What exists

```
route_optimizer/        Django 6.0.6 project (settings, urls, wsgi/asgi)
fuel_optimizer/
  models.py             FuelStation (id, name, address, city, state,
                          rack_id, retail_price, lat, lng) + indexes on
                          state & retail_price
  views.py              RouteOptimizerView (APIView) — the whole algorithm
  serializers.py        Request/response/station/stop serializers
  urls.py               POST /api/optimize/
  management/commands/
    load_fuel_stations.py   CSV → DB loader
  migrations/0001        initial schema
db.sqlite3              6,738 stations loaded; only 4 have coordinates
```

Dependencies installed: `Django 6.0.6`, `djangorestframework 3.17.1`,
`geopy 2.4.1`, `requests 2.34.2`, `geographiclib 2.1`.

## What is genuinely good (keep it)

- **Right stack & versions** — latest stable Django 6 + DRF, as required.
- **Correct external choices** — OSRM public server (free, no key) for routing;
  Nominatim (free) for geocoding. The route call uses `overview=full` +
  `geometries=geojson`, which is exactly the geometry we need.
- **Exactly one routing-API call per request** — meets the "1 call ideal" bar.
- **Sensible model** — `truckstop_id UNIQUE`, indexes on `state` and
  `retail_price`, nullable lat/long. Cost math constants (`VEHICLE_RANGE_MILES
  = 500`, `MILES_PER_GALLON = 10`) are correct and centralised.
- **Clean request validation** via a DRF serializer.

## Blocking defects

### B1 — On-demand geocoding makes a request take minutes (critical)

`db.sqlite3` has **6,734 of 6,738 stations with no coordinates.** In
`_calculate_optimal_fuel_stops` the code loops every station in the candidate
states and, when coordinates are missing, calls Nominatim **inside the request**
(`views.py:140-151`). Nominatim's public policy is **1 request/second**; a route
crossing a few populous states (TX alone has 790 stations) can trigger hundreds
of geocodes serially → **minutes per request**, and risks an IP ban. This is the
direct cause of failing both "fast" and "few external calls."
**Fix:** geocode once, offline; never geocode a station during a request.

### B2 — Reverse-geocoding to find "states along route" adds ~10 more network calls

`_get_states_along_route` (`views.py:196-220`) reverse-geocodes ~10 sampled
route points through Nominatim on every request. That is up to **10 extra
serial network round-trips** (plus the 2 forward geocodes for start/end), all
rate-limited. Even ignoring B1 this makes the endpoint slow and brittle.
**Fix:** derive corridor stations geometrically from the route polyline using
an in-memory spatial index — **zero** extra network calls.

### B3 — The fueling algorithm is not cost-optimal (correctness)

`_calculate_optimal_fuel_stops` places a stop every 500 miles and, at each,
picks the cheapest station within 50 mi, then assumes you **buy exactly 500
miles of fuel** at every stop (`views.py:154-192`). Problems:

- It **over-buys**: it charges 50 gal at every stop regardless of the distance
  actually remaining, so the **total cost is wrong** (the final leg is usually
  < 500 mi).
- It is **greedy-by-position, not by price** — it never exploits a cheaper
  station reachable a bit further on, so it does not minimise cost, which is the
  whole point ("optimal mostly means cost effective").
- A `current_distance` variable is tracked but never used to bound purchases.

**Fix:** implement the classic **optimal refuelling** algorithm (doc 3, §4):
look ahead within tank range, buy just enough to reach the next cheaper station;
otherwise fill up and jump to the cheapest station in range. Total fuel bought
must equal `total_distance / 10` gallons.

### B4 — Fragile fallbacks hide failure

- `_get_states_along_route` falls back to `['CA','TX','NY']` if reverse-geocode
  yields nothing (`views.py:220`) — silently routing fuel stops through three
  arbitrary states unrelated to the trip.
- `_state_to_abbreviation` falls back to `state_name[:2].upper()`
  (`views.py:244`), which can fabricate invalid state codes.
- Top-level `except Exception as e: return 500 {error: str(e)}`
  (`views.py:68-72`) leaks internal messages and flattens all errors to 500.

**Fix:** corridor selection becomes geometric (no state guessing), and errors
get specific status codes + safe messages (doc 3, §5).

## Non-blocking issues (fix while we're here)

- **N1 — `db.sqlite3` is committed** with a half-geocoded dataset. The DB should
  be rebuildable from the CSV via a documented command, not shipped as a binary
  artifact. Add it to `.gitignore`.
- **N2 — No spatial pre-filter.** `_find_cheapest_station_near_point` does a
  full Python loop with `geodesic()` over all candidate stations
  (`views.py:258-274`). Fine for tens of stations, wasteful for thousands; the
  in-memory grid index in doc 3 removes this.
- **N3 — `_get_point_at_distance` is index-proportional, not distance-proportional**
  (`views.py:246-256`): it maps target distance to a *vertex index* assuming
  vertices are evenly spaced along the route — they are not. Stops can be placed
  miles from the true mileage mark. Use **cumulative arc-length** instead.
- **N4 — `DEBUG=True`, empty `ALLOWED_HOSTS`, committed `SECRET_KEY`,
  no `rest_framework` config.** Acceptable for a demo; note it and read secrets
  from env for cleanliness.
- **N5 — `tests.py` is empty.** The requirements imply correctness; add unit
  tests for the fueling math and an API smoke test (doc 3, §6).
- **N6 — No `requirements.txt` / README run steps.** Reviewers must be able to
  `pip install -r … && migrate && load && runserver`. Add both.
- **N7 — Loader is O(n) DB round-trips** (`exists()` then `create()` per row).
  Use `bulk_create` + in-memory de-dup; also it keeps the first-seen (arbitrary)
  price for duplicate IDs instead of the cheapest (doc 1, §3).

## Requirement-by-requirement scorecard

| Requirement | Status today | After plan |
|---|---|---|
| Latest stable Django | ✅ 6.0.6 | ✅ |
| Start/finish US inputs | ✅ | ✅ |
| Route + map returned | ⚠️ geometry only | ✅ GeoJSON + render |
| 500 mi range, multi-stop | ⚠️ count ok, placement off (N3) | ✅ |
| Cost-optimal stops | ❌ not optimal (B3) | ✅ proven-optimal |
| Total fuel cost @10 mpg | ❌ over-counts (B3) | ✅ exact |
| Uses supplied CSV | ✅ (un-deduped) | ✅ deduped/cleaned |
| Free routing API | ✅ OSRM | ✅ |
| Fast response | ❌ minutes (B1/B2) | ✅ sub-second |
| ≤1–3 routing calls | ✅ 1 route, but many geocodes | ✅ 1 route + ≤2 geocode |
