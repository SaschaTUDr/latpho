"""Plan session-specific two-sided worksheets and render them with LuaLaTeX."""

import csv
from dataclasses import dataclass
import logging
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import tomllib

if __package__:
    from .scan_csv import student_grade
else:
    from scan_csv import student_grade


LOGGER = logging.getLogger(__name__)
SHEET_ASSETS = Path(__file__).resolve().parents[1] / 'sheets'
PROBLEMS = set('ABCDE')


class GenerationError(ValueError):
    pass


@dataclass(frozen=True)
class EventConfig:
    grades: tuple[int, ...]
    sessions: dict[int, tuple[str, ...]]
    graph_supplements: dict[tuple[int, str], int]
    regular_spares: dict[str, int]
    graph_spares: dict[str, int]


@dataclass(frozen=True)
class Worksheet:
    student_code: str
    problem: str
    front: str = 'regular'
    back: str = 'regular'
    copy: int = 1


@dataclass(frozen=True)
class PrintBatch:
    session: int
    grade: int | None
    kind: str
    worksheets: tuple[Worksheet, ...]

    @property
    def relative_pdf(self) -> Path:
        name = f'initial-grade-{self.grade}' if self.kind == 'initial' else self.kind
        return Path(f'session-{self.session}') / f'{name}.pdf'

    @property
    def pages(self) -> int:
        return 2 * len(self.worksheets)


def require_table(value, location: str) -> dict:
    if not isinstance(value, dict):
        raise GenerationError(f'{location} must be a TOML table')
    return value


def problem_counts(value, location: str) -> dict[str, int]:
    counts = require_table(value, location)
    for problem, count in counts.items():
        if problem not in PROBLEMS:
            raise GenerationError(f'{location}: unknown problem {problem!r}; expected A-E')
        if type(count) is not int or count < 0:
            raise GenerationError(f'{location}.{problem} must be a nonnegative integer')
    return counts


def load_config(path: Path) -> EventConfig:
    with path.open('rb') as stream:
        try:
            data = tomllib.load(stream)
        except tomllib.TOMLDecodeError as error:
            raise GenerationError(f'{path}: {error}') from error
    unknown = set(data) - {'grades', 'sessions', 'graph_supplements', 'spares'}
    if unknown:
        raise GenerationError('Unknown event settings: ' + ', '.join(sorted(unknown)))
    grades = data.get('grades')
    if (not isinstance(grades, list) or not grades
            or any(type(grade) is not int or not 3 <= grade <= 12 for grade in grades)
            or len(set(grades)) != len(grades)):
        raise GenerationError('grades must be a nonempty list of distinct integers from 3 to 12')

    session_data = require_table(data.get('sessions'), 'sessions')
    if set(session_data) != {'1', '2'}:
        raise GenerationError('sessions must define exactly "1" and "2"')
    sessions = {}
    all_problems = []
    for number in (1, 2):
        problems = session_data[str(number)]
        if not isinstance(problems, str) or not problems or any(p not in PROBLEMS for p in problems):
            raise GenerationError(f'sessions.{number} must be a nonempty string of problem letters A-E')
        sessions[number] = tuple(problems)
        all_problems.extend(problems)
    if len(all_problems) != 5 or set(all_problems) != PROBLEMS:
        raise GenerationError('Sessions must contain each problem A-E exactly once in total')

    supplements = {}
    for grade, counts in require_table(data.get('graph_supplements', {}), 'graph_supplements').items():
        if grade not in {str(item) for item in grades}:
            raise GenerationError(f'graph_supplements: grade {grade!r} is not in grades')
        for problem, count in problem_counts(counts, f'graph_supplements.{grade}').items():
            supplements[(int(grade), problem)] = count

    spares = require_table(data.get('spares', {}), 'spares')
    if set(spares) - {'regular', 'graph'}:
        raise GenerationError('spares may contain only regular and graph tables')
    return EventConfig(
        tuple(sorted(grades)), sessions, supplements,
        problem_counts(spares.get('regular', {}), 'spares.regular'),
        problem_counts(spares.get('graph', {}), 'spares.graph'),
    )


def read_students(path: Path, grades: tuple[int, ...]) -> tuple[str, ...]:
    """Accept a one-column CSV, with an optional student_code header."""
    students = []
    seen = set()
    issues = []
    first_record = True
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream, strict=True)
        try:
            for index, row in enumerate(reader, 1):
                if not row or (len(row) == 1 and not row[0].strip()):
                    continue
                if len(row) != 1:
                    issues.append(f'roster row {index}: expected one student-code column')
                    first_record = False
                    continue
                code = row[0].strip()
                if first_record and code == 'student_code':
                    first_record = False
                    continue
                first_record = False
                if not re.fullmatch(r'[0-9]{4}', code) or code == '8888':
                    issues.append(f'roster row {index}: invalid or reserved student code {code!r}')
                elif code in seen:
                    issues.append(f'roster row {index}: duplicate student code {code}')
                elif student_grade(code) not in grades:
                    issues.append(f'roster row {index}: grade for {code} is not configured')
                else:
                    students.append(code)
                    seen.add(code)
        except csv.Error as error:
            issues.append(f'roster CSV line {reader.line_num}: {error}')
    if issues:
        raise GenerationError('\n'.join(issues))
    if not students:
        raise GenerationError('Student roster contains no codes')
    return tuple(students)


def plan_batches(
    config: EventConfig, students: tuple[str, ...] = (), *,
    spares: bool = False, session: int | None = None,
) -> list[PrintBatch]:
    """Keep every physical worksheet's two sides adjacent, within one session."""
    batches = []
    for number, problems in config.sessions.items():
        if session is not None and number != session:
            continue
        if spares:
            for paper, counts in (('regular', config.regular_spares), ('graph', config.graph_spares)):
                sheets = tuple(
                    Worksheet('8888', problem, paper, 'regular', copy)
                    for problem in problems for copy in range(1, counts.get(problem, 0) + 1)
                )
                if sheets:
                    batches.append(PrintBatch(number, None, f'spares-{paper}', sheets))
        else:
            for grade in config.grades:
                sheets = []
                for code in students:
                    if student_grade(code) != grade:
                        continue
                    for problem in problems:
                        sheets.append(Worksheet(code, problem))
                        sheets.extend(
                            Worksheet(code, problem, 'graph', 'regular', copy)
                            for copy in range(1, config.graph_supplements.get((grade, problem), 0) + 1)
                        )
                if sheets:
                    batches.append(PrintBatch(number, grade, 'initial', tuple(sheets)))
    if not batches:
        raise GenerationError('No worksheets are configured for this selection')
    return batches


def write_batch_inputs(batch: PrintBatch, directory: Path) -> None:
    """Only validated digits, problem letters, and fixed flags enter the TeX file."""
    commands = [
        f'\\Worksheet{{{sheet.student_code}}}{{{sheet.problem}}}'
        f'{{{int(sheet.front == "graph")}}}{{{int(sheet.back == "graph")}}}'
        for sheet in batch.worksheets
    ]
    (directory / 'worksheets.tex').write_text('\n'.join(commands) + '\n', encoding='utf-8')
    with (directory / 'manifest.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('worksheet', 'front_page', 'back_page', 'session', 'grade',
                         'student_code', 'problem', 'front', 'back', 'copy'))
        for index, sheet in enumerate(batch.worksheets, 1):
            writer.writerow((index, 2 * index - 1, 2 * index, batch.session,
                             batch.grade if batch.grade is not None else '',
                             sheet.student_code, sheet.problem, sheet.front, sheet.back, sheet.copy))


def compile_batch(batch: PrintBatch, directory: Path) -> Path:
    result = subprocess.run(
        ['lualatex', '-interaction=nonstopmode', '-halt-on-error', '-no-shell-escape',
         'answer_sheet.tex'],
        cwd=directory, capture_output=True, text=True, check=False,
    )
    if result.returncode:
        detail = '\n'.join((result.stdout + result.stderr).splitlines()[-25:])
        raise GenerationError(f'LuaLaTeX failed for {batch.relative_pdf}:\n{detail}')
    match = re.search(r'Output written on .*?\((\d+)\s+pages?,', result.stdout, re.DOTALL)
    if match is None or int(match[1]) != batch.pages:
        raise GenerationError(f'Unexpected page count for {batch.relative_pdf}; expected {batch.pages}')
    pdf = directory / 'answer_sheet.pdf'
    if not pdf.is_file() or pdf.stat().st_size == 0:
        raise GenerationError(f'LuaLaTeX did not produce a PDF for {batch.relative_pdf}')
    return pdf


def generate_batches(batches: list[PrintBatch], output_dir: Path, overwrite: bool = False) -> list[Path]:
    output_dir = output_dir.absolute()
    outputs = [output_dir / batch.relative_pdf for batch in batches]
    destinations = [path for pdf in outputs for path in (pdf, pdf.with_suffix('.csv'))]

    def check_existing():
        existing = [str(path) for path in destinations if path.exists()]
        if existing and not overwrite:
            raise GenerationError('Output already exists; use --overwrite to replace it: ' + ', '.join(existing))

    check_existing()
    if shutil.which('lualatex') is None:
        raise GenerationError('Required tool not found: lualatex')
    for name in ('answer_sheet.tex', 'seg7.ttf'):
        if not (SHEET_ASSETS / name).is_file():
            raise GenerationError(f'Missing sheet asset: {SHEET_ASSETS / name}')
    output_dir.mkdir(parents=True, exist_ok=True)
    # Compile all jobs before publishing any; compilation failures preserve outputs.
    with TemporaryDirectory(prefix='.generate-', dir=output_dir) as temporary:
        staged = []
        for index, batch in enumerate(batches):
            directory = Path(temporary) / str(index)
            directory.mkdir()
            for name in ('answer_sheet.tex', 'seg7.ttf'):
                shutil.copy2(SHEET_ASSETS / name, directory / name)
            write_batch_inputs(batch, directory)
            staged.append((compile_batch(batch, directory), directory / 'manifest.csv'))
        check_existing()
        for destination, (pdf, manifest) in zip(outputs, staged):
            destination.parent.mkdir(parents=True, exist_ok=True)
            pdf.replace(destination)
            manifest.replace(destination.with_suffix('.csv'))
            LOGGER.info('Created %s', destination)
    return outputs


def run_generation(
    config_path: Path, students_path: Path | None, output_dir: Path, *,
    spares: bool = False, session: int | None = None,
    plan_only: bool = False, overwrite: bool = False,
) -> None:
    config = load_config(config_path)
    if not spares and students_path is None:
        raise GenerationError('A student roster is required for initial worksheets')
    students = () if spares else read_students(students_path, config.grades)
    batches = plan_batches(config, students, spares=spares, session=session)
    for batch in batches:
        graph = sum(sheet.front == 'graph' or sheet.back == 'graph' for sheet in batch.worksheets)
        LOGGER.info('%s: %d worksheets, %d pages (%d graph worksheets)',
                    batch.relative_pdf, len(batch.worksheets), batch.pages, graph)
    LOGGER.info('Total: %d worksheets, %d pages',
                sum(len(batch.worksheets) for batch in batches), sum(batch.pages for batch in batches))
    if not plan_only:
        generate_batches(batches, output_dir, overwrite)
