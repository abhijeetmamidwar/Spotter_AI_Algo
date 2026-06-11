"""In-memory spatial index over fuel stations.

Loaded once per process from the DB and reused across requests, so the request
path never scans the table or hits a geocoder. A simple degree-grid bucket
makes "stations within R miles of a point" effectively O(1), which is plenty for
~6.6k stations -- no PostGIS, numpy, or scipy required.
"""
import math
from collections import namedtuple

from .geometry import haversine_miles, miles_to_deg, sample_points

# Lightweight, immutable station record (avoids dragging ORM objects around).
Station = namedtuple('Station', 'id name address city state price lat lng')

# A corridor candidate: a station near the route, with where it sits along it.
CorridorStation = namedtuple('CorridorStation', 'position_miles offset_miles station')

_CELL_SIZE_DEG = 0.5  # ~35 mi cells; query span is computed from the radius.


class StationIndex:
    def __init__(self, stations, cell_size_deg: float = _CELL_SIZE_DEG):
        self._cell = cell_size_deg
        self._grid: dict[tuple[int, int], list[Station]] = {}
        self._count = 0
        for s in stations:
            self._grid.setdefault(self._key(s.lat, s.lng), []).append(s)
            self._count += 1

    def __len__(self) -> int:
        return self._count

    def _key(self, lat: float, lng: float):
        return (math.floor(lat / self._cell), math.floor(lng / self._cell))

    def near(self, lat: float, lng: float, radius_miles: float):
        """Yield (station, distance_miles) for stations within radius of a point."""
        dlat, dlng = miles_to_deg(radius_miles, lat)
        min_clat = math.floor((lat - dlat) / self._cell)
        max_clat = math.floor((lat + dlat) / self._cell)
        min_clng = math.floor((lng - dlng) / self._cell)
        max_clng = math.floor((lng + dlng) / self._cell)
        for clat in range(min_clat, max_clat + 1):
            for clng in range(min_clng, max_clng + 1):
                for s in self._grid.get((clat, clng), ()):
                    d = haversine_miles(lat, lng, s.lat, s.lng)
                    if d <= radius_miles:
                        yield s, d

    def corridor_stations(self, coords, cum, buffer_miles: float,
                          spacing_miles: float):
        """Ordered list of stations within ``buffer_miles`` of the route.

        Each station is tagged with the route mileage of the nearest sample point
        it was found by, and the perpendicular-ish offset to that point. Stations
        matched by several samples are de-duplicated, keeping the closest match.
        Returns CorridorStation tuples sorted by position along the route.
        """
        best: dict[int, CorridorStation] = {}
        for plat, plng, position in sample_points(coords, cum, spacing_miles):
            for s, offset in self.near(plat, plng, buffer_miles):
                prior = best.get(s.id)
                if prior is None or offset < prior.offset_miles:
                    best[s.id] = CorridorStation(position, offset, s)
        return sorted(best.values(), key=lambda c: c.position_miles)


def stations_from_db():
    """Read all geocoded stations from the DB as lightweight Station records."""
    from fuel_optimizer.models import FuelStation
    qs = (FuelStation.objects
          .exclude(latitude=None).exclude(longitude=None)
          .values_list('truckstop_id', 'name', 'address', 'city', 'state',
                       'retail_price', 'latitude', 'longitude'))
    return [
        Station(id=tsid, name=name, address=addr, city=city, state=state,
                price=float(price), lat=float(lat), lng=float(lng))
        for (tsid, name, addr, city, state, price, lat, lng) in qs.iterator()
    ]


_INDEX: StationIndex | None = None


def get_station_index() -> StationIndex:
    """Process-wide singleton, built lazily on first use."""
    global _INDEX
    if _INDEX is None:
        _INDEX = StationIndex(stations_from_db())
    return _INDEX


def reset_station_index():
    """Drop the cached index (used by tests / after a data reload)."""
    global _INDEX
    _INDEX = None
