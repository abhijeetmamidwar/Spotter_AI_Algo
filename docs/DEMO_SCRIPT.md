# Loom Demo Script (≤ 5 minutes)

Word-for-word narration with **[stage directions]** in bold. Spoken lines are in
quotes. Target ~5 minutes: ~2 min Postman, ~2.5 min code, 30 s wrap.

---

## Before you hit record (1-minute checklist)

- [ ] Server running: `python manage.py runserver`
- [ ] **Warm the geocoder cache** so it's fast on camera — fire the Dallas→Chicago
      call once before recording (first call hits Nominatim live; after that it's
      cached and responses are ~1 s).
- [ ] Postman collection imported (`postman_collection.json`).
- [ ] Two browser tabs ready: the **map URL** and **geojson.io** (optional).
- [ ] Editor open with these files in tabs: `services/fueling.py`,
      `services/optimizer.py`, `management/commands/load_fuel_stations.py`,
      `services/station_index.py`.

---

## 0:00 – 0:30 — Intro

**[Talking head or screen with the README title visible.]**

> "Hi — this is my fuel-optimal route API, built in Django 6 with DRF. You give
> it a start and finish in the US, and it returns the driving route, the
> cost-optimal places to fuel up along the way — assuming a 500-mile range and
> 10 miles per gallon — and the total fuel cost. It uses free, key-less map
> services, and it's built around one hard rule from the brief: make at most one
> routing call per request. Let me show it working, then walk the code."

---

## 0:30 – 2:30 — Postman demo (the API working)

**[Switch to Postman. Open the "Dallas → Chicago" POST request.]**

> "First, the main endpoint — a POST with just a start and finish location."

**[Click Send. Response comes back in about a second.]**

> "Came back in about a second. At the top: total distance 966 miles, total fuel
> 96.65 gallons, and a total cost of 273 dollars. Notice the gallons equal the
> distance divided by 10 exactly — we account for the full trip's fuel."

**[Scroll to `fuel_stops`.]**

> "Here are the fuel stops. Stop one is the departure fill — flagged
> `is_departure_fill` — and the optimizer fills the whole 50-gallon tank here
> because this Texas station is the cheapest around at $2.75. Then it makes small
> top-ups at the next cheapest stations it can reach — that's the cost-optimal
> behaviour: buy as much as possible where it's cheap, defer buying where it's
> expensive."

**[Scroll to `route`.]**

> "And the full route geometry is returned as GeoJSON — which means we can draw
> it on a map."

**[Switch to the browser tab with the map URL. Refresh.]**

> "Same request, hitting the `/map/` endpoint — here's the route drawn on
> Leaflet, with a marker at every fuel stop. Clicking one shows the price,
> gallons, and cost at that stop."

**[Click one fuel-stop marker to show the popup. Back to Postman.]**

> "Let me show two quick edge cases."

**[Run the "Short trip (Dallas → Houston)" request.]**

> "A trip under 500 miles — one fill-up, no en-route stops needed."

**[Run the "outside USA (Paris)" request.]**

> "And a location outside the US is rejected with a clean 400 — the API is
> US-only by design."

---

## 2:30 – 4:30 — Code overview

**[Switch to the editor. Show the project tree briefly, then `optimizer.py`.]**

> "Now the code. The whole design principle is: do the expensive work once,
> offline, and keep the request path fast and in-memory."

**[Open `services/optimizer.py` — the `optimize_route` function.]**

> "This is the request path, top to bottom. We geocode the start and finish —
> those are cached, so repeats are free. Then exactly one OSRM call for the
> route. Everything after that is pure computation, no network: we build
> cumulative distance along the route, find candidate stations near the
> corridor, and run the fuel planner."

**[Open `management/commands/load_fuel_stations.py`.]**

> "The reason the request is fast is this loader, which runs once. The price file
> has 8,000 rows with no coordinates, duplicate station IDs, and even Canadian
> stations. So offline we drop the Canadian rows, collapse duplicate IDs to their
> mean price, and geocode every station against a bundled offline US-cities
> dataset — no API calls, 99.8% matched. That's about 6,600 stations with
> coordinates, in the database."

**[Open `services/station_index.py`.]**

> "At runtime those stations load once into an in-memory grid index, so 'which
> stations are near this route' is basically instant — no PostGIS, no per-request
> database scan."

**[Open `services/fueling.py` — scroll to `optimal_refuel`.]**

> "And this is the heart of it — the cost-optimal fuel planner. It's the classic
> 'gas station problem': from each station, if there's a cheaper one within range,
> drive to the nearest cheaper one and buy just enough to reach it; otherwise fill
> up and head to the cheapest station in range. That's provably optimal — and I
> verify it in the tests against a brute-force solver over 200 random scenarios."

**[Open the tests folder / run the test command in a terminal pane if you like.]**

> "There are 35 tests covering the loader, the geometry, the index, the fueling
> math, and the API with mocked services — so the test suite runs with no live
> network."

---

## 4:30 – 5:00 — Wrap

**[Back to the README requirements table, or talking head.]**

> "So to recap against the brief: latest Django, US start and finish, route plus
> a map, 500-mile range with multiple cost-optimal stops, exact total cost at 10
> miles per gallon, free routing — and the key constraint, exactly one routing
> call per request, with internal compute around 35 milliseconds. Thanks for
> watching — the code and a Postman collection are in the repo."

---

## Backup one-liners (if asked / if you have time)

- **Why mean price for duplicates?** "Same station appears multiple times with
  slightly different price snapshots; the mean is a stable, defensible estimate."
- **Why city-centroid geocoding?** "The addresses are highway-exit descriptions,
  which street geocoders miss. City centroid is within a few miles — well inside
  the 25-mile route corridor, so it's precise enough for picking stops."
- **Why is stop 1 at mile 0?** "That's the departure fill-up. We charge for the
  whole trip's fuel, so the trip starts by filling at the cheapest station near
  the origin."
- **What if a route can't be fueled?** "If there's a gap longer than 500 miles
  with no station, it returns a 422 with a clear reason."
