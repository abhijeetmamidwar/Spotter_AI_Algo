"""Orchestrator: turn a (start, finish) pair into a fueled route result.

Request path, end to end:
  geocode start + finish (<=2 calls) -> 1 OSRM route call -> build cumulative
  arc-length -> corridor candidates from the in-memory index (0 calls) ->
  optimal fuel plan (0 calls) -> assemble a JSON-ready result with GeoJSON.
"""
from django.conf import settings

from . import routing
from .fueling import plan_fuel
from .geometry import cumulative_miles
from .station_index import get_station_index


def optimize_route(start_query: str, finish_query: str) -> dict:
    """Compute the cost-optimal fueled route. Raises GeocodingError /
    RoutingError / InfeasibleRoute on the respective failure modes."""
    cfg = settings.FUEL_OPTIMIZER

    start = routing.geocode(start_query, cfg)            # call 1 (geocode)
    finish = routing.geocode(finish_query, cfg)          # call 2 (geocode)
    route = routing.get_route(start, finish, cfg)        # call 3 (routing) -- the one that counts

    coords = route['coords']                             # [(lat, lng), ...]
    cum = cumulative_miles(coords)
    total_miles = cum[-1]

    index = get_station_index()
    corridor = index.corridor_stations(
        coords, cum,
        buffer_miles=cfg['CORRIDOR_BUFFER_MILES'],
        spacing_miles=cfg['ROUTE_SAMPLE_SPACING_MILES'],
    )

    plan = plan_fuel(
        corridor, total_miles,
        range_miles=cfg['VEHICLE_RANGE_MILES'],
        mpg=cfg['MILES_PER_GALLON'],
        origin_buffer_miles=cfg['CORRIDOR_BUFFER_MILES'],
    )

    return _build_result(start_query, finish_query, start, finish,
                         total_miles, coords, plan, cfg)


def _build_result(start_query, finish_query, start, finish,
                  total_miles, coords, plan, cfg):
    fuel_stops = []
    for seq, p in enumerate(plan.purchases, start=1):
        s = p.station
        is_departure = seq == 1  # the origin/departure fill-up (anchored at mile 0)
        fuel_stops.append({
            'sequence': seq,
            'name': s.name,
            'address': s.address,
            'city': s.city,
            'state': s.state,
            'latitude': round(s.lat, 6),
            'longitude': round(s.lng, 6),
            'price_per_gallon': round(s.price, 4),
            'distance_from_start_miles': round(p.position_miles, 1),
            'gallons_purchased': round(p.gallons, 2),
            'segment_cost': round(p.cost, 2),
            'is_departure_fill': is_departure,
        })

    return {
        'start': {'query': start_query, 'latitude': round(start[0], 6),
                  'longitude': round(start[1], 6)},
        'finish': {'query': finish_query, 'latitude': round(finish[0], 6),
                   'longitude': round(finish[1], 6)},
        'vehicle': {'range_miles': cfg['VEHICLE_RANGE_MILES'],
                    'miles_per_gallon': cfg['MILES_PER_GALLON']},
        'total_distance_miles': round(total_miles, 1),
        'total_gallons': round(plan.total_gallons, 2),
        'total_fuel_cost': round(plan.total_cost, 2),
        'fuel_stop_count': len(fuel_stops),
        'fuel_stops': fuel_stops,
        # GeoJSON LineString uses [lng, lat] order.
        'route': {
            'type': 'LineString',
            'coordinates': [[lng, lat] for lat, lng in coords],
        },
    }
