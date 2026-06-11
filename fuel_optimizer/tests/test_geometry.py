from django.test import SimpleTestCase

from fuel_optimizer.services import geometry as g

DALLAS = (32.7767, -96.7970)
CHICAGO = (41.8781, -87.6298)


class GeometryTests(SimpleTestCase):
    def test_haversine_known_distance(self):
        # Dallas -> Chicago great-circle is ~800 mi.
        d = g.haversine_miles(*DALLAS, *CHICAGO)
        self.assertAlmostEqual(d, 800, delta=30)

    def test_haversine_zero(self):
        self.assertEqual(g.haversine_miles(*DALLAS, *DALLAS), 0.0)

    def test_cumulative_monotonic_and_zero_start(self):
        coords = [(0, 0), (0, 1), (0, 2), (0, 3)]
        cum = g.cumulative_miles(coords)
        self.assertEqual(cum[0], 0.0)
        self.assertEqual(len(cum), len(coords))
        self.assertTrue(all(b >= a for a, b in zip(cum, cum[1:])))

    def test_sample_points_includes_endpoints(self):
        coords = [(0, 0), (0, 1), (0, 2), (0, 3), (0, 4)]
        cum = g.cumulative_miles(coords)
        pts = list(g.sample_points(coords, cum, spacing_miles=1e9))
        self.assertEqual((pts[0][0], pts[0][1]), coords[0])
        self.assertEqual((pts[-1][0], pts[-1][1]), coords[-1])

    def test_point_at_distance_midpoint(self):
        coords = [(0.0, 0.0), (0.0, 1.0)]
        cum = g.cumulative_miles(coords)
        mid = g.point_at_distance(coords, cum, cum[-1] / 2)
        self.assertAlmostEqual(mid[0], 0.0, places=6)
        self.assertAlmostEqual(mid[1], 0.5, places=3)

    def test_point_at_distance_clamps(self):
        coords = [(0.0, 0.0), (0.0, 1.0)]
        cum = g.cumulative_miles(coords)
        self.assertEqual(g.point_at_distance(coords, cum, -5), coords[0])
        self.assertEqual(g.point_at_distance(coords, cum, 1e9), coords[-1])
