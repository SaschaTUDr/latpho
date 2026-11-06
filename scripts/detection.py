#!/usr/bin/env python
"""Extract scan metadata and write single-file or batch results as CSV."""

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime
import logging
from pathlib import Path
import sys

import cv2
import numpy as np
import pyzbar.pyzbar as pyzbar


LOGGER = logging.getLogger(__name__)
BLANK_STUDENT_ID = '8888'
UNKNOWN_PROBLEM = 'Z'


class SheetConfig:
    """Calibration for the sheet template; lengths are pixels at 300 dpi."""

    marker_zones_x = (0., 0.16, 0.84, 1.)
    marker_zones_y = (0., 0.08, 0.92, 1.)

    # All the following values are in px at 300 dpi
    # ROI are in format (x, y, w, h)
    paper_size = (2480, 3508)
    marker_size = 59
    markers = np.array([
        [208, 167],
        [2274, 167],
        [208, 3355]
    ], dtype=np.float32)
    id_roi = (1265, 132, 56, 69)

    # Seven-segment digit polygons, converted from mm to pixels
    segments = (np.array([
        [ # a
            [1.47726, 0.37016],
            [1.91148, 0.00000],
            [3.66262, 0.00000],
            [3.98295, 0.37016],
            [3.54872, 0.74744],
            [1.80471, 0.74744]
        ],
        [ # b
            [4.02566, 0.42711],
            [4.34599, 0.79727],
            [4.11108, 2.48434],
            [3.68397, 2.86161],
            [3.36364, 2.48434],
            [3.59143, 0.79727]
        ],
        [ # c
            [3.66974, 2.96839],
            [3.99007, 3.34567],
            [3.75516, 5.02562],
            [3.32093, 5.40289],
            [3.00060, 5.02562],
            [3.23551, 3.34567]
        ],
        [ # d
            [1.19252, 5.08256],
            [2.94366, 5.08256],
            [3.26399, 5.45984],
            [2.83688, 5.83000],
            [1.09287, 5.83000],
            [0.76542, 5.45984]
        ],
        [ # e
            [1.06439, 2.96839],
            [1.38472, 3.34567],
            [1.14981, 5.02562],
            [0.72271, 5.40289],
            [0.40238, 5.02562],
            [0.63729, 3.34567]
        ],
        [ # f
            [1.42031, 0.42711],
            [1.74064, 0.79727],
            [1.50573, 2.48434],
            [1.07863, 2.86161],
            [0.75830, 2.48434],
            [0.99321, 0.79727]
        ],
        [ # g
            [1.54844, 2.54128],
            [3.29958, 2.54128],
            [3.61991, 2.91144],
            [3.19280, 3.29584],
            [1.43455, 3.29584],
            [1.11422, 2.91144]
        ]
    ], dtype=np.float32) / 25.4 * 300).round().astype(np.int32)

    # Segments enabled for digits 0-9
    digits = np.array([
        [1, 1, 1, 1, 1, 1, 0],
        [0, 1, 1, 0, 0, 0, 0],
        [1, 1, 0, 1, 1, 0, 1],
        [1, 1, 1, 1, 0, 0, 1],
        [0, 1, 1, 0, 0, 1, 1],
        [1, 0, 1, 1, 0, 1, 1],
        [1, 0, 1, 1, 1, 1, 1],
        [1, 1, 1, 0, 0, 0, 0],
        [1, 1, 1, 1, 1, 1, 1],
        [1, 1, 1, 1, 0, 1, 1]
    ], dtype=np.float32)


@dataclass(frozen=True)
class DetectionResult:
    image_path: Path
    student_id: str
    problem: str
    rotation: str


class DetectionError(Exception):
    """A scan cannot be loaded or aligned for metadata extraction."""


class ImageReadError(DetectionError):
    pass


class OrientationError(DetectionError):
    pass


class MarkersError(DetectionError):
    pass


class BarcodeError(DetectionError):
    pass


def get_zone(
    contour: np.ndarray,
    zones: list[tuple[float, float, float, float]],
) -> int:
    """Return the corner zone containing every point of a potential marker."""
    for index, (xmin, xmax, ymin, ymax) in enumerate(zones):
        if all(xmin < point[0, 0] < xmax and ymin < point[0, 1] < ymax
               for point in contour):
            return index
    return -1


def find_markers(img: np.ndarray) -> np.ndarray:
    """Locate fiducial markers as rows of (x, y, corner zone)."""
    height, width = img.shape
    if height < width:
        raise OrientationError('Portrait orientation expected, but width > height')
    min_marker_area = (
        0.8 * SheetConfig.marker_size * width / SheetConfig.paper_size[0]
    ) ** 2

    _, img = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    kernel = np.ones((5, 5), dtype=np.uint8)
    img = cv2.morphologyEx(img, cv2.MORPH_OPEN, kernel)

    contours, _ = cv2.findContours(img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    left = SheetConfig.marker_zones_x[1] * width
    right = SheetConfig.marker_zones_x[2] * width
    top = SheetConfig.marker_zones_y[1] * height
    bottom = SheetConfig.marker_zones_y[2] * height
    marker_zones = [
        (0, left, 0, top),
        (right, width, 0, top),
        (0, left, bottom, height),
        (right, width, bottom, height),
    ]
    markers = []

    for contour in contours:
        contour_len = cv2.arcLength(contour, True)
        contour = cv2.approxPolyDP(contour, 0.03 * contour_len, True)
        if len(contour) != 4:
            continue
        zone = get_zone(contour, marker_zones)
        if zone < 0 or cv2.contourArea(contour) < min_marker_area:
            continue
        moments = cv2.moments(contour)
        cx = moments['m10'] / moments['m00']
        cy = moments['m01'] / moments['m00']
        markers.append([cx, cy, zone])

    return np.array(markers, dtype=np.float32).reshape(-1, 3)


def align_image(img: np.ndarray, markers: np.ndarray) -> tuple[np.ndarray, str]:
    """Align the scan to the template and return its pdftk rotation."""
    if len(markers) != 3:
        zones = ', '.join(str(int(marker[2])) for marker in markers)
        raise MarkersError(f'Expected 3 markers, got {len(markers)} in zones {zones}')

    rotation = ''
    order = markers[:, 2].argsort()
    if np.min(markers[:, 2]) >= 0.5:
        order = order[::-1]
        rotation = 'south'
    markers = markers[order, :2]

    transform = cv2.getAffineTransform(markers, SheetConfig.markers)
    aligned = cv2.warpAffine(img, transform, SheetConfig.paper_size, borderValue=0)
    return aligned, rotation


def get_digit(roi: np.ndarray) -> int | None:
    """Read a seven-segment digit, or return None if unreliable."""
    fill = np.empty(len(SheetConfig.segments), dtype=np.float32)
    for index, segment in enumerate(SheetConfig.segments):
        mask = np.zeros(roi.shape, dtype=np.uint8)
        cv2.fillConvexPoly(mask, segment, 255)
        masked_roi = cv2.bitwise_and(roi, mask)
        area = cv2.contourArea(segment)
        fill[index] = np.sum(masked_roi / 255.) / area

    loss = np.sum((SheetConfig.digits - fill) ** 2, axis=1) / 7.
    if np.min(loss) > 1. / 7.:
        LOGGER.warning('Could not reliably read the digit')
        return None
    return int(np.argmin(loss))


def get_id(img: np.ndarray) -> str:
    """Read the four seven-segment digits in the student-code region."""
    x, y, width, height = SheetConfig.id_roi
    _, img = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    digits = [
        get_digit(img[y:y + height, x + n * width:x + (n + 1) * width])
        for n in range(4)
    ]
    return ''.join('?' if digit is None else str(digit) for digit in digits)


def get_barcode(img: np.ndarray) -> str:
    """Read the single Code39 barcode on an aligned sheet."""
    codes = pyzbar.decode(img, symbols=[pyzbar.ZBarSymbol.CODE39])
    if len(codes) != 1:
        raise BarcodeError(f'Expected one barcode, got {len(codes)}')
    return codes[0].data.decode().strip()


def load_scan(path: Path) -> np.ndarray:
    """Load and smooth a grayscale scan, rejecting unreadable images."""
    if not path.is_file():
        raise ImageReadError(f'File {path} does not exist or is not a regular file')
    img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ImageReadError(f'Cannot read image {path}')
    return cv2.GaussianBlur(img, (5, 5), 0)


def detect_scan(path: str | Path) -> DetectionResult:
    """Extract metadata without writing CSV or modifying the scan."""
    path = Path(path)
    img = load_scan(path)
    img, rotation = align_image(img, find_markers(img))

    try:
        barcode = get_barcode(img)
        student_id, problem = barcode[:-1], barcode[-1]
    except BarcodeError:
        student_id, problem = None, UNKNOWN_PROBLEM
        LOGGER.info('No unique barcode detected')

    if student_id == BLANK_STUDENT_ID:
        LOGGER.info('Barcode 8888 detected')
    if student_id is None or student_id == BLANK_STUDENT_ID:
        student_id = get_id(img)
    return DetectionResult(path, student_id, problem, rotation)


def find_scans(directory: Path) -> list[Path]:
    """List immediate lowercase .jpg files in deterministic filename order."""
    return sorted(
        path for path in directory.absolute().iterdir()
        if path.suffix == '.jpg' and path.is_file()
    )


def write_result(writer, result: DetectionResult) -> None:
    """Write the four-column CSV format consumed by the collation scripts."""
    writer.writerow((
        str(result.image_path), result.student_id, result.problem, result.rotation,
    ))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('PATH', type=Path, help='scanned image or directory of .jpg files')
    args = parser.parse_args(argv)

    is_batch = args.PATH.is_dir()
    try:
        if is_batch:
            paths = find_scans(args.PATH)
            if not paths:
                print(f'(EE) No .jpg files in {args.PATH}', file=sys.stderr)
                return 3
        elif args.PATH.is_file():
            paths = [args.PATH]
        else:
            raise ImageReadError(f'Path {args.PATH} does not exist or is not a regular file')
    except (DetectionError, OSError) as error:
        print(f'(EE) {error}', file=sys.stderr)
        return 1

    if is_batch:
        LOGGER.info('Job started at %s', datetime.now().astimezone().isoformat(timespec='seconds'))
    writer = csv.writer(sys.stdout, lineterminator='\n')
    failed = False
    for path in paths:
        if is_batch:
            LOGGER.info('Processing %s', path)
        try:
            result = detect_scan(path)
        except (DetectionError, OSError, cv2.error) as error:
            print(f'(EE) {path}: {error}', file=sys.stderr)
            failed = True
            continue
        write_result(writer, result)
    if is_batch:
        LOGGER.info('Job finished at %s', datetime.now().astimezone().isoformat(timespec='seconds'))
    return 1 if failed else 0


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='(II) %(message)s')
    sys.exit(main())
