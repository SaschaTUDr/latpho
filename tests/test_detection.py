"""Regression checks using the sample scans and temporary input directories."""

import csv
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from scripts import detection


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / 'samples'
# Expected metadata; samples 001-007 were captured before refactoring.
EXPECTED = {
    '001.jpg': ('5746', 'A', ''),
    '002.jpg': ('2193', 'A', ''),
    '003.jpg': ('1234', 'G', ''),
    '004.jpg': ('9801', 'D', 'south'),
    '005.jpg': ('9801', 'D', 'south'),
    '006.jpg': ('9254', 'E', ''),
    '007.jpg': ('0549', 'D', ''),
    '008.jpg': ('????', 'A', ''),
}


class DetectionTests(unittest.TestCase):
    def test_sample_metadata(self):
        for name, expected in EXPECTED.items():
            with self.subTest(scan=name):
                result = detection.detect_scan(SAMPLES / name)
                self.assertEqual(result.image_path, SAMPLES / name)
                self.assertEqual(
                    (result.student_id, result.problem, result.rotation), expected,
                )

    def test_upside_down_scans_preserve_metadata_and_reverse_rotation(self):
        for name, (student_id, problem, rotation) in EXPECTED.items():
            with self.subTest(scan=name):
                image = detection.load_scan(SAMPLES / name)
                rotated = cv2.rotate(image, cv2.ROTATE_180)
                with patch.object(detection, 'load_scan', return_value=rotated):
                    result = detection.detect_scan(SAMPLES / name)
                self.assertEqual(result.student_id, student_id)
                self.assertEqual(result.problem, problem)
                self.assertEqual(result.rotation, '' if rotation else 'south')

    def test_unreliable_digit_preserves_reliable_neighbors(self):
        image = detection.load_scan(SAMPLES / '003.jpg')
        image, _ = detection.align_image(image, detection.find_markers(image))
        x, y, width, height = detection.SheetConfig.id_roi
        image[y:y + height, x + width:x + 2 * width] = 255
        with self.assertLogs(detection.LOGGER, level='WARNING'):
            self.assertEqual(detection.get_id(image), '1?34')

    def test_missing_or_ambiguous_barcode_falls_back_to_digits(self):
        for codes in ([], [object(), object()]):
            with self.subTest(barcode_count=len(codes)):
                with patch.object(detection.pyzbar, 'decode', return_value=codes):
                    result = detection.detect_scan(SAMPLES / '003.jpg')
                self.assertEqual(
                    (result.student_id, result.problem, result.rotation),
                    ('1234', 'Z', ''),
                )

    def test_scan_without_markers_is_rejected(self):
        image = np.full((3508, 2480), 255, dtype=np.uint8)
        with patch.object(detection, 'load_scan', return_value=image):
            with self.assertRaises(detection.MarkersError):
                detection.detect_scan('blank.jpg')

    def test_landscape_scan_is_rejected(self):
        image = np.full((100, 200), 255, dtype=np.uint8)
        with patch.object(detection, 'load_scan', return_value=image):
            with self.assertRaises(detection.OrientationError):
                detection.detect_scan('landscape.jpg')


class CommandLineTests(unittest.TestCase):
    def run_command(self, *args, cwd=None):
        env = dict(os.environ)
        env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env['PATH']
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        command = [sys.executable, '-B', str(ROOT / 'scripts/detection.py')]
        return subprocess.run(
            [*command, *map(str, args)], cwd=cwd, env=env,
            capture_output=True, text=True, check=False,
        )

    def test_csv_quotes_filename_and_preserves_leading_zero(self):
        with tempfile.TemporaryDirectory(prefix='vfo scans ') as directory:
            path = Path(directory) / 'scan, with spaces.jpg'
            path.symlink_to(SAMPLES / '007.jpg')
            result = self.run_command(path, cwd=directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                list(csv.reader(io.StringIO(result.stdout))),
                [[str(path), '0549', 'D', '']],
            )

    def test_batch_continues_after_failure_from_another_directory(self):
        with tempfile.TemporaryDirectory(prefix='vfo batch ') as directory:
            scans = Path(directory) / 'scans with spaces'
            scans.mkdir()
            (scans / 'a-good.jpg').symlink_to(SAMPLES / '003.jpg')
            (scans / 'b-bad.jpg').write_text('not an image')
            (scans / 'c-good.jpg').symlink_to(SAMPLES / '007.jpg')
            for name in ('ignored.JPG', 'ignored.jpeg', 'ignored.png'):
                (scans / name).write_text('not selected')
            (scans / 'folder.jpg').mkdir()
            (scans / 'folder.jpg/nested.jpg').symlink_to(SAMPLES / '003.jpg')

            result = self.run_command(scans.name, cwd=scans.parent)
            self.assertEqual(result.returncode, 1)
            self.assertIn('b-bad.jpg', result.stderr)
            self.assertIn('(EE)', result.stderr)
            self.assertIn('Job finished', result.stderr)
            self.assertNotIn('Traceback', result.stderr)
            rows = list(csv.reader(io.StringIO(result.stdout)))
            self.assertEqual(rows, [
                [str(scans / 'a-good.jpg'), '1234', 'G', ''],
                [str(scans / 'c-good.jpg'), '0549', 'D', ''],
            ])

    def test_nested_jpegs_do_not_make_a_directory_nonempty(self):
        with tempfile.TemporaryDirectory() as directory:
            nested = Path(directory) / 'nested'
            nested.mkdir()
            (nested / 'scan.jpg').symlink_to(SAMPLES / '003.jpg')
            result = self.run_command(directory)
            self.assertEqual(result.returncode, 3)
            self.assertEqual(result.stdout, '')
            self.assertIn('No .jpg files', result.stderr)

    def test_invalid_single_inputs_produce_diagnostics_without_csv(self):
        with tempfile.TemporaryDirectory() as directory:
            unreadable = Path(directory) / 'unreadable.jpg'
            unreadable.write_text('not an image')
            for path in (unreadable, Path(directory) / 'missing.jpg'):
                with self.subTest(path=path):
                    result = self.run_command(path)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stdout, '')
                    self.assertIn('(EE)', result.stderr)
                    self.assertNotIn('Traceback', result.stderr)

    def test_usage_errors_produce_no_csv(self):
        for args in ((), ('one', 'two')):
            with self.subTest(args=args):
                result = self.run_command(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, '')
                self.assertIn('usage:', result.stderr)


if __name__ == '__main__':
    unittest.main()
