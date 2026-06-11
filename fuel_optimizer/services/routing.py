"""External service clients: start/finish geocoding + OSRM routing.

These are the only network calls in the request path:
  * up to 2 geocoding calls (start, finish) -- Nominatim, a distinct call-class
    from routing;
  * exactly 1 routing call -- OSRM -- which satisfies the "1 call ideal" rule.
Both are free and key-less.
"""
import requests
from geopy.geocoders import Nominatim
from geopy.exc import GeocoderServiceError, GeocoderTimedOut

_METERS_PER_MILE = 1609.344


class GeocodingError(Exception):
    """Start/finish could not be resolved, or falls outside the USA."""


class RoutingError(Exception):
    """OSRM could not return a usable route."""


# Process-wide cache of successful, in-US geocodes so repeated queries (very
# common during a demo) skip the network entirely.
_GEOCODE_CACHE: dict[str, tuple[float, float]] = {}


def geocode(query: str, cfg: dict):
    """Resolve a free-text US location to (lat, lng).

    Appends ", USA" to bias results, then enforces the continental-US bounding
    box so the API stays USA-only per the assignment. Successful lookups are
    cached in-process.
    """
    key = query.strip().lower()
    cached = _GEOCODE_CACHE.get(key)
    if cached is not None:
        return cached

    geolocator = Nominatim(
        user_agent=cfg['NOMINATIM_USER_AGENT'],
        timeout=cfg['GEOCODER_TIMEOUT_SECONDS'],
    )
    try:
        loc = geolocator.geocode(f'{query}, USA')
    except (GeocoderServiceError, GeocoderTimedOut) as exc:
        raise GeocodingError(f'Geocoding service error for "{query}".') from exc
    if loc is None:
        raise GeocodingError(f'Could not find location "{query}".')

    lat, lng = loc.latitude, loc.longitude
    bbox = cfg['US_BBOX']
    if not (bbox['min_lat'] <= lat <= bbox['max_lat']
            and bbox['min_lng'] <= lng <= bbox['max_lng']):
        raise GeocodingError(f'"{query}" is outside the continental USA.')

    _GEOCODE_CACHE[key] = (lat, lng)
    return lat, lng


def get_route(start, finish, cfg: dict):
    """Fetch the driving route from OSRM (one call).

    ``start``/``finish`` are (lat, lng). Returns a dict:
      {"coords": [(lat, lng), ...], "osrm_distance_miles": float}
    where ``coords`` is the full-resolution polyline in (lat, lng) order.
    """
    base = cfg['OSRM_BASE_URL'].rstrip('/')
    url = (f'{base}/route/v1/driving/'
           f'{start[1]},{start[0]};{finish[1]},{finish[0]}')
    try:
        resp = requests.get(
            url,
            params={'overview': 'full', 'geometries': 'geojson'},
            timeout=cfg['OSRM_TIMEOUT_SECONDS'],
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        raise RoutingError('Routing service is unavailable.') from exc
    except ValueError as exc:
        raise RoutingError('Routing service returned an invalid response.') from exc

    if data.get('code') != 'Ok' or not data.get('routes'):
        raise RoutingError('No drivable route found between the locations.')

    route = data['routes'][0]
    # GeoJSON coordinates are [lng, lat]; convert to (lat, lng).
    coords = [(lat, lng) for lng, lat in route['geometry']['coordinates']]
    if len(coords) < 2:
        raise RoutingError('Route geometry was too short to use.')
    return {
        'coords': coords,
        'osrm_distance_miles': route['distance'] / _METERS_PER_MILE,
    }
