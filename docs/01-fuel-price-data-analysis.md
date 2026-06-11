# 01 — Fuel-Price Data Analysis

Source: `fuel-prices-for-be-assessment.csv` (in repo root).
All numbers below are measured directly from the file, not estimated.

## 1. Shape & schema

- **8,151 data rows** (excluding header).
- **7 columns**, exactly: `OPIS Truckstop ID`, `Truckstop Name`, `Address`,
  `City`, `State`, `Rack ID`, `Retail Price`.
- **No latitude/longitude columns.** This is the single most important fact:
  every station must be geocoded before any "is this station near the route?"
  question can be answered. (See §6 and doc 3 for the strategy.)

## 2. Price column

| Metric | Value |
|--------|-------|
| Parseable as float | 8,151 / 8,151 (100%) |
| Min | $2.6873 |
| Max | $6.3990 |
| Mean | $3.4990 |
| Median | $3.4323 |
| Values ≤ 0 | 0 |
| Values > $10 (implausible) | 0 |

The price is given to **8 decimal places** (e.g. `3.00733333`). We only need
~4 dp; the model already uses `DecimalField(max_digits=6, decimal_places=4)`,
which truncates cleanly. No negative, zero, or absurd outliers — **no price
sanitisation needed** beyond rounding.

Distribution ($0.50 buckets, US rows only):

```
2.50–3.00 :  682
3.00–3.50 : 4120   ← bulk of stations
3.50–4.00 : 2461
4.00–4.50 :  218
4.50–5.00 :   42
5.00–5.50 :    5
6.00–6.50 :    3
```

The long thin tail above $4.50 (≈50 rows) is real, not corrupt — mostly CA/WA.

## 3. Duplicate Truckstop IDs ⚠️ (the headline data issue)

- **8,151 rows but only 6,738 unique `OPIS Truckstop ID`s.**
- **678 IDs appear more than once** (one ID appears 6×).
- Of those duplicates: **597 have differing prices** and **227 have differing
  names** for the *same* ID.
- Duplicate-ID **price spread**: mean **$0.11**, max **$0.90**.

These are repeated price snapshots / aliases for the same physical truckstop
(e.g. `PILOT TRAVEL CENTER #1243` and `PILOT #1243` share ID 20). Loading them
naively would (a) double-count the same site and (b) make "cheapest near point"
non-deterministic depending on row order.

**Required handling:** collapse to one row per `truckstop_id`. **Decided rule:
keep the mean price** across that ID's repeated rows (averages the repeated
snapshots; documented and stable — see doc 3, §9). The `truckstop_id UNIQUE`
constraint already in the model enforces one row per ID, but the current loader
silently `continue`s on the first-seen row (see doc 2), which keeps an
*arbitrary* price rather than the agreed mean.

## 4. Geographic coverage

- **57 distinct state/province codes.**
- **All 48 contiguous US states are represented** — no gaps in the lower 48.
- Top 5 by station count: **TX (790), IL (774), MI (327), GA (311), WI (297)**.
- **9 codes are Canadian provinces** — `AB, BC, MB, NB, NS, ON, QC, SK, YT` —
  totalling **620 rows**. The assignment is **USA-only**, so these must be
  **filtered out** at load time. This leaves **7,531 US rows**.

State-level average price (US only):

```
Cheapest:  TX 3.13 · OK 3.17 · MS 3.21 · MO 3.21 · SC 3.24
Priciest:  CA 4.73 · WA 4.09 · CT 4.02 · PA 3.89 · ME 3.87
```

Implication for the optimiser: the cost-optimal strategy will strongly prefer
fuelling in TX/OK/MS-corridor states and avoid topping up in CA/WA/Northeast —
the algorithm must look *ahead* for cheaper stations, not just fill at fixed
intervals (doc 3, §4).

## 5. Address quality

- **0 empty `Address`** and **0 empty `City`** fields — clean.
- Addresses are **highway/exit descriptors**, not mailable street addresses:
  - 4,585 rows contain an `EXIT n` token.
  - 4,490 rows reference an Interstate (`I-44`, `I-94`, …).
  - Example: `"I-44, EXIT 283 & US-69"`, city `Big Cabin`, `OK`.
- This means **street-address geocoders (e.g. Census line geocoder) will miss
  many rows.** Geocoding by **(City, State)** is far more robust, and the
  resulting city-centroid accuracy (a few miles) is **more than good enough**
  for a 500-mile route with a 25–50 mile corridor buffer.

## 6. Geocoding scope & cost

- **3,893 distinct (City, State) pairs** → this is the real geocoding workload
  if we geocode by city (recommended), **not** 6,738.
- 6,370 distinct (Address, City, State) triples if geocoding by full address.
- **435 city names occur in more than one state** (e.g. `COLUMBIA` → 7 states;
  `BRIDGEPORT` → CT/MI/TX). Geocoding queries **must always include the state**
  to disambiguate, or stops will land in the wrong place.

Cost framing: at a 1 req/sec public geocoder, 3,893 lookups ≈ **65 minutes** —
unacceptable per-request but trivial as a **one-time offline preprocessing
step**. This is the crux of the redesign (doc 3, §3).

## 7. Data-handling checklist (feeds the loader spec in doc 3)

- [ ] Drop the **620 Canadian rows** (`State` ∈ Canadian provinces).
- [ ] **De-duplicate by `truckstop_id`**, keeping **mean** price (decided — doc 3, §9).
- [ ] Round price to 4 dp (model already does).
- [ ] Geocode by **(City, State)** with state always included; cache lat/long in DB (one-time, offline).
- [ ] Flag/skip any (City, State) the geocoder cannot resolve; log the count.
- [ ] Result: **~6,118 unique US stations** (6,738 unique IDs − 620 Canadian, minus a small number of duplicate-ID Canadian rows; exact count produced by the loader) each with coordinates.
