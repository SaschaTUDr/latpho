#!/usr/bin/env python

import argparse
import sys, os, os.path
import subprocess
import csv
import numpy as np


def get_form_scalar(student_id: str) -> int:
    c = int(student_id[0])
    return c if c > 2 else 10 + c

get_form = np.vectorize(get_form_scalar)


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
    os.mkdir('problems')
except FileExistsError:
    print(f'(II) Directory problems/ already exists in {os.getcwd()}.')

for form in np.unique(get_form(data[:,1])):
    for problem in np.unique(data[:,2]):
        rows = data[(data[:,2] == problem) * (get_form(data[:,1]) == form)]
        if rows.shape[0] == 0:
            continue

        rows = rows[rows[:,1].argsort(stable=True)]
        ofile = f'problems/{form}-{problem}.pdf'
        subprocess.run(['img2pdf', '-o', ofile, *rows[:,0]])

        if np.any(rows[:,3] != ''):
            subprocess.run([
                'pdftk', ofile,
                'cat', *[str(x[0]+1) + x[1][3] for x in enumerate(rows)],
                'output', ofile + '~'])
            subprocess.run(['mv', '-f', ofile + '~', ofile])

