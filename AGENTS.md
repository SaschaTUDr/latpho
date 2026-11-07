# Repository Guidelines

## Session Continuity

Read `docs/SESSION_NOTES.md` when resuming work for the latest handoff, local
Python environment, and user preferences. Check the current files and Git state
before relying on the recorded status.

## Project Structure & Module Organization

This repository generates physics olympiad answer sheets and processes scanned submissions:

- `sheets/answer_sheet.tex` renders printable sheets using LuaLaTeX, TikZ, and Code39 barcodes; `sheets/seg7.ttf` supplies the digit font. `sheets/event.example.toml` and `sheets/students.example.csv` demonstrate generation inputs.
- `scripts/generation.py` validates the event configuration and roster, plans session/grade batches, and compiles PDFs with matching worksheet manifests. Initial graph supplements are additional personalized worksheets for configured grade/problem pairs. Spares use explicit counts, not a roster.
- `scripts/detection.py` aligns scans and extracts student IDs, problem codes, and orientation. `detect_scan()` returns a `DetectionResult`; the CLI accepts a file or a directory and writes CSV.
- `scripts/pipeline.py` provides `generate`, `detect`, `validate`, and `collate` commands. `scripts/scan_csv.py` defines the shared scan record, grade mapping, and editable CSV contract; `scripts/collation.py` contains shared grouping and checked PDF generation.
- `tools/experimental/vfoproc.py` contains an unfinished processing refactor; its CLI currently references an undefined variable.
- `samples/` contains sample scans. `tests/` contains automated `unittest` regression tests. `docs/PROCESS.md` documents printing and scanning settings; `README.md` describes setup and the workflow.
- Root-level CSV files and PDFs are local working data and ignored by Git. Generated sheets belong in `build/`; collation writes beside the scans.

## Build, Test, and Development Commands

Run commands from the repository root. Use Python 3.12 or newer and install `requirements.txt` (including NumPy 2 or newer), plus the system ZBar library. PDF collation requires `img2pdf` and `pdftk`. PDF integration tests also require `pdftoppm` from Poppler.

- `python scripts/pipeline.py generate --config sheets/event.example.toml --students sheets/students.example.csv --plan-only`: preview the synthetic example without writing files. Review and copy the event settings before production use.
- `python scripts/pipeline.py generate --config event.toml --students students.csv`: generate initial session/grade PDFs and manifests in `build/worksheets/`. Use `--session 1` (D-E) or `--session 2` (A-C), `--output-dir` for another base, and `--overwrite` to replace existing outputs. Install the template packages and Fira Sans first.
- `python scripts/pipeline.py generate --config event.toml --spares`: generate blank-code regular/graph reserves with explicit configured counts, separated by session.
- `python scripts/detection.py samples/001.jpg`: inspect one scan's CSV metadata.
- `python scripts/detection.py /absolute/path/to/scans > /tmp/detected.csv`: process lowercase `.jpg` files into CSV.
- `python scripts/pipeline.py detect /absolute/path/to/scans --csv /tmp/detected.csv`: save an editable CSV with absolute image paths; requires `--overwrite` to replace an existing CSV.
- `python scripts/pipeline.py validate /tmp/detected.csv`: report CSV rows needing correction without writing files.
- `python scripts/pipeline.py collate /tmp/detected.csv --by problems --output-dir output`: validate and create PDFs in `output/problems/`; use `--by students` for student grouping.
- `python -B -m unittest discover -s tests -v`: run the regression suite with detection dependencies and PDF tools installed.

## Coding Style & Naming Conventions

Use four-space indentation in Python, snake_case for functions and variables, and descriptive names consistent with surrounding code. Preserve existing type annotations and keep diagnostics on stderr so stdout remains usable as CSV. Follow the existing tab indentation in LaTeX blocks. No formatter or linter configuration is provided.

## Testing Guidelines

Use the standard-library `unittest` suite in `tests/`; there is no coverage threshold. Validate detection changes against representative scans in `samples/`, checking IDs, problem codes, and rotation. Batch selection is restricted to immediate lowercase `.jpg` files. Failed scans produce stderr diagnostics and no CSV row; processing continues and the batch exits nonzero. CSV validation must reject unresolved codes, unknown problem `Z`, invalid rotations, malformed rows, and missing files before PDF generation. Relative image paths resolve against the CSV's directory. Preserve student codes as strings, including leading zeros. After collation changes, check PDF grouping, page order, and visible rotation with the integration tests; check that failed PDF generation preserves an existing destination. After template changes, compile and visually inspect barcode placement and alignment markers. Use temporary output paths to protect sample artifacts.

## Commit & Pull Request Guidelines

Existing commits use short, imperative subjects such as “Add grouping of scans by problem.” Keep changes focused. Pull requests should describe the affected workflow, list validation commands and results, and include PDF previews or screenshots for layout changes. Link relevant issues when available, and avoid including unrelated generated files or identifiable student submissions.
