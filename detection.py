#!/usr/bin/env python

import sys, os.path
import argparse
import cv2
import numpy as np

def is_within_zones(cx: float, cy: float, zones: list) -> bool:
    '''Checks whether the potential marker is within expected zone'''
    res = False

    for zone in zones:
        res = res or (zone['xmin'] < cx < zone['xmax'] and zone['ymin'] < cy < zone['ymax'])

    return res


def find_markers(img: np.array, dpi: int) -> list:
    '''Locates fiducial markers in the image'''
    # img = cv2.adaptiveThreshold(
    #     img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
    #     cv2.THRESH_BINARY_INV, 11, 2)
    _, img = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    height, width = img.shape
    if height < width:
        raise RuntimeError('TODO: Fix orientation')

    contours, _ = cv2.findContours(img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    marker_zones = [
        {'xmin': 0, 'xmax': 0.16 * width, 'ymin': 0, 'ymax': 0.08 * height},
        {'xmin': 0.84 * width, 'xmax': width, 'ymin': 0, 'ymax': 0.08 * height},
        {'xmin': 0, 'xmax': 0.16 * width, 'ymin': 0.92 * height, 'ymax': height},
        {'xmin': 0.84 * width, 'xmax': width, 'ymin': 0.92 * height, 'ymax': height}
    ]
    markers = []

    for contour in contours:
        area = cv2.contourArea(contour)

        # Diameter from 4 mm to 10 mm
        d_range = np.array([5.5, 8.5]) / 25.4 * dpi
        area_range = np.pi * d_range ** 2 / 4.
        if area_range[0] < area < area_range[1]:
            circularity = 4 * np.pi * area / cv2.arcLength(contour, True)**2

            if circularity > 0.7:
                mm = cv2.moments(contour)
                cx = mm['m10'] / mm['m00']
                cy = mm['m01'] / mm['m00']
                r = np.sqrt(area / np.pi)

                if is_within_zones(cx, cy, marker_zones):
                    markers.append({
                        'c': (cx, cy),
                        'r': r,
                        'area': area,
                        'circ': circularity
                    })

    return markers


def align_image(img: np.ndarray, markers: list) -> np.ndarray:
    '''Aligns the image to the template'''
    if len(markers) != 3:
        raise ValueError(f'Expected 3 markers, got {len(markers)}.')

    # A4 size at 300 dpi
    a4_size = (2480, 3508)

    # Reference positions of markers at 300 dpi
    ref_markers = np.array([
        [19.07, 14.09],
        [192.07, 14.09],
        [19.07, 285.09]
    ], dtype=np.float32) * 300 / 25.4

    # Actual positions of markers in the scanned image
    markers = sorted(markers, key=lambda m: m['area'], reverse=True)
    actual_markers = np.array([m['c'] for m in markers], dtype=np.float32)
    cross =\
        (actual_markers[1, 0] - actual_markers[0, 0]) *\
        (actual_markers[2, 1] - actual_markers[0, 1]) -\
        (actual_markers[1, 1] - actual_markers[0, 1]) *\
        (actual_markers[2, 0] - actual_markers[0, 0])

    # (top-left, top-right, bottom-left)
    # CAUTION: left-handed CS in use
    if cross < 0:
        actual_markers[[1, 2]] = actual_markers[[2, 1]]

    mm = cv2.getAffineTransform(actual_markers, ref_markers)
    dst = cv2.warpAffine(img, mm, a4_size, borderValue=255)
    return dst


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('FILE', help='scanned image')
    parser.add_argument('--dpi', help='resolution of the scan', type=int)
    args = parser.parse_args()

    if os.path.isfile(args.FILE):
        filename = args.FILE
    else:
        print(f'(EE) File {args.FILE} does not exist.')
        return 1
    dpi = args.dpi if args.dpi else 300
    print(f'Processing {filename} at {dpi} dpi.')

    img = cv2.imread(filename, cv2.IMREAD_GRAYSCALE)

    markers = find_markers(img, dpi)
    for marker in markers:
        print(f'o = {marker['circ']:.2f}, d = {2*marker['r']:.1f}')
    # aligned_img = align_image(img, markers)

    # cv2.imwrite('/tmp/out.png', aligned_img)
    # cv2.namedWindow('out', cv2.WINDOW_NORMAL)
    # cv2.imshow('out', aligned_img)
    # cv2.waitKey(0)

    return 0


if __name__ == '__main__':
    sys.exit(main())
