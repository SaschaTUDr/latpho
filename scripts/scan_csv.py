"""The editable, four-column contract between detection and PDF collation."""

import csv
from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Iterable, TextIO


@dataclass(frozen=True)
class ScanRecord:
    image_path: Path
    student_id: str
    problem: str
    rotation: str
    source_row: int = field(default=0, compare=False, repr=False)

    def csv_fields(self) -> tuple[str, str, str, str]:
        return str(self.image_path), self.student_id, self.problem, self.rotation


class CsvValidationError(ValueError):
    def __init__(self, issues: list[str]):
        self.issues = issues
        super().__init__('\n'.join(issues))


def student_grade(student_id: str) -> int:
    """The first code digit gives the grade; 0, 1, and 2 mean 10, 11, and 12."""
    first_digit = int(student_id[0])
    return first_digit if first_digit > 2 else first_digit + 10


def read_table(path: str | Path, columns: tuple[str, ...]) -> list[tuple[int, dict[str, str]]]:
    """Read a header-based CSV, preserving text values and reporting row numbers."""
    path = Path(path)
    rows = []
    issues = []
    header = None
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream, strict=True)
        try:
            for index, row in enumerate(reader, 1):
                if not row:
                    continue
                if header is None:
                    header = [value.strip() for value in row]
                    if len(header) != len(columns) or set(header) != set(columns):
                        raise CsvValidationError([
                            f'{path}: row {index}: expected header fields {", ".join(columns)}',
                        ])
                    continue
                if len(row) != len(header):
                    issues.append(f'{path}: row {index}: expected {len(header)} fields, got {len(row)}')
                else:
                    rows.append((index, dict(zip(header, row))))
        except csv.Error as error:
            issues.append(f'{path}: CSV line {reader.line_num}: {error}')
    if header is None:
        issues.append(f'{path}: CSV contains no header')
    if issues:
        raise CsvValidationError(issues)
    return rows


def write_csv(stream: TextIO, records: Iterable[ScanRecord]) -> None:
    """Write metadata without a header, retaining leading zeros and quoting paths."""
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerows(record.csv_fields() for record in records)


def validation_issues(records: list[ScanRecord]) -> list[str]:
    issues = []
    for index, record in enumerate(records, 1):
        location = f'row {record.source_row or index} ({record.image_path})'
        if '?' in record.student_id or record.student_id == '8888':
            issues.append(f'{location}: unresolved student code {record.student_id!r}')
        elif not re.fullmatch(r'[0-9]{4}', record.student_id):
            issues.append(f'{location}: student code must contain four digits, got {record.student_id!r}')
        if record.problem == 'Z':
            issues.append(f'{location}: unresolved problem code Z')
        elif not re.fullmatch(r'[A-Y]', record.problem):
            issues.append(f'{location}: problem must be one uppercase letter A-Y, got {record.problem!r}')
        if record.rotation not in ('', 'south'):
            issues.append(f'{location}: rotation must be empty or south, got {record.rotation!r}')
        try:
            if not record.image_path.is_file():
                issues.append(f'{location}: image file does not exist or is not a regular file')
        except (OSError, ValueError) as error:
            issues.append(f'{location}: invalid image path: {error}')
    return issues


def read_csv(path: str | Path) -> list[ScanRecord]:
    """Read and validate all rows; relative image paths are relative to the CSV."""
    path = Path(path).absolute()
    records = []
    issues = []
    # utf-8-sig also accepts the BOM commonly added by spreadsheet applications.
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream, strict=True)
        try:
            for index, row in enumerate(reader, 1):
                if not row:
                    continue
                if len(row) != 4:
                    issues.append(f'row {index}: expected four CSV fields, got {len(row)}')
                    continue
                image, student_id, problem, rotation = row
                if not image.strip() or '\0' in image:
                    issues.append(f'row {index}: image path is empty or contains a null character')
                    continue
                image_path = Path(image)
                if not image_path.is_absolute():
                    image_path = path.parent / image_path
                records.append(ScanRecord(
                    image_path, student_id.strip(), problem.strip(), rotation.strip(), index,
                ))
        except csv.Error as error:
            issues.append(f'CSV line {reader.line_num}: {error}')
    issues.extend(validation_issues(records))
    if not records and not issues:
        issues.append('CSV contains no scan records')
    if issues:
        raise CsvValidationError(issues)
    return records
