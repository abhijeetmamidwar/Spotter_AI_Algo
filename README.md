# Fuel-Optimal Route API

A Django REST API that, given a **start** and **finish** in the USA, returns the
driving route, the **cost-optimal places to fuel up** along it (vehicle range
500 mi, 10 mpg), and the **total fuel cost** — using free, key-less map/routing
services and the supplied fuel-price file.

```
POST /api/optimize/        ->  route + fuel stops + total cost (JSON)
GET  /api/optimize/        ->  same, via query params
GET  /api/optimize/map/    ->  the same result drawn on an HTML map
```

## How it meets the assignment

| Requirement | How |
|---|---|
| Latest stable Django | Django **6.0.6** + DRF |
| Start/finish in the USA | geocoded + continental-US bounding-box check |
| Route + map | GeoJSON `LineString` in the response, plus an HTML map endpoint |
| 500 mi range, multiple fuel-ups | enforced by the fueling algorithm |
| **Cost-optimal** fuel-ups | provably-optimal "gas station" greedy (verified vs brute-force DP) |
| Total fuel cost @ 10 mpg | exact: `total_gallons = distance / 10`, priced per stop |
| Uses the supplied CSV | cleaned, de-duped, and geocoded offline into the DB |
| Free map/routing API | **OSRM** (routing) + **Nominatim** (geocoding) — both free, key-less |
| Fast | internal compute **~35 ms**; the only network is **1 OSRM call + ≤2 geocodes** |
| Few routing calls | **exactly one** OSRM call per request |

## Architecture in one picture

```
ONE-TIME (offline)                          PER-REQUEST (fast)
load_fuel_stations:                         optimize_route:
  CSV -> drop Canada -> dedupe(mean price)    geocode start+finish  (<=2 calls, cached)
      -> geocode by city centroid (offline)   OSRM route            (1 call)  <-- only one that counts
      -> bulk_create -> DB                     cumulative arc-length (0)
                                               corridor filter via in-memory grid (0)
            in-memory StationIndex  <--------- optimal fuel plan    (0)
                                               -> GeoJSON + stops + total cost
```

The expensive work (geocoding ~6.6k stations) happens **once, offline**. The
request path is geometric and in-memory, so it never scans the table or geocodes
a station. Full design rationale is in [docs/](docs/).

## Setup

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

python manage.py migrate
python manage.py load_fuel_stations --reset      # cleans + geocodes the CSV into the DB
python manage.py runserver
```

`load_fuel_stations` prints a summary; expect ~**6,614** US stations loaded
(8,151 rows → 620 Canadian dropped → de-duped to unique IDs → 99.8% geocoded).

## Usage

**POST** (JSON body):
```bash
curl -s -X POST http://127.0.0.1:8000/api/optimize/ \
  -H 'Content-Type: application/json' \
  -d '{"start_location": "Dallas, TX", "finish_location": "Chicago, IL"}' | jq
```

**GET** (query params — easy to paste in a browser):
```
http://127.0.0.1:8000/api/optimize/?start_location=Dallas,+TX&finish_location=Chicago,+IL
```

**Map** (open in a browser):
```
http://127.0.0.1:8000/api/optimize/map/?start_location=Dallas,+TX&finish_location=Chicago,+IL
```

### Example response (trimmed)

```json
{
  "start":  {"query": "Dallas, TX", "latitude": 32.7767, "longitude": -96.7970},
  "finish": {"query": "Chicago, IL", "latitude": 41.8781, "longitude": -87.6298},
  "vehicle": {"range_miles": 500.0, "miles_per_gallon": 10.0},
  "total_distance_miles": 966.5,
  "total_gallons": 96.65,
  "total_fuel_cost": 273.66,
  "fuel_stop_count": 6,
  "fuel_stops": [
    {"sequence": 1, "name": "One9 #1248", "city": "Wilmer", "state": "TX",
     "latitude": 32.59, "longitude": -96.68, "price_per_gallon": 2.756,
     "distance_from_start_miles": 0.0, "gallons_purchased": 50.0,
     "segment_cost": 137.78, "is_departure_fill": true}
  ],
  "route": {"type": "LineString", "coordinates": [[-96.797, 32.777], "..."]}
}
```

The `route` is valid GeoJSON — paste it into <https://geojson.io> to view it
without the map endpoint.

## The fueling model (what "optimal" means here)

We charge for the **entire trip's fuel** (`total_gallons = distance / 10`); there
is no free starting tank. The vehicle departs from the origin with an empty tank,
**fills up at the cheapest station near the start**, refuels en route, and arrives
empty. To minimise total dollars we apply the classic, provably-optimal rule:

- If a **cheaper** station is reachable within the 500-mi range, drive to the
  **nearest** one, buying only enough to get there (defer expensive fuel).
- Otherwise **fill the tank** and continue to the **cheapest** station in range.

Because the objective is **cost**, the plan may include several small top-ups
where they are cheaper than carrying expensive fuel — that is the optimum, not a
bug. The algorithm is verified against a brute-force DP oracle over 200
randomised scenarios (`tests/test_fueling.py`).

Duplicate truckstop IDs in the source file are collapsed to their **mean** price;
Canadian rows are dropped (USA-only). See [docs/01-fuel-price-data-analysis.md](docs/01-fuel-price-data-analysis.md).

## Errors

| Status | When |
|---|---|
| `400` | missing/invalid input, or a location outside the continental USA |
| `422` | route can't be fueled (a >500-mi gap with no station) |
| `502` | OSRM/geocoder upstream failure |

## Tests

```bash
python manage.py test fuel_optimizer
```

35 tests: offline geocoder, loader cleaning/dedup, geometry, spatial index,
the fueling algorithm (incl. the brute-force oracle), and the API (mocked
upstreams — no live network).

## Data & service attribution

- Fuel prices: the supplied `fuel-prices-for-be-assessment.csv`.
- City centroids: [kelvins/US-Cities-Database](https://github.com/kelvins/US-Cities-Database) (MIT), bundled at `fuel_optimizer/data/us_cities.csv`.
- Routing: [OSRM](http://project-osrm.org/) public demo server (free, key-less).
- Geocoding: [Nominatim](https://nominatim.org/) (free; usage policy applies).

## Notes / limitations

- The OSRM public demo server is rate-limited and best-effort; set `OSRM_BASE_URL`
  to a self-hosted instance for production. One call per request keeps us well
  within its limits.
- City-centroid geocoding places a station at its city center (a few miles), which
  is well inside the 25-mi route corridor — precise enough for stop selection.
- Configuration (range, mpg, corridor buffer, service URLs) lives in
  `FUEL_OPTIMIZER` in `route_optimizer/settings.py`.
