#!/usr/bin/env python

import argparse
import sys, os, os.path
import subprocess
import csv
import numpy as np

parser = argparse.ArgumentParser()
parser.add_argument('FILE', help='CSV output from detection.py')
args = parser.parse_args()
filename = args.FILE

if not os.path.isfile(filename):
    print(f'(EE) File {args.FILE} does not exist.', file=sys.stderr)
    sys.exit(1)

with open(filename, 'r', newline='') as f:
    reader = csv.reader(f)
    data = np.array([row for row in reader])

os.chdir(os.path.dirname(data[0, 0]))
data[:,0] = [os.path.basename(f) for f in data[:,0]]

try:
    os.mkdir('students')
except FileExistsError:
    print(f'(II) Directory students/ already exists in {os.getcwd()}.')


for student_id in np.unique(data[:,1]):
    rows = data[data[:,1] == student_id]
    problems = ''.join(np.unique(rows[:,2]))
    ofile = f'students/{student_id}-{problems}.pdf'
    subprocess.run(['img2pdf', '-o', ofile, *rows[:,0]])

    if np.any(rows[:,3] != ''):
        subprocess.run(['pdftk', ofile, 'cat', *[str(x[0]+1) + x[1][3] for x in enumerate(rows)], 'output', ofile + '~'])
        subprocess.run(['mv', '-f', ofile + '~', ofile])

