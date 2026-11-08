"""Validate scan metadata, group pages, and generate PDFs using checked tools."""

from collections import defaultdict
import logging
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Literal

if __package__:
    from .scan_csv import CsvValidationError, ScanRecord, read_csv, student_grade
    from .student_pdfs import MANIFEST_NAME, write_manifest
else:
    from scan_csv import CsvValidationError, ScanRecord, read_csv, student_grade
    from student_pdfs import MANIFEST_NAME, write_manifest


LOGGER = logging.getLogger(__name__)
Grouping = Literal['problems', 'students']


class PdfGenerationError(RuntimeError):
    pass


def group_records(records: list[ScanRecord], by: Grouping) -> dict[str, list[ScanRecord]]:
    """Group validated records, preserving CSV order for each student's pages."""
    groups = defaultdict(list)
    if by == 'problems':
        for record in records:
            groups[(student_grade(record.student_id), record.problem)].append(record)
        return {
            f'{grade}-{problem}.pdf': sorted(groups[(grade, problem)], key=lambda row: row.student_id)
            for grade, problem in sorted(groups)
        }
    if by == 'students':
        for record in records:
            groups[record.student_id].append(record)
        return {
            f'{student_id}-{"".join(sorted({row.problem for row in groups[student_id]}))}.pdf': groups[student_id]
            for student_id in sorted(groups)
        }
    raise ValueError(f'Unknown grouping: {by}')


def run_pdf_tool(arguments: list[str]) -> None:
    try:
        completed = subprocess.run(arguments, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or error.stdout or '').strip()
        raise PdfGenerationError(
            f'{arguments[0]} failed with exit status {error.returncode}: {detail}'
        ) from error
    except OSError as error:
        raise PdfGenerationError(f'Cannot run {arguments[0]}: {error}') from error
    if completed.stderr.strip():
        LOGGER.warning('%s: %s', arguments[0], completed.stderr.strip())


def create_pdf(records: list[ScanRecord], destination: Path) -> None:
    """Replace one destination only after conversion and rotation both succeed."""
    with TemporaryDirectory(prefix='.collate-', dir=destination.parent) as directory:
        converted = Path(directory) / 'converted.pdf'
        run_pdf_tool(['img2pdf', '-o', str(converted), *[str(row.image_path) for row in records]])
        final = converted
        if any(row.rotation for row in records):
            final = Path(directory) / 'rotated.pdf'
            pages = [f'{index}{row.rotation}' for index, row in enumerate(records, 1)]
            run_pdf_tool(['pdftk', str(converted), 'cat', *pages, 'output', str(final)])
        if not final.is_file() or final.stat().st_size == 0:
            raise PdfGenerationError(f'PDF tools did not produce a nonempty PDF for {destination}')
        final.replace(destination)


def collate_csv(
    csv_path: str | Path, by: Grouping, output_dir: str | Path | None = None,
) -> list[Path]:
    """Validate the complete CSV, then write groups under output_dir/by/."""
    records = read_csv(csv_path)
    groups = group_records(records, by)
    tools = ['img2pdf']
    if any(row.rotation for row in records):
        tools.append('pdftk')
    missing = [tool for tool in tools if shutil.which(tool) is None]
    if missing:
        raise PdfGenerationError('Required PDF tools not found: ' + ', '.join(missing))

    base = Path(output_dir).absolute() if output_dir is not None else records[0].image_path.parent
    destination_dir = base / by
    destination_dir.mkdir(parents=True, exist_ok=True)
    manifest = destination_dir / MANIFEST_NAME
    if by == 'students':
        # A failed attempt must not leave an old batch available as the current mailing.
        manifest.unlink(missing_ok=True)
    outputs = []
    student_entries = []
    for filename, rows in groups.items():
        destination = destination_dir / filename
        create_pdf(rows, destination)
        LOGGER.info('Created %s (%d pages)', destination, len(rows))
        outputs.append(destination)
        if by == 'students':
            student_entries.append((rows[0].student_id, destination))
    if by == 'students':
        write_manifest(manifest, student_entries)
        LOGGER.info('Recorded student PDF batch in %s', manifest)
    return outputs


def report_error(error: Exception) -> int:
    messages = error.issues if isinstance(error, CsvValidationError) else [str(error)]
    for message in messages:
        print(f'(EE) {message}', file=sys.stderr)
    return 1


def run_collation(csv_path: Path, by: Grouping, output_dir: Path | None) -> int:
    try:
        collate_csv(csv_path, by, output_dir)
    except (CsvValidationError, PdfGenerationError, OSError, UnicodeError) as error:
        return report_error(error)
    return 0
