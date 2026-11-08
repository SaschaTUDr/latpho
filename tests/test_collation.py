"""CSV validation, PDF contents, and the detection/review/collation workflow."""

import csv
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from scripts import collation
from scripts.scan_csv import CsvValidationError, ScanRecord, read_csv, write_csv
from scripts.student_pdfs import read_manifest


ROOT = Path(__file__).resolve().parents[1]
PDF_TOOLS = ('img2pdf', 'pdftk', 'pdftoppm')
HAVE_PDF_TOOLS = all(shutil.which(tool) for tool in PDF_TOOLS)


def run_script(script, *arguments, cwd=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env['PATH']
    return subprocess.run(
        [sys.executable, '-B', str(ROOT / 'scripts' / script), *map(str, arguments)],
        cwd=cwd, env=env, capture_output=True, text=True, check=False,
    )


class CsvTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='vfo csv ')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.csv_path = self.directory / 'review.csv'
        self.image = self.directory / 'scan, one.jpg'
        self.image.touch()

    def save_rows(self, rows):
        with self.csv_path.open('w', encoding='utf-8-sig', newline='') as stream:
            csv.writer(stream).writerows(rows)

    def test_bom_relative_paths_and_leading_zeros(self):
        self.save_rows([[self.image.name, '0549', 'D', 'south']])
        records = read_csv(self.csv_path)
        self.assertEqual(records[0], ScanRecord(self.image, '0549', 'D', 'south'))
        result = run_script('pipeline.py', 'validate', self.csv_path, cwd='/tmp')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertIn('1 scans', result.stderr)

    def test_all_invalid_rows_are_reported_before_any_output(self):
        self.save_rows([
            [str(self.image), '????', 'Z', 'east'],
            [str(self.image), '549', 'A', ''],
            [str(self.image), '8888', 'A', ''],
            [str(self.image), '9001', '../escape', ''],
            ['missing.jpg', '9001', 'A', ''],
            ['too', 'few', 'fields'],
            ['', '9001', 'A', ''],
        ])
        with self.assertRaises(CsvValidationError) as caught:
            read_csv(self.csv_path)
        message = str(caught.exception)
        for row in range(1, 8):
            self.assertIn(f'row {row}', message)
        self.assertIn('unresolved student code', message)
        self.assertIn('unresolved problem code Z', message)
        destination = self.directory / 'output'
        for grouping in ('problems', 'students'):
            with self.subTest(grouping=grouping):
                result = run_script(
                    'pipeline.py', 'collate', self.csv_path, '--by', grouping,
                    '--output-dir', destination,
                )
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertNotIn('Traceback', result.stderr)
                self.assertFalse(destination.exists())

    def test_empty_and_malformed_csv(self):
        for contents in ('', '\n', 'a,b,c\n', '"unterminated'):
            with self.subTest(contents=contents):
                self.csv_path.write_text(contents)
                result = run_script('pipeline.py', 'validate', self.csv_path)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertIn('(EE)', result.stderr)
                self.assertNotIn('Traceback', result.stderr)

    def test_csv_writer_quotes_fields_and_preserves_code(self):
        stream = io.StringIO(newline='')
        write_csv(stream, [ScanRecord(self.image, '0549', 'A', '')])
        self.assertEqual(
            list(csv.reader(io.StringIO(stream.getvalue()))),
            [[str(self.image), '0549', 'A', '']],
        )

    def test_grade_mapping(self):
        for code, grade in (('0549', 10), ('1234', 11), ('2193', 12), ('9001', 9), ('5746', 5)):
            with self.subTest(code=code):
                self.assertEqual(collation.student_grade(code), grade)


@unittest.skipUnless(HAVE_PDF_TOOLS, 'PDF integration tests need img2pdf, pdftk, and pdftoppm')
class PdfTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='vfo pdf ')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.csv_path = self.directory / 'review.csv'
        self.colors = {
            'a': ((255, 0, 0), (0, 0, 255)),
            'b': ((0, 255, 0), (255, 255, 0)),
            'c': ((255, 0, 255), (0, 255, 255)),
        }
        self.images = {}
        for name, (top, bottom) in self.colors.items():
            folder = self.directory / name
            folder.mkdir()
            image_path = folder / 'same, scan.png'
            image = Image.new('RGB', (80, 120), top)
            ImageDraw.Draw(image).rectangle((0, 60, 79, 119), fill=bottom)
            image.save(image_path, dpi=(72, 72))
            self.images[name] = image_path
        self.records = [
            ScanRecord(self.images['b'], '9002', 'B', 'south'),
            ScanRecord(self.images['a'], '9001', 'B', ''),
            ScanRecord(self.images['c'], '9001', 'A', ''),
            ScanRecord(self.images['a'], '0549', 'A', 'south'),
            ScanRecord(self.images['c'], '9001', 'B', ''),
        ]
        self.save_records(self.records)

    def save_records(self, records):
        with self.csv_path.open('w', encoding='utf-8', newline='') as stream:
            write_csv(stream, records)

    def assert_pdf_pages(self, path, expected):
        # Rendering checks page order and visible rotation, not just PDF metadata.
        with tempfile.TemporaryDirectory(dir=self.directory) as directory:
            prefix = Path(directory) / 'page'
            result = subprocess.run(
                ['pdftoppm', '-r', '72', '-png', str(path), str(prefix)],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            pages = sorted(Path(directory).glob('page-*.png'))
            self.assertEqual(len(pages), len(expected))
            for page, (name, rotated) in zip(pages, expected):
                with self.subTest(pdf=path.name, page=page.name):
                    with Image.open(page) as image:
                        image = image.convert('RGB')
                        actual = (
                            image.getpixel((image.width // 2, image.height // 4)),
                            image.getpixel((image.width // 2, 3 * image.height // 4)),
                        )
                    colors = self.colors[name]
                    self.assertEqual(actual, colors[::-1] if rotated else colors)

    def test_both_groupings_preserve_names_order_and_orientation(self):
        expected = {
            'problems': {
                '9-A.pdf': [('c', False)],
                '9-B.pdf': [('a', False), ('c', False), ('b', True)],
                '10-A.pdf': [('a', True)],
            },
            'students': {
                '0549-A.pdf': [('a', True)],
                '9001-AB.pdf': [('a', False), ('c', False), ('c', False)],
                '9002-B.pdf': [('b', True)],
            },
        }
        original_cwd = Path.cwd()
        for grouping, groups in expected.items():
            outputs = collation.collate_csv(self.csv_path, grouping, self.directory / 'output')
            self.assertEqual(Path.cwd(), original_cwd)
            self.assertEqual({path.name for path in outputs}, set(groups))
            for path in outputs:
                self.assert_pdf_pages(path, groups[path.name])

    def test_pipeline_defaults_to_output_beside_first_scan(self):
        for grouping, count in (('problems', 3), ('students', 3)):
            result = run_script('pipeline.py', 'collate', self.csv_path, '--by', grouping, cwd='/tmp')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, '')
            # The default output remains beside the first image in the CSV.
            outputs = list((self.images['b'].parent / grouping).glob('*.pdf'))
            self.assertEqual(len(outputs), count)

    def test_student_manifest_lists_only_the_latest_successful_batch(self):
        output = self.directory / 'output'
        previous = collation.collate_csv(self.csv_path, 'students', output)
        manifest = output / 'students/manifest.csv'
        self.assertEqual({record.student_code for record in read_manifest(manifest)}, {'0549', '9001', '9002'})
        self.save_records([ScanRecord(self.images['a'], '9001', 'A', '')])
        latest = collation.collate_csv(self.csv_path, 'students', output)
        self.assertEqual([record.pdf_path for record in read_manifest(manifest)], latest)
        self.assertTrue(all(path.is_file() for path in previous))

    def test_failed_student_collation_invalidates_manifest_and_preserves_pdf(self):
        output = self.directory / 'output'
        self.save_records([ScanRecord(self.images['a'], '9001', 'A', '')])
        previous, = collation.collate_csv(self.csv_path, 'students', output)
        contents = previous.read_bytes()
        manifest = output / 'students/manifest.csv'
        self.assertTrue(manifest.is_file())
        broken = self.directory / 'broken.png'
        broken.write_bytes(b'not an image')
        self.save_records([ScanRecord(broken, '9001', 'A', '')])
        result = run_script('pipeline.py', 'collate', self.csv_path, '--by', 'students', '--output-dir', output)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(manifest.exists())
        self.assertEqual(previous.read_bytes(), contents)

    def test_failed_conversion_preserves_existing_pdf(self):
        destination = self.directory / 'output/problems'
        destination.mkdir(parents=True)
        existing = destination / '9-A.pdf'
        self.save_records([ScanRecord(self.images['a'], '9001', 'A', '')])
        collation.collate_csv(self.csv_path, 'problems', destination.parent)
        previous = existing.read_bytes()
        broken_image = self.directory / 'broken.png'
        broken_image.write_bytes(b'not an image')
        self.save_records([ScanRecord(broken_image, '9001', 'A', '')])
        result = run_script('pipeline.py', 'collate', self.csv_path, '--by', 'problems', '--output-dir', destination.parent)
        self.assertEqual(result.returncode, 1)
        self.assertIn('img2pdf failed', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(existing.read_bytes(), previous)
        self.assertEqual(list(destination.glob('.collate-*')), [])

    def test_failed_rotation_preserves_existing_pdf(self):
        self.save_records([ScanRecord(self.images['a'], '9001', 'A', '')])
        output = self.directory / 'output'
        existing, = collation.collate_csv(self.csv_path, 'problems', output)
        previous = existing.read_bytes()
        self.save_records([ScanRecord(self.images['a'], '9001', 'A', 'south')])
        fake_bin = self.directory / 'bin'
        fake_bin.mkdir()
        pdftk = fake_bin / 'pdftk'
        pdftk.write_text('#!/bin/sh\necho "simulated rotation failure" >&2\nexit 7\n')
        pdftk.chmod(0o755)
        with patch.dict(os.environ, PATH=str(fake_bin) + os.pathsep + os.environ['PATH']):
            with self.assertRaisesRegex(collation.PdfGenerationError, 'exit status 7'):
                collation.collate_csv(self.csv_path, 'problems', output)
        self.assertEqual(existing.read_bytes(), previous)
        self.assertEqual(list(existing.parent.glob('.collate-*')), [])

    def test_detect_edit_validate_then_collate_both_ways(self):
        sample = ROOT / 'samples/008.jpg'
        result = run_script('pipeline.py', 'detect', sample, '--csv', self.csv_path, '--overwrite')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        with self.csv_path.open(newline='') as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(rows, [[str(sample), '????', 'A', '']])
        invalid = run_script('pipeline.py', 'validate', self.csv_path)
        self.assertEqual(invalid.returncode, 1)
        self.assertIn('row 1', invalid.stderr)
        self.assertIn('unresolved student code', invalid.stderr)

        # Simulate the user's correction in a text editor or spreadsheet.
        rows[0][1] = '9001'
        with self.csv_path.open('w', newline='') as stream:
            csv.writer(stream).writerows(rows)
        corrected_csv = self.csv_path.read_bytes()
        valid = run_script('pipeline.py', 'validate', self.csv_path)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        for grouping, filename in (('problems', '9-A.pdf'), ('students', '9001-A.pdf')):
            result = run_script('pipeline.py', 'collate', self.csv_path, '--by', grouping, '--output-dir', self.directory / 'output')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((self.directory / 'output' / grouping / filename).is_file())
        self.assertEqual(self.csv_path.read_bytes(), corrected_csv)
        rerun = run_script('pipeline.py', 'detect', sample, '--csv', self.csv_path)
        self.assertEqual(rerun.returncode, 1)
        self.assertIn('--overwrite', rerun.stderr)
        self.assertEqual(self.csv_path.read_bytes(), corrected_csv)


class PipelineDetectionTests(unittest.TestCase):
    def test_failed_batch_saves_partial_csv_and_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            scans = Path(directory) / 'scans'
            scans.mkdir()
            (scans / 'a-good.jpg').symlink_to(ROOT / 'samples/003.jpg')
            (scans / 'b-bad.jpg').write_text('not an image')
            metadata = Path(directory) / 'review.csv'
            result = run_script('pipeline.py', 'detect', scans, '--csv', metadata)
            self.assertEqual(result.returncode, 1)
            self.assertIn('successful scans only', result.stderr)
            self.assertEqual(len(read_csv(metadata)), 1)
            self.assertEqual(read_csv(metadata)[0].student_id, '1234')

    def test_no_successful_scans_preserves_existing_csv(self):
        with tempfile.TemporaryDirectory() as directory:
            metadata = Path(directory) / 'review.csv'
            metadata.write_text('manual corrections')
            result = run_script('pipeline.py', 'detect', Path(directory) / 'missing.jpg', '--csv', metadata, '--overwrite')
            self.assertEqual(result.returncode, 1)
            self.assertEqual(metadata.read_text(), 'manual corrections')
            self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
