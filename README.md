# Physics Olympiad answer sheets

Generate coded answer sheets, extract metadata from scanned solutions, and
assemble PDFs for markers by problem or by student.

## Repository layout

| Path | Purpose |
| --- | --- |
| `sheets/` | LuaLaTeX template and bundled seven-segment digit font |
| `scripts/` | Scan detection, batch processing, and PDF collation |
| `scripts/pipeline.py` | CLI: generate worksheets, detect, validate, collate |
| `scripts/generation.py` | Event validation, session batch planning, and LuaLaTeX builds |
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

Generation is configured outside the LaTeX renderer. Start by copying
`sheets/event.example.toml` to a local event file and editing its settings. The
example uses four grades (9-12), session 1 for D-E, and session 2 for A-C. Its
quantities are illustrative; review them before printing.

Create a one-column UTF-8 CSV of student codes, keeping leading zeros. A
`student_code` header is optional; the old one-code-per-line format also works.
See `sheets/students.example.csv` for a small synthetic roster. Codes must contain
four ASCII digits, must be unique, and must map to a configured grade. Code
`8888` is reserved for blank-code sheets. The grade mapping is shared with
collation: first digits 0/1/2 mean 10/11/12, and other digits give the grade.

With the Python environment active, preview the initial batches without writing
files or requiring LuaLaTeX:

```sh
python scripts/pipeline.py generate --config event.toml --students students.csv --plan-only
```

Then generate the PDFs and their worksheet manifests:

```sh
python scripts/pipeline.py generate --config event.toml --students students.csv
```

By default, output goes to `build/worksheets/`, with separate `session-1/` and
`session-2/` folders. Each contains an `initial-grade-<grade>.pdf` and a matching
CSV manifest for each grade represented in the roster. Use `--session 1` or
`--session 2` to generate just one session, or `--output-dir` to choose the base
folder. Existing PDFs or manifests are protected unless `--overwrite` is given.

### Initial student packets

Each student receives one regular/regular two-sided worksheet for each problem
in that session. Configured graph supplements are additional personalized
worksheets with a graph front and a regular reverse, inserted immediately after
that problem's regular worksheet. For example, with one E supplement, a session
1 packet has D regular/regular, E regular/regular, then E graph/regular: three
physical worksheets, six PDF pages. Session 2 still provides A, B, and C.

Packets follow roster order within each grade. Both sides always have the same
student code and problem. A student receives five regular worksheets across the
two sessions, plus the configured graph supplements. Grades with no roster
entries do not produce empty PDFs.

### Event settings

The TOML file has the following structure:

```toml
grades = [9, 10, 11, 12]

[sessions]
"1" = "DE"
"2" = "ABC"

[graph_supplements."9"]
E = 1
[graph_supplements."10"]
E = 1

[spares.regular]
A = 10
B = 10
C = 10
D = 10
E = 10

[spares.graph]
E = 5
```

Graph supplement counts are per student, grade, and problem. Omitted entries
mean zero; other grades can have different requirements. Session problem letters
must be A-E and must cover each of the five problems exactly once in total.
Configured grades must be distinct integers supported by the code mapping
(3-12). Counts must be nonnegative integers, and unknown settings are rejected.

### Blank-code reserves

Generate spare worksheets without any student roster:

```sh
python scripts/pipeline.py generate --config event.toml --spares --plan-only
python scripts/pipeline.py generate --config event.toml --spares
```

Spare counts are physical two-sided worksheets per problem, shared across all
grades. They are independent of roster size and initial graph supplements.
Regular reserves have regular fronts and backs; optional graph reserves have
graph fronts and regular backs. Each side has the outlined fill-in code field
and the barcode `8888X`, where X is the problem letter.

Reserves are separated into `session-<n>/spares-regular.pdf` and, when configured,
`session-<n>/spares-graph.pdf`. Zero-count batches are omitted. A selection with
no worksheets is reported as an error instead of producing an empty PDF.

### Production checks and printing

Every PDF has a matching CSV manifest listing physical worksheet number, front
and back PDF page numbers, session, grade (empty for spares), student code,
problem, front/back paper, and copy number. This is a printing manifest with a
header, not the four-column detection CSV. The preview reports worksheet and
page totals for every batch. Each worksheet always occupies two consecutive
pages, starting on an odd page; generated PDFs have even page counts.

All jobs are compiled in temporary directories before any PDFs or manifests are
published. Compilation failures preserve existing outputs, and the LuaLaTeX
page count is checked against the plan. Unrelated or obsolete outputs are not
automatically removed; print only the batches listed for the current plan.

Print at actual A4 size, double-sided, with long-edge binding. Initial batches
containing graph supplements should use the graph-paper printer settings for
the whole PDF; they are combined to keep student packets together. Pure regular
batches can use the regular settings. Follow [printer and scanner settings](docs/PROCESS.md)
and inspect a physical duplex proof before printing the full batch.

`sheets/answer_sheet.tex` now renders generated `worksheets.tex` commands. The
CLI supplies that file and the bundled font in an isolated working directory;
there is no need to edit a Lua call or provide root-level `test.csv`.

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
selection, manual corrections, and failure handling. Generation tests cover session
separation, per-grade graph supplements, spare quantities, roster validation,
page pairing, manifests, and generated-page detection. PDF tests check filenames,
grouping, page order, and visible rotation by rendering generated PDFs. Tests
create and clean up their inputs and outputs in temporary directories.

Install `img2pdf`, `pdftk`, and `pdftoppm` (from Poppler) for the PDF integration
tests. PDF tests are skipped when those tools are unavailable; the application
itself does not need Poppler. Worksheet integration tests also require LuaLaTeX,
its template packages, and Fira Sans; they are skipped if the required tools are
missing. Compilation errors (including missing packages or fonts) fail the tests.

After detection changes, also check student IDs, problem codes, and rotation on
representative scans.
After collation changes, check grouping, page order, and orientation using copies
of scans in a temporary directory. After template changes, compile and visually
inspect the sheets, especially barcodes and alignment markers.
