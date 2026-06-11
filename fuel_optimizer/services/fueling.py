"""Cost-optimal fuel planning along a route (the "gas station problem").

Costing model (signed off in docs/03-execution-plan.md, §9):
  * The vehicle is charged for the WHOLE trip's fuel: total_gallons =
    total_miles / mpg. There is no "free" starting tank.
  * It departs from the origin with an empty tank, fills up at the cheapest
    station near the start, refuels optimally en route, and arrives empty.

Optimality:
  We use the classic greedy that is provably optimal for a uniform tank:
    - From the current station, if a *cheaper* station is reachable within tank
      range, drive to the NEAREST such station, buying only enough to get there
      (defer buying expensive fuel).
    - Otherwise, FILL the tank and drive to the CHEAPEST station within range.
  The finish is modelled as a price-0 node, so the policy naturally buys just
  enough to coast in empty. Validated against a brute-force DP oracle in tests.
"""
from collections import namedtuple

# A node on the fuel timeline. ``station`` is None only for the finish sentinel.
Node = namedtuple('Node', 'position price station')

# A realised purchase we report to the caller.
Purchase = namedtuple('Purchase', 'station position_miles gallons price cost')

# The full plan returned to the orchestrator.
FuelPlan = namedtuple('FuelPlan', 'purchases total_gallons total_cost')


class InfeasibleRoute(Exception):
    """Raised when the route cannot be fueled (a >range gap with no station)."""


def _check_reachable(nodes, range_miles):
    """Ensure no consecutive pair of nodes is farther apart than the tank range."""
    for a, b in zip(nodes, nodes[1:]):
        gap = b.position - a.position
        if gap > range_miles + 1e-6:
            where = b.station.city if b.station else 'destination'
            raise InfeasibleRoute(
                f'No fuel station within {range_miles:.0f} mi before mile '
                f'{b.position:.0f} (gap of {gap:.0f} mi toward {where}).')


def optimal_refuel(nodes, range_miles, mpg):
    """Run the optimal greedy over ordered ``nodes`` (origin first, finish last).

    ``nodes`` must be sorted by position; the last node is the finish sentinel
    (station=None, price=0). Returns a FuelPlan. Raises InfeasibleRoute on a gap
    larger than the tank range.
    """
    _check_reachable(nodes, range_miles)

    purchases = []
    total_cost = 0.0
    total_gallons = 0.0
    i = 0
    tank = 0.0  # miles of range currently in the tank
    last = len(nodes) - 1

    while i < last:
        cur = nodes[i]
        # Reachable window: nodes strictly ahead, within a full tank from here.
        window = [j for j in range(i + 1, len(nodes))
                  if nodes[j].position - cur.position <= range_miles + 1e-6]
        # _check_reachable guarantees window is non-empty.

        cheaper = [j for j in window if nodes[j].price < cur.price - 1e-12]
        if cheaper:
            # Drive to the NEAREST cheaper node; buy only enough to reach it.
            target = min(cheaper, key=lambda j: nodes[j].position)
            need = nodes[target].position - cur.position
            buy = max(0.0, need - tank)
        else:
            # Nothing cheaper in range: FILL UP, head to the cheapest in window.
            target = min(window, key=lambda j: (nodes[j].price, nodes[j].position))
            buy = range_miles - tank
            need = nodes[target].position - cur.position

        if buy > 1e-9:
            gallons = buy / mpg
            cost = gallons * cur.price
            total_gallons += gallons
            total_cost += cost
            purchases.append(Purchase(
                station=cur.station, position_miles=cur.position,
                gallons=gallons, price=cur.price, cost=cost))
            tank += buy

        tank -= need
        i = target

    return FuelPlan(purchases=purchases,
                    total_gallons=total_gallons,
                    total_cost=total_cost)


def plan_fuel(corridor_stations, total_miles, range_miles, mpg,
              origin_buffer_miles):
    """Assemble fuel nodes from corridor candidates and solve for min cost.

    ``corridor_stations`` is the ordered output of StationIndex.corridor_stations
    (CorridorStation tuples). The cheapest station near the start becomes the
    departure fill-up (origin, snapped to mile 0); the finish is appended as a
    price-0 sentinel. Raises InfeasibleRoute if the start has no station within
    one tank, or any leg exceeds the range.
    """
    if not corridor_stations:
        raise InfeasibleRoute('No fuel stations found near the route.')

    # Pick the departure fill-up: cheapest station "in the start city" (within the
    # corridor buffer of the origin); fall back to the cheapest within one tank.
    near_start = [c for c in corridor_stations
                  if c.position_miles <= origin_buffer_miles] or \
                 [c for c in corridor_stations
                  if c.position_miles <= range_miles]
    if not near_start:
        raise InfeasibleRoute(
            f'No fuel station within {range_miles:.0f} mi of the start.')
    origin = min(near_start, key=lambda c: c.station.price)

    # Origin node at mile 0; all other corridor stations keep their real mileage.
    nodes = [Node(position=0.0, price=origin.station.price, station=origin.station)]
    for c in corridor_stations:
        if c.station.id == origin.station.id:
            continue
        nodes.append(Node(position=c.position_miles, price=c.station.price,
                          station=c.station))
    nodes.sort(key=lambda n: n.position)
    nodes.append(Node(position=total_miles, price=0.0, station=None))

    return optimal_refuel(nodes, range_miles, mpg)
