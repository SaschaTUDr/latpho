#!/usr/bin/env python
"""Detect scans, review an editable CSV, validate it, and collect PDFs."""

import argparse
from contextlib import redirect_stdout
import logging
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

if __package__:
    from .collation import report_error, run_collation
    from .scan_csv import CsvValidationError, read_csv
else:
    from collation import report_error, run_collation
    from scan_csv import CsvValidationError, read_csv


LOGGER = logging.getLogger(__name__)


def detect_to_csv(path: Path, csv_path: Path, overwrite: bool = False) -> int:
    """Save successful detections, leaving the CSV available for manual review."""
    if csv_path.exists() and not overwrite:
        raise FileExistsError(f'{csv_path} already exists; use --overwrite to replace it')
    # Validation and collation do not need to import OpenCV or load ZBar.
    if __package__:
        from . import detection
    else:
        import detection

    csv_path = csv_path.absolute()
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.detect-', dir=csv_path.parent) as directory:
        temporary_csv = Path(directory) / 'detected.csv'
        with temporary_csv.open('w', encoding='utf-8', newline='') as stream:
            with redirect_stdout(stream):
                status = detection.main([str(path.absolute())])
        if temporary_csv.stat().st_size == 0:
            LOGGER.error('No scans were recorded; CSV was not replaced')
            return status or 1
        temporary_csv.replace(csv_path)
    LOGGER.info('Saved %s; review and validate this CSV before collation', csv_path)
    if status:
        LOGGER.warning('Detection failed for some scans; CSV contains successful scans only')
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)

    detect = commands.add_parser('detect', help='save detection results as an editable CSV')
    detect.add_argument('PATH', type=Path, help='scanned image or directory of lowercase .jpg files')
    detect.add_argument('--csv', required=True, type=Path, help='CSV to create, using absolute image paths')
    detect.add_argument('--overwrite', action='store_true', help='replace an existing CSV, including manual corrections')

    validate = commands.add_parser('validate', help='report rows needing correction; write no files')
    validate.add_argument('CSV', type=Path)

    collate = commands.add_parser('collate', help='validate the CSV and generate grouped PDFs')
    collate.add_argument('CSV', type=Path)
    collate.add_argument('--by', required=True, choices=('problems', 'students'))
    collate.add_argument('--output-dir', type=Path, help='base directory for the grouping folder; defaults beside the first scan')
    args = parser.parse_args(argv)

    try:
        if args.command == 'detect':
            return detect_to_csv(args.PATH, args.csv, args.overwrite)
        if args.command == 'validate':
            records = read_csv(args.CSV)
            LOGGER.info('Valid CSV: %d scans', len(records))
            return 0
        return run_collation(args.CSV, args.by, args.output_dir)
    except (CsvValidationError, OSError, UnicodeError, ImportError) as error:
        return report_error(error)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='(II) %(message)s')
    sys.exit(main())
