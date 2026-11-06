#!/usr/bin/env python

import argparse
import sys
import os
import os.path
import subprocess
import csv
import numpy as np
import cv2
import pyzbar.pyzbar as pyzbar

CONFIG = {
    # Marker zones as fractions of width or height

    'marker_zones_x': (0., 0.16, 0.84, 1.),
    'marker_zones_y': (0., 0.08, 0.92, 1.),

    # All lengths are in pixels at 300 dpi
    # ROI are in format (x, y, w, h)

    'paper_size': (2480, 3508),
    'marker_size': 59,
    'markers': np.array([
        [208, 167],
        [2274, 167],
        [208, 3355]
    ], dtype=np.float32),
    'id_roi': (1265, 132, 56, 69),
    'barcode_roi': (650, 3260, 1181, 189),

    # Segments of 7-segment digits

    'segments': (np.array([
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
    ], dtype=np.float32) / 25.4 * 300).round().astype(np.int32),

    # Active segments for digits 0-9

    'digits': np.array([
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
    ], dtype=np.float32),
}


class MetadataExtractor:
    '''Extractor of metadata from a scan'''

    def __init__(self, filename):
        self.filename = filename
        self.img = cv2.imread(filename, cv2.IMREAD_GRAYSCALE)
        self.img = cv2.GaussianBlur(self.img, (5,5), 0)
        if self.img.shape[0] < self.img.shape[1]:
            self.img = cv2.rotate(self.img, cv2.ROTATE_90_CLOCKWISE)
        self.height, self.width = self.img.shape
        self.min_marker_area = (0.8 * CONFIG['marker_size']
            * self.width / CONFIG['paper_size'][0]) ** 2
        self.marker_zones = [
            {
                'xmin': 0,
                'xmax': CONFIG['marker_zones_x'][1] * self.width,
                'ymin': 0,
                'ymax': CONFIG['marker_zones_y'][1] * self.height
            },
            {
                'xmin': CONFIG['marker_zones_x'][2] * self.width,
                'xmax': self.width,
                'ymin': 0,
                'ymax': CONFIG['marker_zones_y'][1] * self.height
            },
            {
                'xmin': 0,
                'xmax': CONFIG['marker_zones_x'][1] * self.width,
                'ymin': CONFIG['marker_zones_y'][2] * self.height,
                'ymax': self.height
            },
            {
                'xmin': CONFIG['marker_zones_x'][2] * self.width,
                'xmax': self.width,
                'ymin': CONFIG['marker_zones_y'][2] * self.height,
                'ymax': self.height
            }
        ]

        markers = self.locate_markers()
        try:
            self.orientation = self.align_image(markers)
            barcode = self.get_barcode()
            self.student_id, self.problem = barcode[:-1], barcode[-1]
        except (MarkersError, BarcodeError) as e:
            self.student_id, self.problem = '-1', 'Z'
            print('(II)', e, file=sys.stderr)
        if self.student_id == '8888':
            print('(II) Barcode 8888 detected', file=sys.stderr)
        if self.student_id == '-1' or self.student_id == '8888':
            self.student_id = self.get_id()

    def marker_zone(self, contour: list) -> int:
        '''Determine the zone of the potential marker.'''
        for i, zone in enumerate(self.marker_zones):
            res_c = True
            for point in contour:
                res_c = (res_c
                    and zone['xmin'] < point[0,0] < zone['xmax']
                    and zone['ymin'] < point[0,1] < zone['ymax'])
            if res_c:
                return i
        return -1

    def locate_markers(self) -> np.ndarray:
        '''Locate fiducial markers in the image.'''
        _, img = cv2.threshold(self.img, 0, 255,
            cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        kernel = np.ones((5,5), dtype=np.uint8)
        img = cv2.morphologyEx(img, cv2.MORPH_OPEN, kernel)
        contours, _ = cv2.findContours(img, cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE)
        markers = []
        for contour in contours:
            contour_len = cv2.arcLength(contour, True)
            contour = cv2.approxPolyDP(contour, 0.03 * contour_len, True)
            if len(contour) != 4:
                continue
            zone = self.marker_zone(contour)
            if zone < 0 or cv2.contourArea(contour) < self.min_marker_area:
                continue
            mm = cv2.moments(contour)
            cx = mm['m10'] / mm['m00']
            cy = mm['m01'] / mm['m00']
            markers.append([cx, cy, zone])
        return np.array(markers, dtype=np.float32)

    def align_image(self, markers: np.ndarray) -> str:
        '''Align the image to the template.'''
        if len(markers) != 3:
            raise MarkersError(f'Expected 3 markers, got {len(markers)}'
                f' in zones {', '.join([str(int(m[2])) for m in markers])}')

        # Determine which marker is which
        # and orientation to be used with pdftk
        orientation = ''
        if np.min(markers[:,2]) < 0.5:
            markers = markers[markers[:,2].argsort(),:-1]
        else:
            markers = markers[markers[:,2].argsort()[::-1],:-1]
            orientation = 'south'

        mm = cv2.getAffineTransform(markers, CONFIG['markers'])
        self.img = cv2.warpAffine(self.img, mm, CONFIG['paper_size'], borderValue=0)
        return orientation

    def get_digit(self, roi: np.ndarray) -> int:
        '''Read the digit from selected ROI.'''
        fill = np.empty((len(CONFIG['segments']),), dtype=np.float32)
        for i, segment in enumerate(CONFIG['segments']):
            mask = np.zeros(roi.shape, dtype=np.uint8)
            cv2.fillConvexPoly(mask, segment, 255)
            masked_roi = cv2.bitwise_and(roi, mask)
            area = cv2.contourArea(segment)
            fill[i] = np.sum(masked_roi / 255.) / area
        loss = np.sum((CONFIG['digits'] - fill)**2, axis=1) / 7.
        if np.min(loss) > 1./7.:
            print('(II) Could not reliably read the digit', file=sys.stderr)
        return np.argmin(loss)

    def get_id(self) -> str:
        '''Read the id from selected ROI.'''
        x, y, w, h = CONFIG['id_roi']
        _, roi = cv2.threshold(self.img[y:y+h,x:x+4*w], 0, 255,
            cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        digits = [get_digit(roi[0:h, n*w:(n+1)*w]) for n in range(4)]
        return ''.join(map(str, digits))

    def get_barcode(self) -> str:
        '''Read the barcode.'''
        dcode = pyzbar.decode(self.img, symbols=[pyzbar.ZBarSymbol.CODE39])
        if len(dcode) != 1:
            raise BarcodeError(f'Expected one barcode, got {len(dcode)}')
        return dcode[0].data.decode().strip()

    class MarkersError(Exception):
        pass

    class BarcodeError(Exception):
        pass


class ScanGroupPdfGenerator:
    '''Generator of PDF files from scans with different groupings'''
    pass


def main() -> int:
    # TODO: Change input file to input folder.
    parser = argparse.ArgumentParser()
    parser.add_argument('DIR', help='directory with scanned images')
    args = parser.parse_args()
    dirname = args.DIR
    scans = sorted([f for f in os.listdir(dirname)
        if f.lower().endswith(('.jpg', '.jpeg'))])

    metadata = MetadataExtractor(filename)
    print(metadata.filename, metadata.student_id,
        metadata.problem, metadata.orientation)


if __name__ == '__main__':
    sys.exit(main())
