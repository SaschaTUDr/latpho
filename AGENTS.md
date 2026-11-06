# Repository Guidelines

## Project Structure & Module Organization

This repository generates physics olympiad answer sheets and processes scanned submissions:

- `sheets/answer_sheet.tex` defines printable sheets using LaTeX, Lua, TikZ, and Code39 barcodes; `sheets/seg7.ttf` supplies the digit font.
- `scripts/detection.py` aligns scans and extracts student IDs, problem codes, and orientation. `detect_scan()` returns a `DetectionResult`; the CLI accepts an image or directory and writes CSV.
- `scripts/collatebyproblems.py` and `scripts/collatebystudents.py` collect scanned pages into PDFs by grade/problem or by student code.
- `tools/experimental/vfoproc.py` contains an unfinished processing refactor; its CLI currently references an undefined variable.
- `samples/` contains sample scans. `tests/` contains automated `unittest` regression tests. `docs/PROCESS.md` documents printing and scanning settings; `README.md` describes setup and the workflow.
- Root-level CSV files and PDFs are local working data and ignored by Git. Generated sheets belong in `build/`; collation writes beside the scans.

## Build, Test, and Development Commands

Run commands from the repository root. Use Python 3.12 or newer and install `requirements.txt` (including NumPy 2 or newer), plus the system ZBar library. PDF collation requires `img2pdf` and `pdftk`.

- `mkdir -p build` followed by `(cd sheets && lualatex -interaction=nonstopmode -halt-on-error -output-directory=../build answer_sheet.tex)`: regenerate the answer-sheet PDF; install the referenced LaTeX packages and Fira Sans font first. The template reads local `test.csv` from the repository root.
- `python scripts/detection.py samples/001.jpg`: inspect one scan's CSV metadata.
- `python scripts/detection.py /absolute/path/to/scans > /tmp/detected.csv`: process lowercase `.jpg` files into CSV.
- `python scripts/collatebyproblems.py /tmp/detected.csv`: collect pages by grade and problem.
- `python scripts/collatebystudents.py /tmp/detected.csv`: collect pages by student code.
- `python -B -m unittest discover -s tests -v`: run the detection regression suite.

## Coding Style & Naming Conventions

Use four-space indentation in Python, snake_case for functions and variables, and descriptive names consistent with surrounding code. Preserve existing type annotations and keep diagnostics on stderr so stdout remains usable as CSV. Follow the existing tab indentation in LaTeX/Lua blocks. No formatter or linter configuration is provided.

## Testing Guidelines

Use the standard-library `unittest` suite in `tests/`; there is no coverage threshold. Check IDs, problem codes, and rotation against `samples/`. Batch selection is restricted to immediate lowercase `.jpg` files. Failed scans produce stderr diagnostics and no CSV row; processing continues and exits nonzero. After collation changes, inspect grouping, page order, and orientation. After template changes, compile and visually inspect the sheets. Use temporary outputs to protect sample artifacts.

## Commit & Pull Request Guidelines

Existing commits use short, imperative subjects such as “Add grouping of scans by problem.” Keep changes focused. Pull requests should describe the affected workflow, list validation commands and results, and include PDF previews or screenshots for layout changes. Link relevant issues when available, and avoid including unrelated generated files or identifiable student submissions.
