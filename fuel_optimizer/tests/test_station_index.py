from django.test import SimpleTestCase

from fuel_optimizer.services import geometry as g
from fuel_optimizer.services.station_index import Station, StationIndex


def _st(id, lat, lng, price=3.0):
    return Station(id=id, name=f'S{id}', address='', city='', state='',
                   price=price, lat=lat, lng=lng)


class StationIndexTests(SimpleTestCase):
    def test_near_respects_radius(self):
        idx = StationIndex([
            _st(1, 32.7767, -96.7970),        # at the query point
            _st(2, 32.90, -96.80),            # ~9 mi north
            _st(3, 40.0, -90.0),              # far away
        ])
        found = {s.id for s, _ in idx.near(32.7767, -96.7970, radius_miles=25)}
        self.assertEqual(found, {1, 2})

    def test_near_returns_distance(self):
        idx = StationIndex([_st(1, 32.7767, -96.7970)])
        results = list(idx.near(32.7767, -96.7970, 10))
        self.assertEqual(len(results), 1)
        self.assertAlmostEqual(results[0][1], 0.0, places=4)

    def test_corridor_orders_by_position_and_dedupes(self):
        # A straight west->east route along the equator-ish; stations dropped
        # near the start and the end, plus one far off-route.
        coords = [(0.0, x / 10.0) for x in range(0, 101)]  # lng 0.0 .. 10.0
        cum = g.cumulative_miles(coords)
        idx = StationIndex([
            _st(10, 0.0, 9.0),    # near the far end
            _st(11, 0.0, 1.0),    # near the start
            _st(12, 5.0, 5.0),    # ~345 mi off route -> excluded
        ])
        corridor = idx.corridor_stations(coords, cum, buffer_miles=25,
                                         spacing_miles=20)
        ids = [c.station.id for c in corridor]
        self.assertEqual(ids, [11, 10])  # ordered by position along route
        self.assertTrue(corridor[0].position_miles < corridor[1].position_miles)
