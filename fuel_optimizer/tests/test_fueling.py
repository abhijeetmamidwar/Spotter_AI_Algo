import random
from functools import lru_cache

from django.test import SimpleTestCase

from fuel_optimizer.services.fueling import (
    Node, InfeasibleRoute, optimal_refuel, plan_fuel)
from fuel_optimizer.services.station_index import Station, CorridorStation


def _station(sid, price):
    return Station(id=sid, name=f'S{sid}', address='', city=f'City{sid}',
                   state='ST', price=price, lat=0.0, lng=0.0)


def _nodes(positions, prices, total):
    """Build origin..finish nodes from parallel position/price lists."""
    nodes = [Node(position=float(p), price=float(c), station=_station(i, c))
             for i, (p, c) in enumerate(zip(positions, prices))]
    nodes.append(Node(position=float(total), price=0.0, station=None))
    return nodes


def _brute_force_min_cost(positions, prices, total, capacity, mpg):
    """Exact DP oracle (integer miles): min fuel cost from origin to finish."""
    pos = list(positions) + [total]
    price = list(prices) + [0.0]
    n = len(pos)
    finish = n - 1

    @lru_cache(maxsize=None)
    def dp(idx, tank):
        if idx == finish:
            return 0.0
        best = float('inf')
        for level in range(tank, capacity + 1):           # post-buy fuel level
            cost_here = (level - tank) / mpg * price[idx]
            for j in range(idx + 1, n):
                dist = pos[j] - pos[idx]
                if dist > level:                          # sorted -> rest unreachable
                    break
                best = min(best, cost_here + dp(j, level - dist))
        return best

    return dp(0, 0)


class OptimalRefuelTests(SimpleTestCase):
    def test_single_fill_within_range(self):
        plan = optimal_refuel(_nodes([0], [3.0], total=40), range_miles=50, mpg=10)
        self.assertEqual(len(plan.purchases), 1)
        self.assertAlmostEqual(plan.total_gallons, 4.0)
        self.assertAlmostEqual(plan.total_cost, 12.0)

    def test_defers_to_cheaper_station_ahead(self):
        # origin $3.00 @0, cheaper $2.00 @30, finish @80, tank 50.
        plan = optimal_refuel(_nodes([0, 30], [3.0, 2.0], total=80),
                              range_miles=50, mpg=10)
        # Buys just enough ($3) to reach mile 30, then $2 fuel to coast in.
        self.assertAlmostEqual(plan.total_gallons, 8.0)        # 80 mi / 10 mpg
        self.assertAlmostEqual(plan.total_cost, 3 * 3.0 + 5 * 2.0)  # 9 + 10 = 19

    def test_fills_up_when_nothing_cheaper_ahead(self):
        # origin cheapest ($2), pricier ($4) @40, finish @80, tank 50.
        plan = optimal_refuel(_nodes([0, 40], [2.0, 4.0], total=80),
                              range_miles=50, mpg=10)
        # Fill at origin (50 mi worth) then top up the last 30 mi at $4.
        self.assertAlmostEqual(plan.total_gallons, 8.0)
        self.assertAlmostEqual(plan.total_cost, 5 * 2.0 + 3 * 4.0)  # 10 + 12 = 22

    def test_total_gallons_always_equal_distance_over_mpg(self):
        plan = optimal_refuel(_nodes([0, 100, 220], [3.5, 3.0, 3.9], total=300),
                              range_miles=150, mpg=10)
        self.assertAlmostEqual(plan.total_gallons, 30.0)

    def test_infeasible_gap_raises(self):
        with self.assertRaises(InfeasibleRoute):
            optimal_refuel(_nodes([0], [3.0], total=600), range_miles=500, mpg=10)

    def test_matches_brute_force_oracle_randomized(self):
        rng = random.Random(1234)
        capacity, mpg = 60, 10
        for _ in range(200):
            k = rng.randint(1, 5)
            # Strictly increasing integer positions starting at origin (0).
            positions = [0]
            while len(positions) < k:
                positions.append(positions[-1] + rng.randint(1, capacity))
            total = positions[-1] + rng.randint(1, capacity)
            prices = [rng.randint(20, 50) / 10 for _ in positions]
            # Feasible by construction (every gap <= capacity).
            greedy = optimal_refuel(_nodes(positions, prices, total),
                                    range_miles=capacity, mpg=mpg).total_cost
            oracle = _brute_force_min_cost(positions, prices, total, capacity, mpg)
            self.assertAlmostEqual(greedy, oracle, places=6,
                                   msg=f'pos={positions} prices={prices} total={total}')


class PlanFuelTests(SimpleTestCase):
    def _corridor(self, items):
        # items: list of (position, price, id)
        return [CorridorStation(position_miles=p, offset_miles=1.0,
                                station=_station(i, c)) for (p, c, i) in items]

    def test_picks_cheapest_near_start_as_origin(self):
        corridor = self._corridor([(5, 3.5, 1), (10, 2.9, 2), (300, 3.2, 3)])
        plan = plan_fuel(corridor, total_miles=600, range_miles=500, mpg=10,
                         origin_buffer_miles=25)
        # Origin fill must be the cheaper of the two near-start stations ($2.9).
        self.assertEqual(plan.purchases[0].station.id, 2)
        self.assertAlmostEqual(plan.purchases[0].price, 2.9)
        self.assertAlmostEqual(plan.total_gallons, 60.0)  # 600 / 10

    def test_no_station_near_start_is_infeasible(self):
        corridor = self._corridor([(700, 3.0, 1)])  # beyond one tank
        with self.assertRaises(InfeasibleRoute):
            plan_fuel(corridor, total_miles=900, range_miles=500, mpg=10,
                      origin_buffer_miles=25)

    def test_empty_corridor_is_infeasible(self):
        with self.assertRaises(InfeasibleRoute):
            plan_fuel([], total_miles=300, range_miles=500, mpg=10,
                      origin_buffer_miles=25)
