"""The current student-PDF batch manifest used to prepare mailings."""

import csv
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

if __package__:
    from .scan_csv import CsvValidationError, read_table
else:
    from scan_csv import CsvValidationError, read_table


MANIFEST_NAME = 'manifest.csv'
COLUMNS = ('student_code', 'pdf_path', 'sha256')


@dataclass(frozen=True)
class StudentPdf:
    student_code: str
    pdf_path: Path
    sha256: str
    size_bytes: int


def describe_pdf(student_code: str, path: Path) -> StudentPdf:
    """Check the filename and PDF header, then hash the file in bounded memory."""
    if not re.fullmatch(r'[0-9]{4}', student_code) or student_code == '8888':
        raise ValueError(f'invalid or reserved student code {student_code!r}')
    if not re.fullmatch(re.escape(student_code) + r'-[A-Y]+\.pdf', path.name):
        raise ValueError(f'PDF filename must match student code {student_code}: {path.name}')
    if not path.is_file():
        raise ValueError(f'PDF file does not exist or is not a regular file: {path}')
    with path.open('rb') as stream:
        size = os.fstat(stream.fileno()).st_size
        if size <= 5 or stream.read(5) != b'%PDF-':
            raise ValueError(f'file has no PDF header: {path}')
        stream.seek(0)
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return StudentPdf(student_code, path, digest, size)


def write_manifest(path: Path, entries: list[tuple[str, Path]]) -> None:
    """Atomically publish the completed batch, with paths relative to the manifest."""
    records = []
    seen = set()
    for code, pdf in entries:
        if code in seen:
            raise CsvValidationError([f'Duplicate student code {code} in PDF batch'])
        seen.add(code)
        try:
            records.append(describe_pdf(code, pdf))
        except (ValueError, OSError) as error:
            raise CsvValidationError([str(error)]) from error
    if not records:
        raise CsvValidationError(['Student PDF batch is empty'])
    with TemporaryDirectory(prefix='.manifest-', dir=path.parent) as directory:
        temporary = Path(directory) / 'manifest.csv'
        with temporary.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(COLUMNS)
            for record in records:
                writer.writerow((record.student_code,
                                 os.path.relpath(record.pdf_path, path.parent), record.sha256))
        temporary.replace(path)


def read_manifest(path: str | Path) -> list[StudentPdf]:
    """Accept only the listed PDFs whose current bytes match their recorded hashes."""
    path = Path(path).absolute()
    records = []
    seen = set()
    issues = []
    for index, row in read_table(path, COLUMNS):
        location = f'{path}: row {index}'
        code = row['student_code'].strip()
        digest = row['sha256'].strip().lower()
        if code in seen:
            issues.append(f'{location}: duplicate student code {code}')
        seen.add(code)
        if not re.fullmatch(r'[0-9a-f]{64}', digest):
            issues.append(f'{location}: invalid SHA-256 hash')
        if not row['pdf_path'].strip() or '\0' in row['pdf_path']:
            issues.append(f'{location}: PDF path is empty or contains a null character')
            continue
        pdf = Path(row['pdf_path'])
        if not pdf.is_absolute():
            pdf = path.parent / pdf
        try:
            record = describe_pdf(code, pdf)
        except (ValueError, OSError) as error:
            issues.append(f'{location}: {error}')
            continue
        if record.sha256 != digest:
            issues.append(f'{location}: PDF has changed since collation; regenerate the manifest: {pdf}')
        records.append(record)
    if not records and not issues:
        issues.append(f'{path}: manifest contains no student PDFs')
    if issues:
        raise CsvValidationError(issues)
    return records
