"""Contact and batch validation, and previews that never invoke a mail program."""

from contextlib import redirect_stdout
import csv
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import contacts, generation, mailing, student_pdfs
from scripts.scan_csv import CsvValidationError


ROOT = Path(__file__).resolve().parents[1]


class MailingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='vfo mailing preview ')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.batch = self.directory / 'PDFs, current' / 'students'
        self.batch.mkdir(parents=True)
        self.manifest = self.batch / 'manifest.csv'
        self.roster = self.directory / 'contacts.csv'
        self.pdfs = []
        for code in ('0001', '9001'):
            path = self.batch / f'{code}-AB.pdf'
            # Metadata tests need a PDF header; real PDF generation is tested separately.
            path.write_bytes(b'%PDF-1.4\n' + code.encode() + b'\n%%EOF\n')
            self.pdfs.append(path)
        student_pdfs.write_manifest(self.manifest, list(zip(('0001', '9001'), self.pdfs)))
        self.save_contacts([
            ('9001', 'Example', 'Second', 'second@example.org'),
            ('0001', 'Ozoliņš, Jr', 'Mārtiņš', 'first+tag@example.org'),
            ('1001', 'Example', 'Excluded', 'excluded@example.org'),
        ])

    def save_contacts(self, rows, header=contacts.COLUMNS):
        with self.roster.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(rows)

    def read_manifest_rows(self):
        with self.manifest.open(newline='') as stream:
            return list(csv.DictReader(stream))

    def save_manifest_rows(self, rows):
        with self.manifest.open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=student_pdfs.COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

    def run_preview(self, *extra):
        return subprocess.run(
            [sys.executable, '-B', str(ROOT / 'scripts/pipeline.py'), 'mail',
             '--contacts', str(self.roster), '--manifest', str(self.manifest), *extra],
            cwd='/tmp', env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'),
            text=True, capture_output=True, check=False,
        )

    def test_contact_roster_preserves_codes_and_unicode_names(self):
        roster = contacts.read_contacts(self.roster)
        self.assertEqual(roster['0001'].student_code, '0001')
        self.assertEqual(roster['0001'].family_name, 'Ozoliņš, Jr')
        self.assertEqual(roster['0001'].given_name, 'Mārtiņš')
        self.assertEqual(roster['0001'].email, 'first+tag@example.org')

    def test_contact_header_order_is_explicit_and_flexible(self):
        self.save_contacts([('one@example.org', 'Given', '0001', 'Family')],
                           header=('email', 'given_name', 'student_code', 'family_name'))
        self.assertEqual(contacts.read_contacts(self.roster)['0001'].family_name, 'Family')

    def test_bad_contact_rows_are_reported_with_row_numbers(self):
        self.save_contacts([
            ('0001', 'Family', 'Given', 'one@example.org'),
            ('0001', 'Duplicate', 'Given', 'two@example.org'),
            ('8888', 'Reserved', 'Given', 'three@example.org'),
            ('001', 'Short', 'Given', 'four@example.org'),
            ('????', 'Unresolved', 'Given', 'five@example.org'),
            ('1001', '', 'Given', 'six@example.org'),
            ('1002', 'Family', '', 'seven@example.org'),
            ('1003', 'Family', 'Given', 'not-an-address'),
            ('1004', 'Family', 'Given', 'one@example.org,two@example.org'),
            ('1005', 'Family', 'Given', 'one@example.org\nBcc: two@example.org'),
            ('1006', 'Family', 'Given\tName', 'eight@example.org'),
        ])
        with self.assertRaises(CsvValidationError) as caught:
            contacts.read_contacts(self.roster)
        for row in range(3, 13):
            self.assertIn(f'row {row}', str(caught.exception))

    def test_invalid_email_syntax_is_rejected(self):
        for value in ('', '@', 'name', 'a@', 'a@@example.org',
                      'Name <one@example.org>', 'one@example.org;two@example.org',
                      'a@example.org trailing', 'a@exa mple.org'):
            with self.subTest(value=value):
                self.assertFalse(contacts.is_mailbox(value))

    def test_empty_bad_header_and_malformed_csv_are_rejected(self):
        for text in ('', 'student_code,family_name,given_name,email\n',
                     'code,family_name,given_name,email\n0001,A,B,a@example.org\n',
                     'student_code,family_name,given_name,email\n0001,too,few\n',
                     'student_code,family_name,given_name,email\n"unfinished'):
            with self.subTest(text=text):
                self.roster.write_text(text)
                result = self.run_preview()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertNotIn('Traceback', result.stderr)

    def test_manifest_contains_relative_paths_and_actual_hashes(self):
        rows = self.read_manifest_rows()
        self.assertEqual([row['pdf_path'] for row in rows], ['0001-AB.pdf', '9001-AB.pdf'])
        for row, path in zip(rows, self.pdfs):
            self.assertEqual(row['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
        records = student_pdfs.read_manifest(self.manifest)
        self.assertEqual(records[0].pdf_path, self.pdfs[0])
        self.assertEqual(records[0].size_bytes, self.pdfs[0].stat().st_size)

    def test_manifest_stays_valid_when_its_folder_is_moved(self):
        moved = self.directory / 'moved batch'
        shutil.copytree(self.batch, moved)
        self.pdfs[0].unlink()
        records = student_pdfs.read_manifest(moved / 'manifest.csv')
        self.assertEqual(records[0].pdf_path, moved / self.pdfs[0].name)

    def test_changed_or_missing_pdf_blocks_the_entire_preview(self):
        for change in ('changed', 'missing'):
            with self.subTest(change=change):
                previous = self.pdfs[1].read_bytes()
                if change == 'changed':
                    self.pdfs[1].write_bytes(previous + b'changed')
                else:
                    self.pdfs[1].unlink()
                result = self.run_preview()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertIn('row 3', result.stderr)
                self.assertNotIn('Traceback', result.stderr)
                self.pdfs[1].write_bytes(previous)

    def test_non_pdf_payload_is_rejected_even_with_matching_hash(self):
        self.pdfs[0].write_text('not a PDF')
        rows = self.read_manifest_rows()
        rows[0]['sha256'] = hashlib.sha256(self.pdfs[0].read_bytes()).hexdigest()
        self.save_manifest_rows(rows)
        with self.assertRaisesRegex(CsvValidationError, 'PDF header'):
            student_pdfs.read_manifest(self.manifest)

    def test_duplicate_code_invalid_hash_and_wrong_code_pdf_are_rejected(self):
        original = self.read_manifest_rows()
        variants = [
            [original[0], original[0]],
            [{**original[0], 'sha256': 'invalid'}],
            [{**original[0], 'student_code': '9001'}],
            [{**original[0], 'pdf_path': ''}],
            [],
        ]
        for rows in variants:
            with self.subTest(rows=rows):
                self.save_manifest_rows(rows)
                with self.assertRaises(CsvValidationError):
                    student_pdfs.read_manifest(self.manifest)

    def test_matching_uses_codes_and_reports_exclusions(self):
        plan = mailing.prepare_mailing(self.roster, self.manifest)
        self.assertEqual([row.contact.student_code for row in plan.messages], ['0001', '9001'])
        self.assertEqual(plan.messages[0].contact.given_name, 'Mārtiņš')
        self.assertEqual(plan.messages[0].attachment.pdf_path, self.pdfs[0])
        self.assertEqual([contact.student_code for contact in plan.excluded_contacts], ['1001'])

    def test_the_same_roster_drives_generation_and_mailing_without_rewriting(self):
        original = self.roster.read_bytes()
        students = generation.read_students(self.roster, (9, 10, 11, 12))
        self.assertEqual(students, ('9001', '0001', '1001'))
        plan = mailing.prepare_mailing(self.roster, self.manifest)
        self.assertEqual({row.contact.student_code for row in plan.messages}
                         | {contact.student_code for contact in plan.excluded_contacts}, set(students))
        self.assertEqual(self.roster.read_bytes(), original)

    def test_missing_contact_blocks_preview_without_partial_output(self):
        self.save_contacts([('0001', 'Example', 'Student', 'one@example.org')])
        result = self.run_preview()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertIn('No contact for student code 9001', result.stderr)

    def test_shared_email_address_is_reported_without_merging_students(self):
        self.save_contacts([
            ('0001', 'Example', 'First', 'family@example.org'),
            ('9001', 'Example', 'Second', 'family@example.org'),
        ])
        plan = mailing.prepare_mailing(self.roster, self.manifest)
        self.assertEqual(len(plan.messages), 2)
        self.assertEqual(plan.shared_addresses, {'family@example.org': ('0001', '9001')})
        result = self.run_preview()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Shared email address', result.stderr)

    def test_preview_is_read_only_and_does_not_start_any_process(self):
        before = {path: path.read_bytes() for path in (self.roster, self.manifest, *self.pdfs)}
        stream = io.StringIO(newline='')
        with patch('subprocess.run', side_effect=AssertionError('Preview must not invoke a mail program')):
            with redirect_stdout(stream):
                with self.assertLogs(mailing.LOGGER, level='INFO') as logs:
                    mailing.preview_mailing(self.roster, self.manifest)
        rows = list(csv.DictReader(io.StringIO(stream.getvalue())))
        self.assertEqual([row['student_code'] for row in rows], ['0001', '9001'])
        self.assertEqual(rows[0]['family_name'], 'Ozoliņš, Jr')
        self.assertEqual(rows[0]['pdf_path'], str(self.pdfs[0]))
        self.assertTrue(any('Excluded' in message and '1001' in message for message in logs.output))
        for path, contents in before.items():
            self.assertEqual(path.read_bytes(), contents)
        result = self.run_preview()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('no messages sent', result.stderr)
        result = self.run_preview('--send')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
