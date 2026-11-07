# Session handoff — 2026-11-07

## Working preferences

- The user withdrew the earlier requirement to ask before every disk write.
  Proceed with authorized routine edits while following `AGENTS.md`.
- Keep changes focused and split commits into independently usable, tested steps.
- The preferred interface is a command-line workflow with separate detection,
  CSV validation, and collation stages. Manual CSV correction is essential.

## Current project state

- The repository now separates sheet assets, scripts, samples, tests, and docs.
- All eight sample scans are JPEG files. Samples 004 and 005 were converted from
  PNG; tests now use their `.jpg` filenames. Directory batches intentionally
  select only immediate lowercase `.jpg` files that are regular files. Individual
  PNG inputs remain supported by the detector.
- Unreliable printed student-code digits become `?`, retaining their positions.
  Sample 008 has no reliable student code and produces `????`, with problem A.
- `scripts/pipeline.py` provides `generate`, `detect`, `validate`, and `collate
  --by problems|students`. It saves absolute image paths and refuses to replace an
  existing review CSV without `--overwrite`.
- The four-column CSV has no header. Preserve leading zeros in student codes.
  Relative image paths in edited CSVs resolve against the CSV's directory.
- Collation validates every row before creating PDFs. Unresolved codes, problem
  `Z`, malformed rows, missing image files, and invalid rotations block it.
- Problem PDFs group by grade/problem and sort by student code, preserving CSV
  order for equal codes. Student PDFs preserve CSV row order; their filename's
  problem letters are sorted and deduplicated. Grade digits 0/1/2 mean 10/11/12.
- Outputs go into `problems/` or `students/` under the selected output base;
  the default base is beside the first scan. Each PDF is replaced only after
  successful conversion and rotation. Earlier completed groups may remain if a
  later group fails; obsolete output PDFs are not automatically removed.
- Removed obsolete `process.sh`, both `collateby*.py` entry points, and
  `tools/barcode.py`. Use the Python CLI. Zsh is no longer required.
- `tools/experimental/vfoproc.py` remains unfinished and is not used by the
  working pipeline. Its presence is not a request to complete it.
- Worksheet generation now uses Python planning and a LaTeX-only page renderer.
  The user specified two separately printed sessions: session 1 has D-E; session
  2 has A-C. Every student receives one regular/regular sheet per problem, plus
  additional personalized graph/regular sheets for configured grade/problem
  pairs (usually E). Supplements are included in the initial student packet.
- `sheets/event.example.toml` has the four grades, session assignments, per-grade
  graph supplement counts, and independent regular/graph spare counts. Its
  quantities are examples, not confirmed production requirements. The optional
  roster header is `student_code`; legacy one-code-per-line lists still work.
- Generate with `pipeline.py generate --config event.toml --students students.csv`;
  use `--spares` instead of a roster for blank-code reserves, `--session 1|2` to
  select one session, and `--plan-only` to validate/report counts without writing.
  Existing PDFs and manifests require `--overwrite` to replace.
- Outputs default to `build/worksheets/session-<n>/`, with initial PDFs per grade
  and separate spare regular/graph PDFs. Each PDF has a CSV worksheet manifest
  including front/back page numbers; it is not a detection CSV. Compilation is
  staged before any batch outputs are published. The renderer consumes generated
  `worksheets.tex`; root-level `test.csv` and Lua editing are no longer needed.
- Mixed initial PDFs with graph supplements use graph-paper printer settings for
  the whole packet. Preserve A4 size, consecutive front/back pages, duplex, and
  long-edge binding. A physical printer proof is still appropriate.

## Local environment and validation

The working virtual environment is outside the repository:

```sh
/home/sascha/Coding/python/venv/spinq/bin/python -B -m unittest discover -s tests -v
```

Use that interpreter explicitly when shell commands do not inherit the venv;
the system Python previously lacked `pyzbar`. There is no need to move the venv.
Installed PDF tools include `img2pdf`, `pdftk`, and `pdftoppm`. The PDF tests render
pages to check visible rotation and page order, including identical basenames
in different folders, and verify that failures preserve existing PDFs.

Last validation: all 34 tests passed, including generated PDF page counts,
all 34 test pages round-tripped through detection at 300 dpi, preserved marker
geometry and barcode formats, session/grade separation, manifests, and CLI
generation. A separate six-page session-1 proof was generated and visually
inspected. LuaLaTeX integration checks required execution outside the sandbox
because its font cache was not writable inside it. The intermediate detection
commits also passed their respective 10- and 11-test suites. Sample files were protected by
using temporary inputs and outputs.

## Recorded commits

The initial refactor comprised four commits on `master`, in this order:

1. `b90647a` — Organize sources, sheet assets, and documentation
2. `4873e94` — Refactor scan detection and batch processing
3. `8cd0c34` — Mark unreliable student-code digits with question marks
4. `3bf0dbc` — Add CSV review and validated PDF collation workflow

Worksheet generation was completed and validated on 2026-11-07. The user
requested a commit for that implementation, its tests, examples, documentation,
and this handoff. Check `git log` and `git status` for that commit and any newer
edits. No push has been performed. No next implementation task is assigned.
