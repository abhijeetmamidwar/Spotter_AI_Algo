import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from fuel_optimizer.models import FuelStation

_CITIES_CSV = """ID,STATE_CODE,STATE_NAME,CITY,COUNTY,LATITUDE,LONGITUDE
1,TX,Texas,Dallas,Dallas,32.7767,-96.7970
2,OK,Oklahoma,Big Cabin,Craig,36.5390,-95.2225
"""

# id 7: appears 3x with differing prices -> mean = (3.00 + 3.20 + 3.40)/3 = 3.20
# id 9: Canadian (ON) -> dropped
# id 11: city not in centroid dataset -> skipped (ungeocoded)
_FUEL_CSV = """OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price
7,WOODSHED,"I-44, EXIT 283",Big Cabin,OK,307,3.00
7,WOODSHED ALT,"I-44, EXIT 283",Big Cabin,OK,307,3.20
7,WOODSHED,"I-44, EXIT 283",Big Cabin,OK,307,3.40
9,MAPLE STOP,"HWY 401",Toronto,ON,420,4.10
11,GHOST STATION,"NOWHERE RD",Atlantis,TX,5,3.50
12,DALLAS FUEL,"I-35",Dallas,TX,99,2.90
"""


class LoaderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cities = _write_tmp(_CITIES_CSV)
        cls.fuel = _write_tmp(_FUEL_CSV)
        call_command(
            'load_fuel_stations', str(cls.fuel),
            '--reset', '--cities-csv', str(cls.cities),
            stdout=StringIO(),
        )

    def test_canadian_rows_dropped(self):
        self.assertFalse(FuelStation.objects.filter(state='ON').exists())

    def test_ungeocoded_rows_skipped(self):
        # id 11 is in TX but city "Atlantis" is absent from the centroid set.
        self.assertFalse(FuelStation.objects.filter(truckstop_id=11).exists())

    def test_duplicate_id_collapses_to_mean_price(self):
        station = FuelStation.objects.get(truckstop_id=7)
        self.assertAlmostEqual(float(station.retail_price), 3.20, places=4)

    def test_geocoded_coordinates_attached(self):
        station = FuelStation.objects.get(truckstop_id=12)
        self.assertAlmostEqual(float(station.latitude), 32.7767, places=4)
        self.assertAlmostEqual(float(station.longitude), -96.7970, places=4)

    def test_only_valid_us_stations_loaded(self):
        # ids 7 and 12 only (9 Canadian, 11 ungeocoded).
        self.assertEqual(FuelStation.objects.count(), 2)


def _write_tmp(content: str) -> Path:
    tmp = tempfile.NamedTemporaryFile(
        mode='w', suffix='.csv', delete=False, encoding='utf-8')
    tmp.write(content)
    tmp.close()
    return Path(tmp.name)
