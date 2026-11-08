"""Read shared student rosters and validate contact details for mailing."""

import csv
from dataclasses import dataclass
from email.errors import HeaderParseError
from email.headerregistry import Address
from pathlib import Path
import re

if __package__:
    from .scan_csv import CsvValidationError, read_table, student_grade
else:
    from scan_csv import CsvValidationError, read_table, student_grade


COLUMNS = ('student_code', 'family_name', 'given_name', 'email')


@dataclass(frozen=True)
class StudentContact:
    student_code: str
    family_name: str
    given_name: str
    email: str


def has_control_characters(value: str) -> bool:
    return any(ord(character) < 32 or 127 <= ord(character) < 160 for character in value)


def is_mailbox(value: str) -> bool:
    """Check one plain mailbox's syntax, without claiming the address exists."""
    if not value or has_control_characters(value):
        return False
    try:
        address = Address(addr_spec=value)
    except (ValueError, HeaderParseError):
        return False
    return bool(address.username and address.domain and address.addr_spec == value)


def student_code_issue(
    code: str, seen: set[str], location: str, grades: tuple[int, ...] | None = None,
) -> str | None:
    issue = None
    if not re.fullmatch(r'[0-9]{4}', code) or code == '8888':
        issue = f'{location}: invalid or reserved student code {code!r}'
    elif code in seen:
        issue = f'{location}: duplicate student code {code}'
    elif grades is not None and student_grade(code) not in grades:
        issue = f'{location}: grade for {code} is not configured'
    seen.add(code)
    return issue


def read_code_rows(path: str | Path, grades: tuple[int, ...] | None = None) -> list[tuple[int, str]]:
    """Extract code rows from contact CSVs or legacy one-column rosters.

    Names and addresses are deliberately not validated here: they may still be
    incomplete when worksheets are printed. Mailing uses read_contacts instead.
    """
    path = Path(path)
    rows = []
    issues = []
    first_record = True
    contact_format = False
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream, strict=True)
        try:
            for index, row in enumerate(reader, 1):
                if not row or (len(row) == 1 and not row[0].strip()):
                    continue
                if first_record:
                    first_record = False
                    if len(row) > 1:
                        contact_format = True
                        break
                    if row[0].strip() == 'student_code':
                        continue
                if len(row) != 1:
                    issues.append(f'{path}: row {index}: expected one student-code column')
                else:
                    rows.append((index, row[0].strip()))
        except csv.Error as error:
            issues.append(f'{path}: CSV line {reader.line_num}: {error}')
    if contact_format:
        rows = [(index, row['student_code'].strip()) for index, row in read_table(path, COLUMNS)]
    seen = set()
    for index, code in rows:
        issue = student_code_issue(code, seen, f'{path}: row {index}', grades)
        if issue:
            issues.append(issue)
    if not rows and not issues:
        issues.append(f'{path}: student roster contains no codes')
    if issues:
        raise CsvValidationError(issues)
    return rows


def read_contacts(path: str | Path) -> dict[str, StudentContact]:
    contacts = {}
    seen = set()
    issues = []
    for index, row in read_table(path, COLUMNS):
        values = {key: value.strip() for key, value in row.items()}
        code = values['student_code']
        location = f'{path}: row {index}'
        row_issues = []
        issue = student_code_issue(code, seen, location)
        if issue:
            row_issues.append(issue)
        for field in ('family_name', 'given_name'):
            if not values[field] or has_control_characters(row[field]):
                row_issues.append(f'{location}: {field} must be nonempty text without control characters')
        if has_control_characters(row['email']) or not is_mailbox(values['email']):
            row_issues.append(f'{location}: email must contain one plain mailbox address')
        issues.extend(row_issues)
        if not row_issues:
            contacts[code] = StudentContact(**values)
    if not contacts and not issues:
        issues.append(f'{path}: contact roster contains no students')
    if issues:
        raise CsvValidationError(issues)
    return contacts
