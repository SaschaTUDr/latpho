#!/usr/bin/env python
"""Generate worksheets, process scans, and prepare student PDF mailing previews."""

import argparse
from contextlib import redirect_stdout
import logging
import math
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

    generate = commands.add_parser('generate', help='plan and print session-specific worksheets')
    generate.add_argument('--config', required=True, type=Path, help='event TOML configuration')
    source = generate.add_mutually_exclusive_group(required=True)
    source.add_argument('--students', type=Path, help='shared contact CSV or one-column code roster for initial packets')
    source.add_argument('--spares', action='store_true', help='generate blank-code reserves using configured counts')
    generate.add_argument('--session', type=int, choices=(1, 2), help='generate only this session; default both separately')
    generate.add_argument('--output-dir', type=Path, default=Path('build/worksheets'))
    generate.add_argument('--plan-only', action='store_true', help='validate and report counts without writing files')
    generate.add_argument('--overwrite', action='store_true', help='replace existing batch PDFs and manifests')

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

    mail = commands.add_parser('mail', help='preview student messages, or submit through Mutt with --send')
    mail.add_argument('--contacts', required=True, type=Path, help='student contact CSV with a header')
    mail.add_argument('--manifest', required=True, type=Path, help='manifest.csv from student collation')
    mail.add_argument('--subject', help='single-line subject template')
    mail.add_argument('--body', type=Path, help='UTF-8 plain-text body template')
    mail.add_argument('--log', type=Path, help='JSONL delivery log; required for sending')
    mail.add_argument('--send', action='store_true', help='submit messages through Mutt; default preview only')
    mail.add_argument('--resend', action='store_true', help='explicitly allow previously submitted/uncertain attempts again')
    mail.add_argument('--only', nargs='+', metavar='CODE', help='limit this run to these student codes')
    mail.add_argument('--mutt-config', type=Path, help='optional alternate Mutt configuration file')
    mail.add_argument('--timeout', type=float, default=120, help='Mutt timeout in seconds; default 120')
    args = parser.parse_args(argv)
    if args.command == 'mail':
        if (args.subject is None) != (args.body is None):
            parser.error('provide --subject and --body together')
        if args.send and (args.subject is None or args.body is None or args.log is None):
            parser.error('--send requires --subject, --body, and --log')
        if args.resend and args.log is None:
            parser.error('--resend requires --log')
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            parser.error('--timeout must be finite and positive')

    try:
        if args.command == 'generate':
            if __package__:
                from .generation import GenerationError, run_generation
            else:
                from generation import GenerationError, run_generation
            try:
                run_generation(args.config, args.students, args.output_dir,
                               spares=args.spares, session=args.session,
                               plan_only=args.plan_only, overwrite=args.overwrite)
            except GenerationError as error:
                return report_error(error)
            return 0
        if args.command == 'detect':
            return detect_to_csv(args.PATH, args.csv, args.overwrite)
        if args.command == 'validate':
            records = read_csv(args.CSV)
            LOGGER.info('Valid CSV: %d scans', len(records))
            return 0
        if args.command == 'mail':
            if __package__:
                from .mailing import MailingError, run_mailing
            else:
                from mailing import MailingError, run_mailing
            try:
                return run_mailing(args.contacts, args.manifest, subject=args.subject,
                                   body_path=args.body, log_path=args.log, send=args.send,
                                   resend=args.resend, only=args.only,
                                   mutt_config=args.mutt_config, timeout=args.timeout)
            except MailingError as error:
                return report_error(error)
        return run_collation(args.CSV, args.by, args.output_dir)
    except (CsvValidationError, OSError, UnicodeError, ImportError) as error:
        return report_error(error)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='(II) %(message)s')
    sys.exit(main())
