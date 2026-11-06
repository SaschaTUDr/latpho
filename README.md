# Physics Olympiad answer sheets

Generate coded answer sheets, extract metadata from scanned solutions, and
assemble PDFs for markers by problem or by student.

## Repository layout

| Path | Purpose |
| --- | --- |
| `sheets/` | LuaLaTeX template and bundled seven-segment digit font |
| `scripts/` | Scan detection, batch processing, and PDF collation |
| `scripts/pipeline.py` | Staged CLI: detect, review CSV, validate, collate |
| `scripts/scan_csv.py` | Shared scan records, CSV format, and validation |
| `scripts/collation.py` | Shared grouping and PDF generation |
| `tools/experimental/vfoproc.py` | Unfinished processing refactor; its CLI is not usable yet |
| `docs/PROCESS.md` | Printer and scanner settings |
| `samples/` | Sample scans for manual and automated validation |
| `tests/` | Detection, CSV, workflow, and PDF regression tests using `unittest` |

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

Run these commands from the repository root, with the Python environment active.
The recommended workflow keeps detection and PDF generation separate so that
you can review and correct student codes first:

```sh
python scripts/pipeline.py detect /absolute/path/to/scans --csv detected.csv
python scripts/pipeline.py validate detected.csv
# Edit detected.csv to correct any reported rows, then validate again.
python scripts/pipeline.py validate detected.csv
python scripts/pipeline.py collate detected.csv --by problems --output-dir output
# Or choose student grouping:
python scripts/pipeline.py collate detected.csv --by students --output-dir output
```

This creates `output/problems/<grade>-<problem>.pdf` or
`output/students/<student-id>-<problems>.pdf`. Omit `--output-dir` to place the
grouping folder beside the first scan listed in the CSV. All image paths saved
by `pipeline.py detect` are absolute, even for a single image.

`detect` refuses to overwrite an existing CSV unless you pass `--overwrite`;
this protects manual corrections. It does not generate PDFs automatically.
If some scans fail, it saves successful detections and exits nonzero; review
stderr for omitted scans before continuing. If no scan succeeds, it leaves an
existing CSV untouched, even with `--overwrite`.

You can also use detection directly, writing CSV to stdout. Inspect a single scan:

```sh
python scripts/detection.py samples/001.jpg
```

Process a folder of lowercase `.jpg` files:

```sh
python scripts/detection.py /absolute/path/to/scans > /tmp/detected.csv
```

Batch processing selects only immediate lowercase `.jpg` files, in filename
order; it does not search subdirectories. Individual PNG files can be processed
by giving their path directly.

Each output row has four fields and no header:
`image_path,student_id,problem,rotation`. Rotation is empty or `south` for an
upside-down scan. Diagnostics go to stderr. Batch processing records absolute
image paths; use its output for collation.

Unreadable scans and alignment failures produce diagnostics without a CSV row.
Batches continue after a failed scan and exit with status 1 if any scan fails;
review stderr before using a partial CSV. An empty batch exits with status 3;
invalid command-line arguments exit with status 2. A successful run exits with
status 0. If a barcode is missing or ambiguous, detection still attempts to read
the printed student digits and uses problem code `Z`, preserving the existing
fallback. A barcode beginning with `8888` also triggers digit reading while
retaining the barcode's problem code.

When reading printed student digits, each digit that cannot be reliably
recognized is written as `?`, preserving its position (for example, `1?34`).

For use from Python, `scripts.detection.detect_scan(path)` returns a
`DetectionResult` with `image_path`, `student_id`, `problem`, and `rotation`
fields. Recognition is independent of CSV output, and alignment or input errors
raise `DetectionError` subclasses. `DetectionResult` is an alias for the shared
`scripts.scan_csv.ScanRecord` type.

### Review the CSV

The CSV has no header and exactly four columns per scan:

| Column | Accepted value |
| --- | --- |
| Image path | Existing file; relative paths are resolved against the CSV's directory |
| Student code | Four ASCII digits, including leading zeros; `8888` is reserved for blank-code sheets |
| Problem | One uppercase letter A-Y; `Z` means the problem is unresolved |
| Rotation | Empty for upright pages, or `south` for upside-down pages |

Use a text editor or a spreadsheet that saves comma-separated UTF-8 CSV. Keep
the student-code column as text so `0549` stays `0549`; do not add a header.
Correct the individual `?` positions in a code such as `1?34`, or the entire
code for `????`. Keep valid code digits, problem codes, and rotations intact.
CSV quoting handles commas in image filenames; a UTF-8 BOM and blank lines are
accepted. Validation reports all detected issues with CSV row numbers.

Both grouping modes require every row to be valid. They refuse unresolved codes,
unknown problems, invalid rotations, malformed rows, missing files, and empty
CSVs before creating any PDFs. This prevents unidentified students from being
merged into one group. `validate` checks metadata and file existence without
writing files; PDF generation checks whether the images can actually be converted.
Neither validation nor collation modifies the CSV. These two stages do not
require OpenCV or ZBar to be loaded.

### PDF grouping

Create PDFs by grade and problem, or by student:

```sh
python scripts/pipeline.py collate /tmp/detected.csv --by problems
python scripts/pipeline.py collate /tmp/detected.csv --by students
```

These create `problems/<grade>-<problem>.pdf` and
`students/<student-id>-<problems>.pdf` beside the first scan. Use `--output-dir`
to select a different base directory. CSVs may contain scans from multiple
folders, including files with the same basename.

Problem PDFs are grouped by grade and problem, then ordered by student code.
The first code digit gives the grade: `0`, `1`, and `2` mean grades 10, 11, and
12; other digits give the grade directly. Pages with the same student code keep
their CSV order. Student PDFs keep the student's CSV row order; the problem
letters in the filename are sorted and deduplicated. Reorder CSV rows if you
want a different page order within a student's PDF.

The PDF tools' exit codes are checked, and rotation is applied to the original
scans. A destination PDF is replaced only after that PDF has been successfully
generated. A conversion or rotation failure returns a nonzero status and keeps
the previous version of that PDF. Earlier completed groups remain available if
a later group fails. Existing PDFs with matching names are overwritten after
success; unrelated or obsolete PDFs in the output directory are left in place.

## Validation

Run the regression suite from the repository root, using the Python environment
with the detection dependencies installed:

```sh
python -B -m unittest discover -s tests -v
```

The suite checks the expected metadata for all eight scans in `samples/`,
180-degree rotation, barcode fallback, CSV quoting and validation, batch
selection, manual corrections, and failure handling. PDF tests check filenames,
grouping, page order, and visible rotation by rendering generated PDFs. Tests
create and clean up their inputs and outputs in temporary directories.

Install `img2pdf`, `pdftk`, and `pdftoppm` (from Poppler) for the PDF integration
tests. PDF tests are skipped when those tools are unavailable; the application
itself does not need Poppler.

After detection changes, also check student IDs, problem codes, and rotation on
representative scans.
After collation changes, check grouping, page order, and orientation using copies
of scans in a temporary directory. After template changes, compile and visually
inspect the sheets, especially barcodes and alignment markers.
