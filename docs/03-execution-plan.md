# 03 — Execution Plan

The target design and the step-by-step build plan. Principle throughout:
**do the expensive work once, offline; keep the request path geometric,
in-memory, and dependency-light.**

## 1. Architecture at a glance

```
                          ONE-TIME (offline)                 PER-REQUEST (fast, sub-second)
                          ────────────────────               ──────────────────────────────
CSV ──load_fuel_stations──▶ clean + dedup + geocode ──▶ DB    request(start, finish)
                                                          │       │
                                                          │       ├─ geocode start+end   (≤2 geocode calls, cached)
                                                          │       ├─ OSRM route            (1 routing call) ◀── only external call class that matters
                                                          ▼       ▼
                                          in-memory StationIndex ── corridor filter (grid) ── optimal-fuel DP/greedy
                                                                                                   │
                                                                                                   ▼
                                                                        GeoJSON route + stops + total cost
```

External-call budget per request: **1 routing call** (OSRM) + **≤2 geocoding
calls** (start, finish; cached so repeats are 0). **Zero** per-request station
geocoding. Comfortably inside the "1 ideal, 2–3 acceptable" rule (geocoding and
routing are distinct call classes; routing stays at 1).

## 2. Data layer — `load_fuel_stations` rewrite

Offline management command, run once after migrate:

1. Read CSV, **skip Canadian rows** (State ∈ {AB,BC,MB,NB,NS,ON,QC,SK,YT}).
2. **De-duplicate by `truckstop_id`**, keeping the **mean** retail price across
   that ID's repeated rows (averages the repeated snapshots; documented in code
   + README). *(Decided — see §9.)*
3. **Geocode by (City, State)** — *state always included* to resolve the 435
   ambiguous city names (doc 1, §6). Strategy, cheapest-first:
   - **Primary: a bundled offline US city→centroid lookup** (e.g. the free
     SimpleMaps "US Cities" basic CSV, public-domain-ish, ~30k cities, shipped
     in `fuel_optimizer/data/`). (City, State) → (lat, lng) is an **instant,
     offline, zero-API** dictionary lookup that covers the vast majority of the
     3,893 pairs. This is the recommended path — no rate limits, fully
     reproducible.
   - **Fallback: US Census Bureau Batch Geocoder** (free, no key, US-only) or a
     one-time Nominatim pass (1 req/s) for the residual unmatched pairs, results
     written back to the offline lookup so the build stays reproducible.
   - Log the count of any pairs that cannot be resolved; they are simply
     excluded from corridor consideration.
4. Persist with **`bulk_create`** (batched) — one pass, not 6k round-trips (N7).
5. Print a summary: rows read, Canadian skipped, IDs deduped, geocoded,
   unresolved, final station count.

Idempotent: a `--reset` flag truncates the table first so re-runs are clean.

**Decided (§9):** dedup = **mean price** per `truckstop_id`; geocoding =
**bundled offline centroid dataset** (reproducible, zero-API), with a one-time
API fallback only for residual unmatched (City, State) pairs.

## 3. In-memory spatial index — `StationIndex`

Loaded once at process start (Django `AppConfig.ready()` or lazy singleton) from
the DB into a light structure. No PostGIS, no numpy/scipy needed for 6k points.

- Bucket every station into a dict keyed by a **rounded (lat, lng) grid cell**
  (~0.5° ≈ 35 mi cells). Querying "stations within R miles of point P" touches
  only P's cell and its 8 neighbours → effectively O(1) per query.
- Store per station: `(lat, lng, price, id, name, city, state, address)`.

This replaces B1/B2/N2 entirely: corridor membership is computed from geometry
against memory, with **no network and no per-request DB scan**.

## 4. The fueling algorithm (the heart of "optimal")

### 4a. Build the route as cumulative arc-length

From the OSRM `geometry.coordinates` (list of [lng,lat]), compute cumulative
**great-circle distance** between consecutive vertices → `cum_miles[i]`. This
gives an exact mileage-along-route for every vertex and fixes N3. `total_miles
= cum_miles[-1]`.

### 4b. Find candidate fuel stations *on the corridor*, with their mileage

- Walk the polyline; every ~10–25 miles emit a sample point with its
  `cum_miles`.
- For each sample point, query `StationIndex` for stations within a **corridor
  buffer** (recommend **20–25 mi**; widen to 50 only if a leg would otherwise be
  infeasible). Tag each found station with the `cum_miles` of the nearest sample
  → its **position along the route**.
- De-dup stations that match multiple samples (keep nearest). Sort by position.

Result: an ordered list of reachable stations `S = [(pos_miles, price, station)]`,
plus synthetic endpoints at `pos=0` (start) and `pos=total_miles` (finish).

### 4c. Optimal refuelling (the classic "gas station problem")

Goal: minimise total dollars to traverse from `pos=0` to `total_miles` with a
tank holding **500 miles of range** (50 gal × 10 mpg). Assumption stated in the
response: **start with an empty tank, finish empty** — i.e. we account for the
full `total_miles/10` gallons (matches "total money spent on fuel"). Documented
and swappable to "start full" via a one-line constant if the reviewer prefers.

Provably-optimal **greedy** (works because price is the only cost and tank is a
simple range cap):

```
pos = 0, tank_miles = 0, cost = 0, stops = []
while pos < total_miles:
    reachable = stations with pos < s.pos <= pos + RANGE          # incl. finish
    if none: return INFEASIBLE (gap > 500 mi with no station)
    cheaper = cheapest reachable station strictly cheaper than current station's price
    if cheaper exists:
        # buy just enough to reach it
        buy_miles = max(0, cheaper.pos - pos - tank_miles)
    else:
        # no cheaper ahead in range → fill the tank, hop to cheapest reachable
        target = cheapest reachable station (or finish if finish is reachable)
        buy_miles = min(RANGE, target.pos - pos) - tank_miles ... (fill to range)
    gallons = buy_miles / 10
    cost += gallons * current_price ; record stop(station, gallons, price, $)
    advance pos to next chosen station; tank_miles -= distance travelled
```

Equivalent and simpler to implement correctly is the **priority-queue variant**:
drive forward; whenever the tank can't reach the next station, "retroactively"
buy the cheapest fuel from the cheapest station already passed and still within
the range window. Both yield the global minimum. We will implement one, unit-test
it against brute force on small inputs (doc §6).

- **Total fuel cost** = Σ(gallons bought × price) — exact, no over-buy (fixes B3).
- **Total gallons** must equal `total_miles / 10` (assertion in tests).
- If start→finish ≤ 500 mi: **0 stops**, cost = 0 (we never need to buy en route
  under the empty-start/empty-finish… — see note: if we account full trip fuel,
  a ≤500 trip still needs `total/10` gallons; we report the single cheapest
  in-range stop). The start-tank assumption is the one knob here and is stated
  in the response so the number is unambiguous.

## 5. API contract

`POST /api/optimize/`  (also accept `GET` with query params for easy Postman/browser demo)

Request:
```json
{ "start_location": "Dallas, TX", "finish_location": "Chicago, IL" }
```

Success `200`:
```json
{
  "start": {"query": "Dallas, TX", "lat": 32.7767, "lng": -96.7970},
  "finish": {"query": "Chicago, IL", "lat": 41.8781, "lng": -87.6298},
  "total_distance_miles": 925.4,
  "total_gallons": 92.54,
  "total_fuel_cost": 297.13,
  "fuel_stops": [
    {
      "sequence": 1,
      "name": "…", "city": "…", "state": "…", "address": "…",
      "lat": 0.0, "lng": 0.0,
      "price_per_gallon": 3.099,
      "distance_from_start_miles": 412.0,
      "gallons_purchased": 41.2,
      "segment_cost": 127.68
    }
  ],
  "route": { "type": "LineString", "coordinates": [[lng,lat], …] }
}
```

- **"Map of the route":** return the route as a **GeoJSON `LineString`** and the
  stops as point features. For the demo we also expose
  `GET /api/optimize/map/?…` that renders the same data as a **Leaflet/Folium
  HTML map** (clickable, screenshot-friendly for Loom). The raw GeoJSON can be
  pasted into geojson.io as a fallback visual.
- Errors: `400` (bad/missing/unparseable input, US bounds check),
  `422` (route infeasible — gap > 500 mi with no station),
  `502` (OSRM/geocoder upstream failure), `500` (unexpected, generic message —
  no internal leakage; fixes B4).
- Optional: validate that geocoded start/finish fall inside a US bounding box;
  reject foreign coordinates with a clear `400`.

## 6. Testing & verification

- **Unit — fueling math:** brute-force optimal vs greedy on small random station
  sets (assert equal cost); assert `Σ gallons == total/10`; assert monotonic
  `pos`; assert INFEASIBLE raised on a >500 gap.
- **Unit — arc-length:** known coordinate pairs → known mileage (±1%).
- **Unit — loader:** Canadian rows dropped, duplicate IDs collapsed to min price.
- **API smoke (mock OSRM + geocoder):** one canned route → asserts on stop count,
  total cost, and GeoJSON shape; **no live network in tests.**
- **Performance check:** a real Dallas→Chicago call returns in **< 1 s** after
  warm load (recorded for the Loom).

## 7. Performance budget (per request)

| Step | Network | Target time |
|------|---------|-------------|
| Geocode start+finish | ≤2 (cached → 0 on repeat) | ~100–300 ms cold |
| OSRM route | **1** | ~200–500 ms |
| Build cum-arclength | 0 | < 5 ms |
| Corridor filter (grid) | 0 | < 20 ms |
| Optimal fueling | 0 | < 5 ms |
| Serialize | 0 | < 5 ms |
| **Total (warm)** | **1 route + 0–2 geocode** | **sub-second** |

## 8. Phased build plan (fits the 3-day window)

**Phase 0 — hygiene (≈30 min)**
- `requirements.txt`, `.gitignore` (drop `db.sqlite3`, `venv/`, `__pycache__`).
- Secrets/`DEBUG`/`ALLOWED_HOSTS` from env; add minimal `REST_FRAMEWORK` config.

**Phase 1 — data layer (≈3–4 h)**
- Rewrite `load_fuel_stations`: filter CA, dedup→min price, geocode via offline
  centroid dataset (+fallback), `bulk_create`, summary output. (doc §2)
- Bundle the city-centroid dataset under `fuel_optimizer/data/`.
- Loader unit tests.
- ✅ Acceptance: `migrate && load_fuel_stations` yields ~6.1k US stations, ~100%
  with coordinates, in one pass; re-run is idempotent.

**Phase 2 — spatial index + corridor (≈3 h)**
- `StationIndex` grid (load-once). Corridor sampler + buffer query. (doc §3, §4b)
- ✅ Acceptance: given a route polyline, returns ordered on-corridor stations
  with positions, in < 50 ms, zero network.

**Phase 3 — fueling algorithm (≈4 h)**
- Cum-arclength + optimal refuelling + cost. (doc §4)
- Unit tests incl. brute-force equivalence. (doc §6)
- ✅ Acceptance: total gallons == total/10; cost matches brute force; INFEASIBLE
  handled.

**Phase 4 — view/serializers/map (≈3 h)**
- Slim `RouteOptimizerView` to: validate → geocode → 1 OSRM call → corridor →
  fuel algo → serialize GeoJSON. Add the Leaflet/Folium render endpoint.
  Proper error codes. (doc §5)
- API smoke tests with mocked upstreams.
- ✅ Acceptance: Dallas→Chicago returns correct stops + map + cost, sub-second,
  exactly 1 routing call.

**Phase 5 — docs + demo (≈2 h)**
- README run steps; Postman collection; sample requests.
- Record ≤5-min Loom: Postman call + code tour. (deliverable)

## 9. Decisions — LOCKED (signed off before coding)

1. **Dedup price rule:** ✅ **mean** retail price per `truckstop_id`.
2. **Geocoding source:** ✅ **bundled offline city-centroid dataset**
   (reproducible, zero-API); one-time API fallback only for residual unmatched
   (City, State) pairs.
3. **Start-tank assumption:** ✅ **empty-start / empty-finish** — account for the
   full trip's fuel (`total_miles / 10` gallons); matches "total money spent."
4. **Map output:** ✅ **GeoJSON in the main response + a rendered Leaflet/Folium
   HTML map endpoint** for the Loom screenshot.
5. **Corridor buffer:** **20–25 mi** default, auto-widen to 50 mi only to keep a
   leg feasible. *(Default, no fork.)*

These were the only forks that change output numbers. Implementation proceeds
Phase 0 → 5 per §8.
