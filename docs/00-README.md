# Fuel-Optimal Route API — Planning Docs

This folder is the **planning package** for the Spotter back-end assignment:
an API that, given a US start and finish, returns the driving route, the
cost-optimal fuel stops along it (vehicle range 500 mi, 10 mpg), and the total
fuel spend — using free map/routing services and the supplied fuel-price file.

Read the docs in order:

| # | Doc | What it answers |
|---|-----|-----------------|
| 1 | [01-fuel-price-data-analysis.md](01-fuel-price-data-analysis.md) | What is actually in the price CSV, every data-quality trap, and how each one is handled. |
| 2 | [02-current-implementation-assessment.md](02-current-implementation-assessment.md) | What already exists in the repo, what works, and the concrete defects that block the requirements. |
| 3 | [03-execution-plan.md](03-execution-plan.md) | The target architecture, the fueling algorithm, the API contract, and a phased build plan with acceptance criteria. |

## Assignment requirements (verbatim, distilled)

- Inputs: **start** and **finish** location, both inside the USA.
- Output: a **map of the route** + the **cost-optimal fuel-up stops** along it.
- Vehicle **max range = 500 miles** → multiple fuel-ups may be required.
- Output the **total fuel cost**, assuming **10 miles per gallon**.
- Use the **supplied fuel-price CSV** for prices.
- Find a **free** map/routing API.
- **Latest stable Django** (repo is on Django 6.0.6 ✓).
- **Fast** responses — the quicker the better.
- **≤ 1–3 calls** to the external map/routing API per request (1 is ideal).
- Deliver in **3 days**; record a **≤ 5 min Loom** demoing via Postman + code tour.

## One-line verdict

The skeleton is sound (Django 6 + DRF + OSRM + a `FuelStation` model), but the
**current approach geocodes stations on-demand inside the request** — with 6,734
un-geocoded stations behind a 1-request/second geocoder, a single API call can
take **minutes**, directly violating the "fast" and "few external calls"
requirements. The fix is to move **all geocoding offline (one-time)** and replace
the naive stop-picker with a **provably cost-optimal fueling algorithm** over an
**in-memory spatial index**. Details in doc 3.
