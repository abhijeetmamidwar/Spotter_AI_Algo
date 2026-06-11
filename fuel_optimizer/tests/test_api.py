from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from fuel_optimizer.models import FuelStation
from fuel_optimizer.services import station_index
from fuel_optimizer.services.routing import GeocodingError, RoutingError

START = (39.0, -95.0)
FINISH = (39.0, -85.0)


def _interpolate(a, b, n=200):
    """A dense (lat, lng) polyline from a to b, so corridor sampling is fine."""
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
            for i in range(n + 1)]


CANNED_ROUTE = {'coords': _interpolate(START, FINISH), 'osrm_distance_miles': 536.0}


class OptimizeApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Three stations sitting on the route line.
        for tsid, lng, price in [(1, -94.8, '3.0000'),
                                  (2, -90.0, '2.5000'),
                                  (3, -85.5, '3.5000')]:
            FuelStation.objects.create(
                truckstop_id=tsid, name=f'Station {tsid}', address='Hwy',
                city=f'City{tsid}', state='KS', rack_id=1,
                retail_price=Decimal(price), latitude=Decimal('39.0'),
                longitude=Decimal(str(lng)))

    def setUp(self):
        station_index.reset_station_index()   # rebuild from the test DB

    def tearDown(self):
        station_index.reset_station_index()

    @mock.patch('fuel_optimizer.services.routing.get_route', return_value=CANNED_ROUTE)
    @mock.patch('fuel_optimizer.services.routing.geocode',
                side_effect=[START, FINISH])
    def test_happy_path(self, mock_geo, mock_route):
        resp = self.client.post(reverse('route-optimize'),
                                {'start_location': 'A, KS',
                                 'finish_location': 'B, MO'},
                                content_type='application/json')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()

        # Exactly one routing call (the requirement); two geocodes.
        self.assertEqual(mock_route.call_count, 1)
        self.assertEqual(mock_geo.call_count, 2)

        # Full-trip fuel accounted: gallons == distance / mpg.
        self.assertAlmostEqual(body['total_gallons'],
                               body['total_distance_miles'] / 10.0, places=1)
        self.assertGreater(body['total_fuel_cost'], 0)
        self.assertGreaterEqual(body['fuel_stop_count'], 1)

        # Departure fill is the cheapest station near the start ($3.00 here).
        self.assertAlmostEqual(body['fuel_stops'][0]['price_per_gallon'], 3.0)
        self.assertEqual(body['fuel_stops'][0]['distance_from_start_miles'], 0.0)

        # GeoJSON route present and in [lng, lat] order.
        self.assertEqual(body['route']['type'], 'LineString')
        self.assertEqual(body['route']['coordinates'][0], [-95.0, 39.0])

    @mock.patch('fuel_optimizer.services.routing.get_route', return_value=CANNED_ROUTE)
    @mock.patch('fuel_optimizer.services.routing.geocode', side_effect=[START, FINISH])
    def test_get_with_query_params(self, mock_geo, mock_route):
        resp = self.client.get(reverse('route-optimize'),
                               {'start_location': 'A', 'finish_location': 'B'})
        self.assertEqual(resp.status_code, 200)

    def test_missing_input_is_400(self):
        resp = self.client.post(reverse('route-optimize'),
                                {'start_location': 'A'},
                                content_type='application/json')
        self.assertEqual(resp.status_code, 400)

    @mock.patch('fuel_optimizer.services.routing.geocode',
                side_effect=GeocodingError('outside USA'))
    def test_geocoding_error_is_400(self, _):
        resp = self.client.post(reverse('route-optimize'),
                                {'start_location': 'Paris',
                                 'finish_location': 'B'},
                                content_type='application/json')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('error', resp.json())

    @mock.patch('fuel_optimizer.services.routing.get_route',
                side_effect=RoutingError('OSRM down'))
    @mock.patch('fuel_optimizer.services.routing.geocode', side_effect=[START, FINISH])
    def test_routing_error_is_502(self, *_):
        resp = self.client.post(reverse('route-optimize'),
                                {'start_location': 'A', 'finish_location': 'B'},
                                content_type='application/json')
        self.assertEqual(resp.status_code, 502)

    @mock.patch('fuel_optimizer.services.routing.get_route', return_value=CANNED_ROUTE)
    @mock.patch('fuel_optimizer.services.routing.geocode', side_effect=[START, FINISH])
    def test_infeasible_route_is_422(self, *_):
        # No stations within a tank of the start -> infeasible.
        FuelStation.objects.all().delete()
        station_index.reset_station_index()
        resp = self.client.post(reverse('route-optimize'),
                                {'start_location': 'A', 'finish_location': 'B'},
                                content_type='application/json')
        self.assertEqual(resp.status_code, 422)

    @mock.patch('fuel_optimizer.services.routing.get_route', return_value=CANNED_ROUTE)
    @mock.patch('fuel_optimizer.services.routing.geocode', side_effect=[START, FINISH])
    def test_map_endpoint_returns_html(self, *_):
        resp = self.client.get(reverse('route-optimize-map'),
                               {'start_location': 'A', 'finish_location': 'B'})
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/html', resp['Content-Type'])
        self.assertIn(b'leaflet', resp.content.lower())
