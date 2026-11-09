"""Import codes without copying contact details into the marking database."""

import sys
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from assessment.models import Student


class Command(BaseCommand):
    help = 'Add student codes from the shared contact CSV or a legacy one-column roster.'

    def add_arguments(self, parser):
        parser.add_argument('csv', type=Path)

    def handle(self, *args, **options):
        # Reuse the CLI contract without requiring its image/PDF dependencies.
        sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
        from scripts.contacts import read_code_rows
        from scripts.scan_csv import CsvValidationError

        try:
            rows = read_code_rows(options['csv'], (9, 10, 11, 12))
        except (OSError, UnicodeError, CsvValidationError) as error:
            raise CommandError(str(error)) from error
        with transaction.atomic():
            added = sum(Student.objects.get_or_create(code=code)[1] for _, code in rows)
        self.stdout.write(f'Added {added} students; {len(rows) - added} already present. Existing students were kept.')
