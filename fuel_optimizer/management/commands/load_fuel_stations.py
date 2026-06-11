"""Load and clean the fuel-price file into the FuelStation table.

This is a one-time, offline data build. It does the work that must never happen
inside a request:

  1. Drops Canadian rows (the assignment is USA-only).
  2. De-duplicates by OPIS Truckstop ID, keeping the MEAN retail price across
     that ID's repeated snapshots (decided rule, see docs/03-execution-plan.md).
  3. Geocodes each station offline via the bundled city-centroid dataset, so the
     request path never calls a geocoder for stations.
  4. Bulk-inserts the result in a single pass.

Run:  python manage.py load_fuel_stations [csv_path] [--reset]
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fuel_optimizer.models import FuelStation
from fuel_optimizer.services.city_centroids import CityCentroidGeocoder

# Canadian provinces present in the file but out of scope (USA-only).
CANADIAN_PROVINCES = {'AB', 'BC', 'MB', 'NB', 'NL', 'NS', 'NT', 'NU', 'ON',
                      'PE', 'QC', 'SK', 'YT'}

_PRICE_QUANTUM = Decimal('0.0001')


class Command(BaseCommand):
    help = 'Load, clean, dedupe, and geocode fuel stations from the price CSV.'

    def add_arguments(self, parser):
        default_csv = settings.BASE_DIR / 'fuel-prices-for-be-assessment.csv'
        parser.add_argument(
            'csv_file', nargs='?', type=str, default=str(default_csv),
            help='Path to the fuel price CSV (defaults to the bundled assessment file).',
        )
        parser.add_argument(
            '--reset', action='store_true',
            help='Delete existing FuelStation rows before loading (idempotent re-run).',
        )
        parser.add_argument(
            '--cities-csv', type=str, default=None,
            help='Override path to the city-centroid dataset.',
        )

    def handle(self, *args, **opts):
        csv_file = opts['csv_file']
        cities_csv = opts['cities_csv'] or settings.FUEL_OPTIMIZER['CITY_CENTROID_CSV']

        try:
            geocoder = CityCentroidGeocoder(cities_csv)
        except OSError as exc:
            raise CommandError(f'Could not read city-centroid dataset: {exc}')
        self.stdout.write(f'Loaded {len(geocoder)} city centroids.')

        # --- Pass 1: read + clean + dedupe by truckstop_id (mean price) ---
        import csv as _csv
        try:
            fh = open(csv_file, newline='', encoding='utf-8')
        except OSError as exc:
            raise CommandError(f'Could not open price CSV: {exc}')

        rows_read = canadian_skipped = malformed = 0
        prices_by_id: dict[int, list[Decimal]] = defaultdict(list)
        meta_by_id: dict[int, dict] = {}

        with fh:
            for row in _csv.DictReader(fh):
                rows_read += 1
                state = (row.get('State') or '').strip()
                if state in CANADIAN_PROVINCES:
                    canadian_skipped += 1
                    continue
                try:
                    tsid = int(row['OPIS Truckstop ID'])
                    price = Decimal(row['Retail Price']).quantize(
                        _PRICE_QUANTUM, rounding=ROUND_HALF_UP)
                    rack_id = int(row['Rack ID'])
                except (KeyError, ValueError, InvalidOperation, TypeError):
                    malformed += 1
                    continue

                prices_by_id[tsid].append(price)
                # First occurrence wins for descriptive fields (deterministic).
                if tsid not in meta_by_id:
                    meta_by_id[tsid] = {
                        'name': (row.get('Truckstop Name') or '').strip(),
                        'address': (row.get('Address') or '').strip(),
                        'city': (row.get('City') or '').strip(),
                        'state': state,
                        'rack_id': rack_id,
                    }

        # --- Pass 2: geocode + build objects ---
        stations, geocoded, ungeocoded = [], 0, 0
        unmatched_samples = []
        for tsid, prices in prices_by_id.items():
            meta = meta_by_id[tsid]
            mean_price = (sum(prices) / Decimal(len(prices))).quantize(
                _PRICE_QUANTUM, rounding=ROUND_HALF_UP)

            coords = geocoder.lookup(meta['city'], meta['state'])
            if coords is None:
                ungeocoded += 1
                if len(unmatched_samples) < 10:
                    unmatched_samples.append(f"{meta['city']}, {meta['state']}")
                continue
            geocoded += 1
            lat, lng = coords
            stations.append(FuelStation(
                truckstop_id=tsid,
                name=meta['name'],
                address=meta['address'],
                city=meta['city'],
                state=meta['state'],
                rack_id=meta['rack_id'],
                retail_price=mean_price,
                latitude=Decimal(str(round(lat, 6))),
                longitude=Decimal(str(round(lng, 6))),
            ))

        # --- Write ---
        with transaction.atomic():
            if opts['reset']:
                deleted, _ = FuelStation.objects.all().delete()
                self.stdout.write(f'Reset: removed {deleted} existing rows.')
            FuelStation.objects.bulk_create(stations, batch_size=1000, ignore_conflicts=True)

        # --- Summary ---
        unique_ids = len(prices_by_id)
        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('Load complete:'))
        self.stdout.write(f'  rows read            : {rows_read}')
        self.stdout.write(f'  canadian skipped     : {canadian_skipped}')
        self.stdout.write(f'  malformed skipped    : {malformed}')
        self.stdout.write(f'  unique truckstop ids : {unique_ids}')
        self.stdout.write(f'  geocoded (inserted)  : {geocoded}')
        self.stdout.write(f'  ungeocoded (skipped) : {ungeocoded}')
        if unmatched_samples:
            self.stdout.write(f'  sample unmatched     : {", ".join(unmatched_samples)}')
        self.stdout.write(f'  total in DB now      : {FuelStation.objects.count()}')
