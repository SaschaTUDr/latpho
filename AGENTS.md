# Repository Guidelines

## Session Continuity

Read `docs/SESSION_NOTES.md` when resuming work for the latest handoff, local
Python environment, and user preferences. Check the current files and Git state
before relying on the recorded status.

## Project Structure & Module Organization

This repository generates physics olympiad answer sheets and processes scanned submissions:

- `sheets/answer_sheet.tex` renders printable sheets using LuaLaTeX, TikZ, and Code39 barcodes; `sheets/seg7.ttf` supplies the digit font. `sheets/event.example.toml` and `sheets/students.example.csv` demonstrate generation inputs.
- `scripts/generation.py` validates the event configuration and roster, plans session/grade batches, and compiles PDFs with matching worksheet manifests. It accepts the shared four-column contact CSV or a legacy one-column code list; generation uses only codes, while mailing validates contact details. Initial graph supplements are additional personalized worksheets for configured grade/problem pairs. Spares use explicit counts, not a roster.
- `scripts/detection.py` aligns scans and extracts student IDs, problem codes, and orientation. `detect_scan()` returns a `DetectionResult`; the CLI accepts a file or a directory and writes CSV.
- `scripts/pipeline.py` provides `generate`, `detect`, `validate`, `collate`, and `mail` commands. Mailing defaults to a read-only preview; actual submission requires `--send`, message templates, and a delivery log. `scripts/scan_csv.py` defines shared scan records, grade mapping, and CSV helpers; `scripts/collation.py` contains shared grouping and checked PDF generation.
- `scripts/contacts.py` reads shared/legacy code rosters and validates full contact details for mailing. Code validation is shared with generation. `scripts/student_pdfs.py` writes and verifies current student PDF manifests; `scripts/mailing.py` matches contacts, renders templates, and previews messages. `scripts/delivery.py` submits through Mutt with checked attachment snapshots, durable JSONL attempts/results, locking, and resume handling.
- `tools/experimental/vfoproc.py` contains an unfinished processing refactor; its CLI currently references an undefined variable.
- `marking/` is a separate local Django prototype. `config/` contains settings and URLs; `assessment/` contains scoped access, independent subtask assessments, configuration admin, migrations and web tests. See `marking/README.md`. Its database and dependencies are separate from the CLI; do not publish demo accounts or treat it as ready for live marking.
- `samples/` contains sample scans. `tests/` contains automated `unittest` regression tests. `docs/PROCESS.md` documents printing and scanning settings; `README.md` describes setup and the workflow.
- Root-level CSV files and PDFs are local working data and ignored by Git. Generated sheets belong in `build/`; collation writes beside the scans.

## Build, Test, and Development Commands

Run commands from the repository root. Use Python 3.12 or newer and install `requirements.txt` (including NumPy 2 or newer), plus the system ZBar library. PDF collation requires `img2pdf` and `pdftk`. PDF integration tests also require `pdftoppm` from Poppler.

- `python scripts/pipeline.py generate --config sheets/event.example.toml --students docs/contacts.example.csv --plan-only`: preview the synthetic shared-roster example without writing files; `sheets/students.example.csv` remains a supported legacy example. Review and copy event settings before production use.
- `python scripts/pipeline.py generate --config event.toml --students delivery/students.csv`: generate initial session/grade PDFs and manifests from the same roster used by mailing. Use `--session 1` (D-E) or `--session 2` (A-C), `--output-dir` for another base, and `--overwrite` to replace existing outputs. Install the template packages and Fira Sans first.
- `python scripts/pipeline.py generate --config event.toml --spares`: generate blank-code regular/graph reserves with explicit configured counts, separated by session.
- `python scripts/detection.py samples/001.jpg`: inspect one scan's CSV metadata.
- `python scripts/detection.py /absolute/path/to/scans > /tmp/detected.csv`: process lowercase `.jpg` files into CSV.
- `python scripts/pipeline.py detect /absolute/path/to/scans --csv /tmp/detected.csv`: save an editable CSV with absolute image paths; requires `--overwrite` to replace an existing CSV.
- `python scripts/pipeline.py validate /tmp/detected.csv`: report CSV rows needing correction without writing files.
- `python scripts/pipeline.py collate /tmp/detected.csv --by problems --output-dir output`: validate and create PDFs in `output/problems/`; use `--by students` for student grouping.
- `python scripts/pipeline.py mail --contacts delivery/students.csv --manifest output/students/manifest.csv`: read-only recipient/PDF preview using the shared roster. Add `--subject "Scans — {student_code}" --body docs/moderation-email.example.txt --log delivery/moderation.jsonl` to preview personalized messages and resume status. Only `--send` invokes Mutt; `--only CODE` restricts selection and `--resend` explicitly permits repeat/uncertain attempts. Real contacts and logs belong in ignored `delivery/`.
- `python -B -m unittest discover -s tests -v`: run the regression suite with detection dependencies and PDF tools installed.
- `python marking/manage.py migrate` and `python marking/manage.py seed_demo --password 'Local-demo-2026!'`: create a local synthetic marking database (seeding requires an empty database). Run `python marking/manage.py runserver 127.0.0.1:8000` to try it. Install `marking/requirements.txt` separately.
- `python -B marking/manage.py test assessment --noinput -v 2`: run the independent marking web tests with a temporary database; also check migrations with `python -B marking/manage.py makemigrations --check --dry-run`.

## Coding Style & Naming Conventions

Use four-space indentation in Python, snake_case for functions and variables, and descriptive names consistent with surrounding code. Preserve existing type annotations and keep diagnostics on stderr so stdout remains usable as CSV. Follow the existing tab indentation in LaTeX blocks. No formatter or linter configuration is provided.

## Testing Guidelines

Use the standard-library `unittest` suite in `tests/`; there is no coverage threshold. Validate detection changes against representative scans in `samples/`, checking IDs, problem codes, and rotation. Batch selection is restricted to immediate lowercase `.jpg` files. Failed scans produce stderr diagnostics and no CSV row; processing continues and the batch exits nonzero. CSV validation must reject unresolved codes, unknown problem `Z`, invalid rotations, malformed rows, and missing files before PDF generation. Relative image paths resolve against the CSV's directory. Preserve student codes as strings, including leading zeros. After collation changes, check PDF grouping, page order, and visible rotation with the integration tests; check that failed PDF generation preserves an existing destination. After template changes, compile and visually inspect barcode placement and alignment markers. Use temporary output paths to protect sample artifacts.

After student collation changes, verify that the manifest lists only the current
successful batch, records actual PDF hashes, and is invalidated by failed PDF
generation. Mailing preview tests must verify code-based matching, exclusions,
shared addresses, changed/missing attachments, and that preview never invokes a
mail program or modifies its inputs. Do not send real messages in tests.
Use only a fake Mutt executable for delivery tests. Verify durable attempts before
invocation, successful-submission skipping, explicit resends, failures and
uncertain outcomes, read-only previews, log locking, and attachment rechecks.
Interrupted/uncertain attempts must not be automatically retried. A successful
Mutt exit means submitted, not confirmed delivery.

For marking changes, verify server-side scopes on direct GET/POST URLs, partner
mark privacy, oversight without mark-editing rights, zero versus unmarked/no-submission values, subtask bounds
and increments, submission locks, stale-form conflicts, and atomic revision
history. GET requests must not create assessments. Use synthetic accounts and
temporary databases; never change real assessments for tests. Keep the initial
independent marks intact when adding reconciliation or moderation later.
Submission must require confirmation, including without JavaScript. Reopening
requires a scoped coordinator/organiser, a reason and a retained revision; stale
forms must remain invalid after reopening. Preserve existing local marks during
schema updates and verify migrations against retained data.
Passwords are organiser-managed: do not expose self-service password changes
to markers or grade coordinators. Configuration and all its password endpoints
are restricted to active superusers; Staff status and Organiser oversight alone
must not grant access. Verify direct GET/POST restrictions and organiser resets.

## Commit & Pull Request Guidelines

Existing commits use short, imperative subjects such as “Add grouping of scans by problem.” Keep changes focused. Pull requests should describe the affected workflow, list validation commands and results, and include PDF previews or screenshots for layout changes. Link relevant issues when available, and avoid including unrelated generated files or identifiable student submissions.
