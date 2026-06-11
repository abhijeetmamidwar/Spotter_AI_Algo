import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from fuel_optimizer.services.city_centroids import CityCentroidGeocoder

_CITIES_CSV = """ID,STATE_CODE,STATE_NAME,CITY,COUNTY,LATITUDE,LONGITUDE
1,TX,Texas,Dallas,Dallas,32.7767,-96.7970
2,IL,Illinois,Chicago,Cook,41.8781,-87.6298
3,MO,Missouri,Saint Louis,St. Louis,38.6270,-90.1994
4,TX,Texas,Dallas,Other,99.0,99.0
"""


class CityCentroidGeocoderTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._tmp = tempfile.NamedTemporaryFile(
            mode='w', suffix='.csv', delete=False, encoding='utf-8')
        cls._tmp.write(_CITIES_CSV)
        cls._tmp.close()
        cls.geo = CityCentroidGeocoder(Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls):
        Path(cls._tmp.name).unlink(missing_ok=True)
        super().tearDownClass()

    def test_exact_lookup_is_case_insensitive(self):
        self.assertEqual(self.geo.lookup('dallas', 'TX'), (32.7767, -96.7970))
        self.assertEqual(self.geo.lookup('  CHICAGO ', 'IL'), (41.8781, -87.6298))

    def test_first_occurrence_wins(self):
        # The duplicate Dallas/TX row with bogus coords must be ignored.
        self.assertEqual(self.geo.lookup('Dallas', 'TX'), (32.7767, -96.7970))

    def test_state_disambiguates(self):
        self.assertIsNone(self.geo.lookup('Dallas', 'IL'))

    def test_saint_abbreviation_alias(self):
        self.assertEqual(self.geo.lookup('St. Louis', 'MO'), (38.6270, -90.1994))

    def test_unknown_returns_none(self):
        self.assertIsNone(self.geo.lookup('Nowhere', 'ZZ'))
