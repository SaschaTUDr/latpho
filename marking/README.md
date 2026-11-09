# Local marking prototype

This is the first stage of the marking application: local accounts, scoped
access, configurable subtasks, and independent assessment entry. It runs
separately from worksheet generation, scan processing, and mailing.

The prototype supports grades 9–12 and problems A–E. Each problem has two marker
slots, A and B, assigned to different accounts. Student codes use the existing
grade mapping, including leading zeros. A database represents one Olympiad;
separate events currently need separate databases.

## Try the synthetic Olympiad

From the repository root, with your Python environment active:

```sh
python -m pip install -r marking/requirements.txt
python marking/manage.py migrate
python marking/manage.py seed_demo --password 'Local-demo-2026!'
python marking/manage.py runserver 127.0.0.1:8000
```

Open <http://127.0.0.1:8000/>. These commands create an ignored local database at
`marking/db.sqlite3`. The seed command requires an empty database and refuses to
replace any existing accounts or records. The password above is an example
for synthetic local data; supply your own if preferred.

The demo contains 12 students, 20 problems with three example subtasks each,
40 marker accounts, four coordinators and an organiser. All demo accounts use
the password supplied to `seed_demo`:

| Account | Scope |
| --- | --- |
| `g9-a-a` | Grade 9, problem A, marker A |
| `g9-a-b` | Grade 9, problem A, marker B |
| `g10-e-a` | Grade 10, problem E, marker A |
| `g<grade>-<problem>-<marker>` | Remaining combinations, with lowercase problem/marker letters |
| `coordinator9` … `coordinator12` | Review and reopen assessments within one grade |
| `organiser` | Review and reopen assessments in all grades, plus configuration access |

Try the following in separate browser profiles, or sign out between accounts:

1. Sign in as `g9-a-a`, open problem A and student `9001`, and save a partial
   draft with a comment. Empty marks stay unmarked; entering `0` records zero.
   Tick **No submission** for any subtask for which no work was submitted.
2. Sign in as `g9-a-b`. You can enter an independent assessment but cannot open
   marker A's assessment, even with its direct URL.
3. Sign in as `coordinator9` to review both assessments and saved histories.
   The coordinator can see all grade 9 problems but cannot edit a marker's marks
   or comments. Open a submitted assessment and choose **Reopen assessment** to
   return it to its marker, supplying a reason.
4. Sign in as `organiser` to review all grades or use Configuration to inspect
   the example subtasks and assignments.

Every draft save retains a snapshot with its author and timestamp. Reusing a
form from an older tab returns a conflict and preserves the attempted input on
screen for copying; it does not overwrite the saved assessment. Submitting
requires a numeric mark or an explicit **No submission** for every subtask and
freezes that independent assessment. A confirmation dialog offers **Keep editing**
and **Confirm submission**; opening or cancelling it saves nothing. Without
JavaScript, a separate review page provides the same confirmation step.

There are three distinct states for every subtask:

| Entry | Meaning |
| --- | --- |
| Blank, checkbox unticked | Not marked yet; may be saved as a draft |
| `0` | Work was assessed and awarded zero marks |
| **No submission** ticked | No work was submitted for this subtask; displayed as a dash |

All subtasks can be explicitly marked No submission when the entire problem is
absent. No submission is stored separately from a numeric zero; an entirely
absent assessment displays a dash for its total. Numeric marks and No submission
cannot be stored together for the same subtask. With JavaScript, ticking the
checkbox disables its numeric input; unticking restores the unsaved input value.

A grade coordinator can reopen a submitted assessment within their grade;
organisers can reopen any submitted assessment. Reopening requires a reason and
records the author, time and an unchanged mark/comment snapshot in history. It
does not change marks or erase the original submission. Only the assigned marker
can then edit and submit again. Stale forms from before reopening remain invalid.

The total updates as you enter marks. All validation also runs on the server;
JavaScript is optional. Marks and subtasks support up to two decimal places.
Maximum marks must be positive multiples of the configured increments. Comments
are plain text, limited to 2,000 characters per subtask.

For a larger synthetic dataset, use `seed_demo --students 150 --password ...`
on another empty database. Students are balanced across grades, with at most
38 per grade. This generates data, not a load test.

## Configure another local database

The application uses Django's configuration interface at `/admin/`. Create a
superuser for an empty, non-demo database:

```sh
python marking/manage.py migrate
python marking/manage.py createsuperuser
python marking/manage.py import_students delivery/students.csv
```

The import accepts the shared four-column contact roster or a legacy one-column
code roster. It validates the entire file before writing, preserves leading
zeros, and stores only student codes. Names and email addresses are not copied.
Imports add missing codes and retain existing students and marks, including
students omitted from a later import.

In Configuration:

1. Create marker/coordinator/organiser accounts under Users. Ordinary users
   should have Active enabled and Staff status disabled.
2. Add each grade/problem and its subtasks, positions, maximum marks and
   increments. Subtasks can be changed or removed only before marking starts
   for that problem; finish the scheme before anyone saves a draft.
3. Add two marker assignments per problem, using different accounts for A/B.
   Assignments can be changed or removed before they have assessments. After
   that, deactivate a user to revoke access; reassignment with retained history
   is a future workflow.
4. Add Grade coordinators and Organisers as required. These are oversight roles,
   independent of marker assignments; they can be combined. A marker with
   coordinator/organiser access can therefore also review other assessments
   within that wider scope.

Only superusers configure the domain data. Adding an Organiser record grants
global oversight and reopening without granting configuration access or permission
to edit someone else's marks or comments. The demo organiser is also a superuser for ease of
setup. Saved assessments and revision snapshots are read-only in Configuration.

Passwords are assigned and maintained by organisers. Markers and grade
coordinators have no password-change page or link; direct requests to the old
pages are also blocked. Configuration, including Django's password-management
pages, is restricted to active superusers. Staff status or an Organiser oversight
record alone does not grant access. To reset a marker or coordinator password,
sign in with the organiser's superuser account, open Configuration → Users,
select the account and use the password change form.

## Local settings

| Variable | Default / purpose |
| --- | --- |
| `MARKING_DATABASE` | SQLite path; defaults to `marking/db.sqlite3` |
| `MARKING_DEBUG` | `1` for the local prototype |
| `MARKING_SECRET_KEY` | Development-only fallback while debug is enabled; required when debug is disabled |
| `MARKING_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` |

Set `MARKING_DATABASE` to a different path **before running migrate and other
commands** to keep demo and other datasets apart. Use an existing directory.
Database files elsewhere in the repository must also be kept out of Git.

This version is for local evaluation. Hosting configuration, login throttling,
backup/restore tooling and a representative concurrent-user test are still
needed before a live event. The next workflow stage will add comparison,
subtask agreement and moderation amendments, retaining the independent
assessments as history. PDF viewing, final grade calculation and result exports
are also outside this first stage. No Moodle, Google or Microsoft account is
required; no email is sent by the application.

## Tests

Run the web tests with Django's runner, which creates a separate temporary test
database. Run the existing pipeline tests independently:

```sh
python -B marking/manage.py test assessment --noinput -v 2
python -B marking/manage.py makemigrations --check --dry-run
python -B -m unittest discover -s tests -v
```

Tests cover direct-URL access restrictions, independent marks, coordinator and
organiser scopes, combined roles, login/logout, blocked self-service password
changes and organiser password resets, CSRF, mark validation,
partial drafts, zero versus no submission, confirmation, scoped reopening,
submission locks, stale forms, retained revisions, atomic rollback, protected
configuration, and shared roster imports. They use
synthetic accounts only. No hosting or load-test result is implied.
