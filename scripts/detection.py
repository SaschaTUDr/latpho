#!/usr/bin/env python
import sys, os.path
import argparse
import cv2
import numpy as np
import pyzbar.pyzbar as pyzbar


class config:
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
    barcode_roi = (650, 3260, 1181, 189)

    # Segment boundaries (a-d, values in mm)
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


class OrientationError(Exception):
    pass
class MarkersError(Exception):
    pass
class IdError(Exception):
    pass
class BarcodeError(Exception):
    pass


def get_zone(contour: list, zones: list) -> int:
    '''Determines the zone of the potential marker'''
    for i, zone in enumerate(zones):
        res_c = True
        for point in contour:
            res_c = res_c and (zone['xmin'] < point[0,0] < zone['xmax'] and zone['ymin'] < point[0,1] < zone['ymax'])
        if res_c:
            return i
    return -1


def find_markers(img: np.array) -> list:
    '''Locates fiducial markers in the image'''
    height, width = img.shape
    if height < width:
        raise OrientationError('Portrait orientation expected, but width > height')
    min_marker_area = (0.8 * config.marker_size * width / config.paper_size[0])**2

    _, img = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    kernel = np.ones((5,5),np.uint8)
    img = cv2.morphologyEx(img, cv2.MORPH_OPEN, kernel)

    contours, _ = cv2.findContours(img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    marker_zones = [
        {
            'xmin': 0,
            'xmax': config.marker_zones_x[1] * width,
            'ymin': 0,
            'ymax': config.marker_zones_y[1] * height
        },
        {
            'xmin': config.marker_zones_x[2] * width,
            'xmax': width,
            'ymin': 0,
            'ymax': config.marker_zones_y[1] * height
        },
        {
            'xmin': 0,
            'xmax': config.marker_zones_x[1] * width,
            'ymin': config.marker_zones_y[2] * height,
            'ymax': height
        },
        {
            'xmin': config.marker_zones_x[2] * width,
            'xmax': width,
            'ymin': config.marker_zones_y[2] * height,
            'ymax': height
        }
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

        mm = cv2.moments(contour)
        cx = mm['m10'] / mm['m00']
        cy = mm['m01'] / mm['m00']
        markers.append([cx, cy, zone])

    return np.array(markers, dtype=np.float32)


def align_image(img: np.ndarray, markers: np.ndarray) -> np.ndarray:
    '''Aligns the image to the template'''
    if len(markers) != 3:
        raise MarkersError(f'Expected 3 markers, got {len(markers)} in zones {', '.join([str(int(m[2])) for m in markers])}')

    # Determining, which marker is which,
    # and orientation to be used with pdftk
    orientation = ''
    if np.min(markers[:,2]) < 0.5:
        markers = markers[markers[:,2].argsort(),:-1]
    else:
        markers = markers[markers[:,2].argsort()[::-1],:-1]
        orientation = 'south'

    mm = cv2.getAffineTransform(markers, config.markers)
    dst = cv2.warpAffine(img, mm, config.paper_size, borderValue=0)

    return dst, orientation


def get_digit(roi: np.ndarray) -> int:
    '''Reads the digit from selected ROI'''
    fill = np.empty((len(config.segments),), dtype=np.float32)
    for i, segment in enumerate(config.segments):
        mask = np.zeros(roi.shape, dtype=np.uint8)
        cv2.fillConvexPoly(mask, segment, 255)
        masked_roi = cv2.bitwise_and(roi, mask)
        area = cv2.contourArea(segment)
        fill[i] = np.sum(masked_roi / 255.) / area

    loss = np.sum((config.digits - fill)**2, axis=1) / 7.

    if np.min(loss) > 1./7.:
        print('(II) Could not reliably read the digit', file=sys.stderr)

    return np.argmin(loss)


def get_id(img: np.ndarray) -> str:
    '''Reads the id from selected ROI'''
    x, y, w, h = config.id_roi
    _, img = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    digits = [get_digit(img[y:y+h, x+n*w:x+(n+1)*w]) for n in range(4)]

    return ''.join(map(str, digits))


def get_barcode(img: np.ndarray) -> str:
    # x, y, w, h = config.barcode_roi
    # roi = img[y:y+h, x:x+w]
    dcode = pyzbar.decode(img, symbols=[pyzbar.ZBarSymbol.CODE39])
    if len(dcode) != 1:
        raise BarcodeError(f'Expected one barcode, got {len(dcode)}')

    return dcode[0].data.decode().strip()


def process(filename: str) -> np.ndarray:
    img = cv2.imread(filename, cv2.IMREAD_GRAYSCALE)
    img = cv2.GaussianBlur(img, (5,5), 0)

    return img


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('FILE', help='scanned image')
    args = parser.parse_args()
    filename = args.FILE

    if not os.path.isfile(filename):
        print(f'(EE) File {args.FILE} does not exist.', file=sys.stderr)
        return 1

    img = process(filename)
    markers = find_markers(img)
    img, orientation = align_image(img, markers)

    try:
        barcode = get_barcode(img)
        student_id, problem = barcode[:-1], barcode[-1]
    except BarcodeError:
        student_id, problem = '-1', 'Z'
        print('(II) No unique barcode detected', file=sys.stderr)

    if student_id == '8888':
        print('(II) Barcode 8888 detected', file=sys.stderr)

    if student_id == '-1' or student_id == '8888':
        student_id = get_id(img)

    print(filename, student_id, problem, orientation, sep=',')

    # cv2.imwrite('/tmp/out.png', aligned_img)
    # cv2.namedWindow('out', cv2.WINDOW_NORMAL)
    # cv2.imshow('out', id_img)
    # cv2.waitKey(0)

    return 0


if __name__ == '__main__':
    sys.exit(main())
