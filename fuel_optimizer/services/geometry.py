"""Pure-geometry helpers for working with a route polyline.

No I/O, no Django -- just math over (lat, lng) coordinate lists. Distances are
in statute miles via the haversine great-circle formula, which is accurate
enough (<0.5%) for corridor and fueling decisions over US-scale routes.
"""
import math

EARTH_RADIUS_MILES = 3958.7613
_MILES_PER_DEG_LAT = 69.0  # ~constant; longitude scales by cos(lat)


def haversine_miles(lat1, lng1, lat2, lng2) -> float:
    """Great-circle distance between two points in miles."""
    rlat1, rlat2 = math.radians(lat1), math.radians(lat2)
    dlat = rlat2 - rlat1
    dlng = math.radians(lng2 - lng1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlng / 2) ** 2)
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def cumulative_miles(coords) -> list:
    """Cumulative distance along a polyline of (lat, lng) points.

    Returns a list the same length as ``coords`` where element i is the distance
    from the start to vertex i (element 0 is always 0.0).
    """
    cum = [0.0]
    for (lat1, lng1), (lat2, lng2) in zip(coords, coords[1:]):
        cum.append(cum[-1] + haversine_miles(lat1, lng1, lat2, lng2))
    return cum


def sample_points(coords, cum, spacing_miles: float):
    """Yield (lat, lng, position_miles) sampled roughly every ``spacing_miles``.

    The first and last vertices are always included so the whole route is
    covered. Sampling on existing vertices is sufficient because OSRM full
    geometry is densely vertexed.
    """
    if not coords:
        return
    yield (coords[0][0], coords[0][1], cum[0])
    last_emitted = cum[0]
    for i in range(1, len(coords) - 1):
        if cum[i] - last_emitted >= spacing_miles:
            yield (coords[i][0], coords[i][1], cum[i])
            last_emitted = cum[i]
    if len(coords) > 1:
        yield (coords[-1][0], coords[-1][1], cum[-1])


def point_at_distance(coords, cum, target_miles: float):
    """Interpolate the (lat, lng) on the polyline at ``target_miles`` from start.

    Uses cumulative arc-length (not vertex index), so the point lands at the
    true mileage even when vertices are unevenly spaced.
    """
    if not coords:
        return None
    if target_miles <= 0:
        return coords[0]
    if target_miles >= cum[-1]:
        return coords[-1]
    # Binary search for the segment containing target_miles.
    lo, hi = 0, len(cum) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if cum[mid] < target_miles:
            lo = mid + 1
        else:
            hi = mid
    i = max(1, lo)
    seg = cum[i] - cum[i - 1]
    frac = 0.0 if seg == 0 else (target_miles - cum[i - 1]) / seg
    (lat1, lng1), (lat2, lng2) = coords[i - 1], coords[i]
    return (lat1 + (lat2 - lat1) * frac, lng1 + (lng2 - lng1) * frac)


def miles_to_deg(radius_miles: float, lat: float):
    """Convert a radius in miles to (dlat, dlng) degree deltas at a latitude."""
    dlat = radius_miles / _MILES_PER_DEG_LAT
    dlng = radius_miles / (_MILES_PER_DEG_LAT * max(math.cos(math.radians(lat)), 1e-6))
    return dlat, dlng
