# Physics Olympiad answer sheets

Generate coded answer sheets, extract metadata from scanned solutions, and
assemble PDFs for markers by problem or by student.

## Repository layout

| Path | Purpose |
| --- | --- |
| `sheets/` | LuaLaTeX template and bundled seven-segment digit font |
| `scripts/` | Scan detection, batch processing, and PDF collation |
| `tools/experimental/vfoproc.py` | Unfinished processing refactor; its CLI is not usable yet |
| `docs/PROCESS.md` | Printer and scanner settings |
| `samples/` | Sample scans for manual and automated validation |
| `tests/` | Detection and command-line regression tests using `unittest` |

Student lists, detection CSV files, and existing PDFs at the repository root are
local working data. They are left in place and ignored by Git. Generated grouped
PDFs are also ignored, including those under `samples/`.

## Setup

Use Python 3.12 or newer and install the dependencies in `requirements.txt`.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Also install the system ZBar library for `pyzbar` and
`pdftk` for PDF rotation. The Python requirements supply the `img2pdf` command.
Sheet generation needs LuaLaTeX, Fira Sans (including Heavy and Light), and the
LaTeX packages referenced in `sheets/answer_sheet.tex`. The digit font is bundled
in `sheets/seg7.ttf` and does not need to be installed separately.

## Generate answer sheets

The template currently reads `test.csv` at the repository root. Despite the
extension, this input is a plain list of student codes, one per line with no
header. Supply this local file before building.

Edit the `merge_data` call at the end of `sheets/answer_sheet.tex` to select the
input file, problem letters, blank-code mode, and graph-paper mode. Input paths
are relative to `sheets/`. The current call generates blank-code graph-paper
sheets for problem A, with a regular sheet on the reverse.

Run from the repository root:

```sh
mkdir -p build
(cd sheets && lualatex -interaction=nonstopmode -halt-on-error -output-directory=../build answer_sheet.tex)
```

The result is `build/answer_sheet.pdf`. See [printing and scanning settings](docs/PROCESS.md)
before producing and scanning the sheets.

## Process scans

Run these commands from the repository root, with the Python environment active:

```sh
python scripts/detection.py samples/001.jpg
python scripts/detection.py /absolute/path/to/scans > /tmp/detected.csv
```

Directory processing selects immediate lowercase `.jpg` files in filename
order. Individual PNG images can also be processed by giving their path.
Batch CSV image paths are absolute. Failed scans produce stderr diagnostics and
no CSV row; processing continues and returns a nonzero exit status. Diagnostics
are kept off stdout, and CSV quoting supports commas in filenames.

For use from Python, `scripts.detection.detect_scan(path)` returns a
`DetectionResult` containing `image_path`, `student_id`, `problem`, and `rotation`.
Unreadable or unalignable scans raise `DetectionError` subclasses.

A missing or ambiguous barcode uses the printed student digits and problem
code `Z`. The blank-code barcode `8888` uses printed digits while retaining its
problem code. Review stderr for digit-confidence warnings.

An unreliable printed digit is written as `?` in its original position (for
example, `1?34` or `????`). Correct unresolved codes in the CSV before collation.

## Collate scanned pages

The CSV has no header and four fields: image path, student code, problem, and
rotation (empty or `south`). Keep student codes as text when editing the CSV so
leading zeros are preserved. Correct unresolved codes before collation.

```sh
python scripts/collatebyproblems.py /tmp/detected.csv
python scripts/collatebystudents.py /tmp/detected.csv
```

These produce `problems/<grade>-<problem>.pdf` and
`students/<student-id>-<problems>.pdf` beside the scans. Each CSV should describe
scans in a single directory. Existing PDFs with matching names are overwritten.

## Validation

```sh
python -B -m unittest discover -s tests -v
```

Tests cover eight sample scans, 180-degree rotation, barcode fallback, unreliable digits, CSV
quoting, batch selection, and failures. Temporary files protect sample artifacts.
After collation changes, inspect PDF grouping, page order, and rotation. Compile
and visually inspect sheets after changing their template.
