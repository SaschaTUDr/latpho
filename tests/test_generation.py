"""Worksheet planning, production safeguards, and template/detector compatibility."""

import csv
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from scripts import contacts, detection, generation
from scripts.scan_csv import CsvValidationError


ROOT = Path(__file__).resolve().parents[1]
CONFIG = '''grades = [9, 10, 11, 12]
[sessions]
"1" = "DE"
"2" = "ABC"
[graph_supplements."9"]
E = 1
[graph_supplements."10"]
B = 2
[spares.regular]
A = 1
D = 2
[spares.graph]
E = 1
'''


def run_generate(*arguments, cwd=None):
    return subprocess.run(
        [sys.executable, '-B', str(ROOT / 'scripts/pipeline.py'), 'generate', *map(str, arguments)],
        cwd=cwd, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'),
        capture_output=True, text=True, check=False,
    )


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='vfo worksheet plan ')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.config_path = self.directory / 'event.toml'
        self.config_path.write_text(CONFIG)
        self.config = generation.load_config(self.config_path)
        self.roster = self.directory / 'students.csv'
        self.roster.write_text('student_code\n9002\n9001\n0001\n')

    def test_initial_packets_are_separated_by_grade_and_session(self):
        students = generation.read_students(self.roster, self.config.grades)
        batches = generation.plan_batches(self.config, students)
        self.assertEqual([str(batch.relative_pdf) for batch in batches], [
            'session-1/initial-grade-9.pdf', 'session-1/initial-grade-10.pdf',
            'session-2/initial-grade-9.pdf', 'session-2/initial-grade-10.pdf',
        ])
        expected = [
            [('9002', 'D', 'regular'), ('9002', 'E', 'regular'), ('9002', 'E', 'graph'),
             ('9001', 'D', 'regular'), ('9001', 'E', 'regular'), ('9001', 'E', 'graph')],
            [('0001', 'D', 'regular'), ('0001', 'E', 'regular')],
            [('9002', 'A', 'regular'), ('9002', 'B', 'regular'), ('9002', 'C', 'regular'),
             ('9001', 'A', 'regular'), ('9001', 'B', 'regular'), ('9001', 'C', 'regular')],
            [('0001', 'A', 'regular'), ('0001', 'B', 'regular'),
             ('0001', 'B', 'graph'), ('0001', 'B', 'graph'), ('0001', 'C', 'regular')],
        ]
        for batch, sheets in zip(batches, expected):
            self.assertEqual([(row.student_code, row.problem, row.front) for row in batch.worksheets], sheets)
            self.assertTrue(all(row.back == 'regular' for row in batch.worksheets))
            self.assertEqual(batch.pages, 2 * len(sheets))
        # Five regular worksheets for each student, plus the selected supplements.
        self.assertEqual(sum(row.front == 'regular' for batch in batches for row in batch.worksheets), 15)

    def test_spare_counts_do_not_depend_on_roster_or_grade_count(self):
        batches = generation.plan_batches(self.config, spares=True)
        self.assertEqual([(str(batch.relative_pdf), batch.pages) for batch in batches], [
            ('session-1/spares-regular.pdf', 4),
            ('session-1/spares-graph.pdf', 2),
            ('session-2/spares-regular.pdf', 2),
        ])
        self.assertTrue(all(row.student_code == '8888' for batch in batches for row in batch.worksheets))
        selected = generation.plan_batches(self.config, spares=True, session=2)
        self.assertEqual(len(selected), 1)
        self.assertEqual({row.problem for row in selected[0].worksheets}, {'A'})

    def test_roster_accepts_legacy_list_and_preserves_leading_zeros(self):
        for contents in ('9001\n0001\n', '\ufeff\nstudent_code\n9001\n0001\n'):
            with self.subTest(contents=contents):
                self.roster.write_text(contents)
                self.assertEqual(generation.read_students(self.roster, self.config.grades), ('9001', '0001'))

    def test_shared_roster_uses_named_code_column_and_preserves_order(self):
        with self.roster.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(('email', 'given_name', 'student_code', 'family_name'))
            writer.writerows([
                ('first@example.org', 'Mārtiņš', '0001', 'Ozoliņš, Jr'),
                ('second@example.org', 'Second', '9001', 'Example'),
            ])
        students = generation.read_students(self.roster, self.config.grades)
        self.assertEqual(students, ('0001', '9001'))
        self.assertEqual(students, tuple(contacts.read_contacts(self.roster)))

    def test_shared_and_legacy_rosters_produce_identical_worksheet_plans(self):
        legacy = generation.read_students(self.roster, self.config.grades)
        with self.roster.open('w', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(contacts.COLUMNS)
            writer.writerows((code, 'PrivateFamily', 'PrivateGiven', f'student{code}@example.org') for code in legacy)
        shared = generation.read_students(self.roster, self.config.grades)
        batches = generation.plan_batches(self.config, shared)
        self.assertEqual(batches, generation.plan_batches(self.config, legacy))
        generation.write_batch_inputs(batches[0], self.directory)
        for path in (self.directory / 'worksheets.tex', self.directory / 'manifest.csv'):
            text = path.read_text()
            self.assertNotIn('PrivateFamily', text)
            self.assertNotIn('PrivateGiven', text)
            self.assertNotIn('@example.org', text)

    def test_printing_allows_incomplete_contact_details(self):
        self.roster.write_text('student_code,family_name,given_name,email\n'
                               '0001,,,\n9001,Example,Student,not-an-email\n')
        self.assertEqual(generation.read_students(self.roster, self.config.grades), ('0001', '9001'))
        with self.assertRaises(CsvValidationError):
            contacts.read_contacts(self.roster)
        output = self.directory / 'not created'
        result = run_generate('--config', self.config_path, '--students', self.roster,
                              '--output-dir', output, '--plan-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(output.exists())

    def test_invalid_codes_in_shared_roster_block_generation(self):
        self.roster.write_text('student_code,family_name,given_name,email\n'
                               '9001,Example,Student,a@example.org\n'
                               '9001,Duplicate,Student,b@example.org\n'
                               '8888,Reserved,Student,c@example.org\n'
                               '????,Unknown,Student,d@example.org\n'
                               '5746,WrongGrade,Student,e@example.org\n')
        output = self.directory / 'not created'
        result = run_generate('--config', self.config_path, '--students', self.roster, '--output-dir', output)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn('Traceback', result.stderr)
        for row in range(3, 7):
            self.assertIn(f'row {row}', result.stderr)
        self.assertFalse(output.exists())

    def test_shared_roster_requires_the_contact_header_and_consistent_rows(self):
        for content in (
            'code,family_name,given_name,email\n0001,A,B,a@example.org\n',
            'student_code,student_code,given_name,email\n0001,A,B,a@example.org\n',
            'student_code,family_name,given_name,email\n0001,too,few\n',
            'student_code,family_name,given_name,email\n"unfinished',
            'student_code,family_name,given_name,email\n',
        ):
            with self.subTest(content=content):
                self.roster.write_text(content)
                with self.assertRaises(generation.GenerationError):
                    generation.read_students(self.roster, self.config.grades)

    def test_invalid_rosters_are_rejected_with_row_numbers(self):
        self.roster.write_text('student_code\n9001\n9001\n8888\n123\n1?34\n9002,extra\n5746\n')
        with self.assertRaises(generation.GenerationError) as caught:
            generation.read_students(self.roster, self.config.grades)
        for row in range(3, 9):
            self.assertIn(f'row {row}', str(caught.exception))
        self.roster.write_text('student_code\n')
        with self.assertRaisesRegex(generation.GenerationError, 'no codes'):
            generation.read_students(self.roster, self.config.grades)

    def test_invalid_event_settings_are_rejected(self):
        changes = [
            ('grades = [9, 10, 11, 12]', 'grades = [9, 9]'),
            ('grades = [9, 10, 11, 12]', 'grades = [true, 10]'),
            ('grades = [9, 10, 11, 12]', 'grades = [2, 9]'),
            ('"2" = "ABC"', '"2" = "ABD"'),
            ('"2" = "ABC"', '"3" = "ABC"'),
            ('E = 1', 'E = -1'),
            ('E = 1', 'E = true'),
            ('E = 1', 'F = 1'),
            ('graph_supplements."9"', 'graph_supplements."8"'),
            ('[spares.graph]', '[spares.other]'),
            ('[graph_supplements."9"]', '[graph_supplments."9"]'),
        ]
        for before, after in changes:
            with self.subTest(change=after):
                self.config_path.write_text(CONFIG.replace(before, after))
                with self.assertRaises(generation.GenerationError):
                    generation.load_config(self.config_path)
        self.config_path.write_text('grades = [')
        with self.assertRaisesRegex(generation.GenerationError, 'event.toml'):
            generation.load_config(self.config_path)

    def test_preview_writes_nothing_and_needs_no_latex(self):
        output = self.directory / 'not created'
        with patch.object(generation, 'generate_batches') as compile_batches:
            generation.run_generation(self.config_path, self.roster, output, plan_only=True)
            compile_batches.assert_not_called()
        self.assertFalse(output.exists())
        result = run_generate('--config', self.config_path, '--students', self.roster,
                              '--session', '2', '--output-dir', output, '--plan-only', cwd='/tmp')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('session-2/', result.stderr)
        self.assertNotIn('session-1/', result.stderr)
        self.assertIn('Total:', result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertFalse(output.exists())

    def test_cli_rejects_invalid_inputs_before_creating_outputs(self):
        output = self.directory / 'not created'
        self.roster.write_text('8888\n')
        result = run_generate('--config', self.config_path, '--students', self.roster, '--output-dir', output)
        self.assertEqual(result.returncode, 1)
        self.assertIn('reserved student code', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertFalse(output.exists())
        result = run_generate('--config', self.config_path, '--students', self.roster, '--spares')
        self.assertEqual(result.returncode, 2)

    def test_manifest_lists_physical_sheets_and_adjacent_page_pairs(self):
        batch = generation.plan_batches(self.config, ('0001',), session=2)[0]
        generation.write_batch_inputs(batch, self.directory)
        with (self.directory / 'manifest.csv').open(newline='') as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([row['student_code'] for row in rows], ['0001'] * 5)
        self.assertEqual([(row['front_page'], row['back_page']) for row in rows],
                         [('1', '2'), ('3', '4'), ('5', '6'), ('7', '8'), ('9', '10')])
        self.assertEqual([row['front'] for row in rows], ['regular', 'regular', 'graph', 'graph', 'regular'])
        self.assertEqual([row['copy'] for row in rows if row['front'] == 'graph'], ['1', '2'])

    def test_empty_selection_is_rejected(self):
        empty = generation.EventConfig(self.config.grades, self.config.sessions, {}, {}, {})
        with self.assertRaisesRegex(generation.GenerationError, 'No worksheets'):
            generation.plan_batches(empty, spares=True)

    def test_overwrite_and_compile_failure_preserve_previous_outputs(self):
        batches = generation.plan_batches(self.config, ('9001',))
        output = self.directory / 'output'
        old = output / batches[0].relative_pdf
        old.parent.mkdir(parents=True)
        old.write_bytes(b'previous PDF')
        old_manifest = old.with_suffix('.csv')
        old_manifest.write_bytes(b'previous manifest')
        with self.assertRaisesRegex(generation.GenerationError, '--overwrite'):
            generation.generate_batches(batches, output)
        calls = []

        def fail_second_batch(batch, directory):
            calls.append(batch)
            if len(calls) == 2:
                raise generation.GenerationError('simulated compile failure')
            pdf = directory / 'answer_sheet.pdf'
            pdf.write_bytes(b'new PDF')
            return pdf

        with patch.object(generation.shutil, 'which', return_value='/bin/lualatex'):
            with patch.object(generation, 'compile_batch', side_effect=fail_second_batch):
                with self.assertRaisesRegex(generation.GenerationError, 'simulated compile failure'):
                    generation.generate_batches(batches, output, overwrite=True)
        self.assertEqual(old.read_bytes(), b'previous PDF')
        self.assertEqual(old_manifest.read_bytes(), b'previous manifest')
        self.assertFalse((output / batches[1].relative_pdf).exists())
        self.assertEqual(list(output.glob('.generate-*')), [])


@unittest.skipUnless(all(shutil.which(tool) for tool in ('lualatex', 'pdftoppm', 'pdfinfo')),
                     'Worksheet integration tests need LuaLaTeX and Poppler')
class RenderedWorksheetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='vfo generated sheets ')
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.directory = Path(cls.temporary.name)
        config_path = cls.directory / 'event.toml'
        config_path.write_text(CONFIG)
        config = generation.load_config(config_path)
        cls.batches = generation.plan_batches(config, ('9001', '0001'))
        cls.batches += generation.plan_batches(config, spares=True)
        roster = cls.directory / 'students.csv'
        roster.write_text('student_code,family_name,given_name,email\n'
                          '9001,Example,Nine,nine@example.org\n'
                          '0001,Example,Ten,ten@example.org\n')
        output = cls.directory / 'output'
        for mode in (('--students', roster), ('--spares',)):
            result = run_generate('--config', config_path, *mode, '--output-dir', output, cwd='/tmp')
            if result.returncode:
                raise AssertionError(result.stderr)
            if result.stdout:
                raise AssertionError('Generation diagnostics must be on stderr')
        cls.outputs = [output / batch.relative_pdf for batch in cls.batches]

    def test_all_pdf_pages_match_planned_pairs_and_detect_correctly(self):
        densities = {'regular': [], 'graph': []}
        for batch, pdf in zip(self.batches, self.outputs):
            with self.subTest(pdf=pdf.name, session=batch.session):
                info = subprocess.run(['pdfinfo', str(pdf)], capture_output=True, text=True, check=True).stdout
                count = int(re.search(r'^Pages:\s+(\d+)', info, re.MULTILINE)[1])
                self.assertEqual(count, batch.pages)
                raster_dir = self.directory / f'render-{batch.session}-{pdf.stem}'
                raster_dir.mkdir()
                subprocess.run(['pdftoppm', '-r', '300', '-png', str(pdf), str(raster_dir / 'page')],
                               capture_output=True, check=True)
                pages = sorted(raster_dir.glob('page-*.png'))
                self.assertEqual(len(pages), batch.pages)
                for index, image_path in enumerate(pages):
                    sheet = batch.worksheets[index // 2]
                    image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
                    markers = detection.find_markers(image)
                    self.assertEqual(len(markers), 3)
                    self.assertTrue(np.allclose(markers[markers[:, 2].argsort(), :2],
                                                detection.SheetConfig.markers, atol=3))
                    with patch.object(detection.LOGGER, 'warning'):
                        result = detection.detect_scan(image_path)
                    self.assertEqual(result.student_id, '????' if sheet.student_code == '8888' else sheet.student_code)
                    self.assertEqual(result.problem, sheet.problem)
                    self.assertEqual(result.rotation, '')
                    self.assertEqual(detection.get_barcode(image), sheet.student_code + sheet.problem)
                    paper = sheet.front if index % 2 == 0 else sheet.back
                    densities[paper].append(np.mean(image[600:1100, 600:1100] < 230))
                with pdf.with_suffix('.csv').open(newline='') as stream:
                    manifest = list(csv.DictReader(stream))
                self.assertEqual(len(manifest), len(batch.worksheets))
        self.assertGreater(min(densities['graph']), 1.5 * max(densities['regular']))


if __name__ == '__main__':
    unittest.main()
