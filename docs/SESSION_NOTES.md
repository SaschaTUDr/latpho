# Session handoff — 2026-11-08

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
- `scripts/pipeline.py` provides `generate`, `detect`, `validate`, `collate`, and
  `mail` commands. Mail defaults to a read-only preview; submission needs `--send`. It saves absolute image paths and refuses to replace an
  existing review CSV without `--overwrite`.
- The four-column scan CSV has no header. Preserve leading zeros in student codes.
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
  quantities are examples, not confirmed production requirements. Generation
  accepts the shared contact CSV; legacy one-code-per-line lists still work,
  with or without a `student_code` header.
- Generate with `pipeline.py generate --config event.toml --students delivery/students.csv`;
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

## Student mailing

- The user requested both stages of the mailing plan. Contacts, current-batch
  manifests, personalized previews, explicit Mutt submission, and resumable logs
  are implemented. Delivery tests use only fake Mutt. No real mail has been sent
  and the actual organizer account/transport has not been exercised. Do not send
  real messages as part of routine verification.
- Contacts have a required header: `student_code,family_name,given_name,email`.
  Preserve leading zeros and UTF-8 names; reject duplicate or reserved codes,
  missing names, control characters, and multiple/invalid mailbox addresses.
  Shared addresses are allowed but highlighted for review.
- The same roster works directly with generation's `--students` and mailing's
  `--contacts`; no conversion or second roster is needed. Generation extracts
  the named code column in file order and validates codes, duplicates, the
  reserved value, and configured grades. Contact details may be incomplete at
  printing time; mailing still validates them fully. Names and addresses never
  enter worksheet TeX inputs, PDFs, or manifests. Shared headers may be reordered
  but must contain exactly the four contact columns. `contacts.py` shares code
  validation with generation and preserves the legacy one-column format.
- Successful student collation writes `students/manifest.csv` with code, relative
  PDF path, and SHA-256. It lists only that run's PDFs, excluding leftovers.
  After preflight passes, student PDF generation invalidates the old manifest;
  a failed conversion/rotation leaves no current mailing manifest. Problem
  collation does not create one. Individual PDF replacement behavior is unchanged.
- Preview with `pipeline.py mail --contacts delivery/students.csv --manifest
  output/students/manifest.csv`. This produces recipient/attachment CSV on stdout,
  with sizes/hashes, and diagnostics on stderr. Preview never invokes Mutt or
  writes data. Add both `--subject` and `--body` for personalized message columns,
  and `--log` for resume status. All validation completes before preview rows
  are printed; missing contacts and changed/missing PDFs block the whole preview.
- The manifest determines recipients; contacts without a PDF in that batch are
  reported as excluded. PDF filenames must agree with the student code. Hashes
  are rechecked during preview. The sender copies each PDF into a private
  temporary directory and verifies its hash again before invoking Mutt, so a
  concurrent change to the source cannot alter the attached snapshot.
- Real contacts, previews, and future delivery logs belong in ignored `delivery/`.
  Generated student manifests are also ignored. `docs/contacts.example.csv` is
  synthetic and can be used to see the format.
- New modules: `contacts.py` for roster validation, `student_pdfs.py` for batch
  manifests, `mailing.py` for matching/templates/previews, and `delivery.py` for
  Mutt and resume handling. Shared header-based CSV parsing is in `scan_csv.py`;
  the existing headerless detection CSV is unchanged.
- Sending requires `--send --subject "..." --body template.txt --log path.jsonl`.
  Supported fields: student_code, family_name, given_name, email, pdf_name,
  problems. An example body is `docs/moderation-email.example.txt`. Unknown or
  complex template fields, empty messages, and subject control characters fail
  preflight. A subject/body pair is optional for metadata-only previews.
- Reuse the same delivery log on retries. Successful submissions are skipped by
  (student code, PDF hash), even if recipient/template details changed. Failures
  are eligible for retry. `--only CODE ...` selects reviewed students; `--resend`
  explicitly permits another attempt for submitted or uncertain outcomes and
  can also be previewed. A failed resend does not erase a previous success.
- Journal attempts are flushed/fsynced before Mutt runs, with results afterward.
  New logs use 0600 and a POSIX file lock for the run. Pending attempts, timeouts,
  signal termination, or interruption count as uncertain and stop automatic
  retries; review the transport/sent folder before deciding to resend. Corrupt or
  truncated journals are rejected instead of silently repaired. Other students
  can still be selected while an uncertain case is investigated.
- Mutt receives UTF-8 body stdin and separate argv values for subject, one
  recipient, and one PDF. The normal account config is used unless --mutt-config
  is supplied. Fixed options set input charset UTF-8 and sendmail_wait=0; each
  invocation has a positive finite timeout (default 120 seconds). No credentials
  belong in this repository. Ordinary failures are logged and the run continues;
  uncertainty stops it. A zero exit is recorded as submitted, not confirmed
  mailbox delivery; email and journal writes cannot guarantee exactly-once mail.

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

Last validation: all 75 tests passed, including 19 fake-Mutt delivery tests,
15 contact/preview tests, shared/legacy roster compatibility and incomplete-contact
printing checks, and student-manifest collation tests, as well as PDF page counts,
all 34 test pages round-tripped through detection at 300 dpi, preserved marker
geometry and barcode formats, session/grade separation, manifests, and CLI
generation using the shared contact CSV. The synthetic shared-roster plan-only
example also passed (24 worksheets, 48 pages). A separate six-page session-1 proof was generated and visually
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
edits. Generation was committed as `1ff0a62` (Add worksheet generation by session).
Shared-roster support was committed as `533664b` (Share student roster parsing
with worksheet generation). Both mailing stages, their tests, and documentation
are included in the commit containing this handoff, titled "Add resumable
student PDF mailing through Mutt". No push has been performed.
