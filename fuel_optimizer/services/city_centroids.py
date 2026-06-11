"""Offline (City, State) -> centroid geocoding.

Station rows in the supplied price file have no coordinates and only carry
highway/exit-style addresses (e.g. "I-44, EXIT 283 & US-69"), which street-level
geocoders miss. We therefore geocode by city centroid using a bundled, free,
US-cities dataset (kelvins/US-Cities-Database, MIT). This is instant, fully
offline, hits no rate limits, and makes the data build reproducible.

City centroid accuracy (a few miles) is well within the route corridor buffer
(25-50 mi), so it is more than precise enough for "is this station near the
route?" decisions.
"""
import csv

# A handful of city names are spelled differently between the price file and the
# centroid dataset. Resolve the common ones so they don't get dropped.
_ALIASES = {
    ('SAINT', 'ST.'),
    ('SAINT ', 'ST '),
    ('MOUNT ', 'MT '),
    ('FORT ', 'FT '),
}


def _normalize(city: str) -> str:
    return city.strip().upper()


def load_city_centroids(csv_path) -> dict:
    """Build a {(CITY_UPPER, STATE_CODE): (lat, lng)} lookup from the dataset.

    The dataset can list the same city more than once (e.g. spanning counties);
    the first occurrence wins, which is deterministic across runs.
    """
    lookup: dict[tuple[str, str], tuple[float, float]] = {}
    with open(csv_path, newline='', encoding='utf-8') as fh:
        for row in csv.DictReader(fh):
            key = (_normalize(row['CITY']), row['STATE_CODE'].strip())
            if key in lookup:
                continue
            try:
                lookup[key] = (float(row['LATITUDE']), float(row['LONGITUDE']))
            except (TypeError, ValueError):
                continue
    return lookup


class CityCentroidGeocoder:
    """Resolves (city, state) pairs to coordinates against the bundled dataset."""

    def __init__(self, csv_path):
        self._lookup = load_city_centroids(csv_path)

    def __len__(self) -> int:
        return len(self._lookup)

    def lookup(self, city: str, state: str):
        """Return (lat, lng) for a city/state, or None if not resolvable.

        Tries the exact normalized name first, then a few common spelling
        variants (Saint/St., Mount/Mt., Fort/Ft.).
        """
        state = state.strip()
        name = _normalize(city)
        hit = self._lookup.get((name, state))
        if hit:
            return hit
        for long_form, short_form in _ALIASES:
            for variant in (name.replace(long_form, short_form),
                            name.replace(short_form, long_form)):
                if variant != name:
                    hit = self._lookup.get((variant, state))
                    if hit:
                        return hit
        return None
