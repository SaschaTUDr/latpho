"""Mutt submission with durable attempt records and conservative resume handling."""

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, TextIO
from uuid import uuid4

if __package__:
    from .student_pdfs import describe_pdf
else:
    from student_pdfs import describe_pdf

if TYPE_CHECKING:
    from .mailing import PlannedMail


LOGGER = logging.getLogger(__name__)


class MailingError(ValueError):
    pass


@dataclass
class Attempt:
    record: dict
    status: str = 'pending'


@dataclass
class DeliveryHistory:
    attempts: dict[str, Attempt] = field(default_factory=dict)
    by_student_pdf: dict[tuple[str, str], list[Attempt]] = field(default_factory=dict)


@dataclass(frozen=True)
class DeliverySummary:
    submitted: int
    failed: int
    skipped: int


def message_hash(message: 'PlannedMail') -> str:
    text = json.dumps([message.subject, message.body], ensure_ascii=False)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def action_for(history: DeliveryHistory, message: 'PlannedMail', resend: bool = False) -> str:
    attempts = history.by_student_pdf.get((message.contact.student_code, message.attachment.sha256), [])
    if not attempts:
        return 'ready'
    if resend:
        return 'resend'
    if attempts[-1].status in ('pending', 'uncertain'):
        return 'uncertain'
    if any(attempt.status == 'submitted' for attempt in attempts):
        return 'submitted'
    return 'retry'


def apply_record(history: DeliveryHistory, record: dict) -> Attempt:
    """Validate journal structure and transitions before trusting resume state."""
    if not isinstance(record, dict) or type(record.get('version')) is not int or record['version'] != 1:
        raise MailingError('Unsupported or invalid delivery log record')
    event = record.get('event')
    if event not in ('attempt', 'submitted', 'failed', 'uncertain'):
        raise MailingError('Unknown delivery log event')
    for key in ('attempt_id', 'timestamp', 'student_code', 'email', 'pdf_path',
                'pdf_sha256', 'message_sha256', 'subject'):
        if not isinstance(record.get(key), str) or not record[key]:
            raise MailingError(f'Delivery log record has no valid {key}')
    if not re.fullmatch(r'[0-9]{4}', record['student_code']):
        raise MailingError('Invalid student code in delivery log')
    for key in ('pdf_sha256', 'message_sha256'):
        if not re.fullmatch(r'[0-9a-f]{64}', record[key]):
            raise MailingError(f'Invalid {key} in delivery log')
    if type(record.get('resend')) is not bool:
        raise MailingError('Invalid resend flag in delivery log')
    key = record['student_code'], record['pdf_sha256']
    attempt_id = record['attempt_id']
    attempts = history.by_student_pdf.get(key, [])
    if event == 'attempt':
        if attempt_id in history.attempts:
            raise MailingError('Duplicate attempt ID in delivery log')
        if attempts and not record['resend']:
            if attempts[-1].status in ('pending', 'uncertain') or any(a.status == 'submitted' for a in attempts):
                raise MailingError('Delivery log repeats a submitted or uncertain attempt without resend')
        attempt = Attempt(record)
        history.attempts[attempt_id] = attempt
        history.by_student_pdf.setdefault(key, []).append(attempt)
        return attempt
    attempt = history.attempts.get(attempt_id)
    if attempt is None or attempt.status != 'pending':
        raise MailingError('Delivery log result has no matching unfinished attempt')
    for name in ('student_code', 'email', 'pdf_path', 'pdf_sha256', 'message_sha256', 'subject', 'resend'):
        if record[name] != attempt.record[name]:
            raise MailingError('Delivery log result does not match its attempt')
    if 'returncode' not in record or not isinstance(record.get('detail'), str):
        raise MailingError('Delivery log result has no return code or diagnostic field')
    code = record.get('returncode')
    if code is not None and type(code) is not int:
        raise MailingError('Invalid return code in delivery log')
    if event == 'submitted' and code != 0:
        raise MailingError('Submitted event must have return code zero')
    if event == 'failed' and code is not None and code <= 0:
        raise MailingError('Failed event must have a positive return code or an execution error')
    if event == 'uncertain' and code is not None and code >= 0:
        raise MailingError('Uncertain event must describe interruption or timeout')
    attempt.status = event
    return attempt


def parse_history(stream: TextIO) -> DeliveryHistory:
    history = DeliveryHistory()
    for index, line in enumerate(stream, 1):
        if not line.strip():
            continue
        try:
            if not line.endswith('\n'):
                raise MailingError('Incomplete last record; review the log before retrying')
            apply_record(history, json.loads(line))
        except (ValueError, TypeError) as error:
            raise MailingError(f'Delivery log line {index}: {error}') from error
    return history


def lock_log(stream: TextIO, exclusive: bool) -> None:
    try:
        fcntl.flock(stream, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
    except BlockingIOError as error:
        raise MailingError('Delivery log is in use by another mailing run') from error


def read_history(path: Path) -> DeliveryHistory:
    """Read resume state without creating a log or its parent directory."""
    if not path.exists():
        return DeliveryHistory()
    with path.open(encoding='utf-8') as stream:
        lock_log(stream, exclusive=False)
        return parse_history(stream)


@contextmanager
def open_delivery_log(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, 'a+', encoding='utf-8') as stream:
        lock_log(stream, exclusive=True)
        stream.seek(0)
        history = parse_history(stream)
        yield stream, history


def append_record(stream: TextIO, history: DeliveryHistory, record: dict) -> Attempt:
    attempt = apply_record(history, record)
    stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + '\n')
    stream.flush()
    os.fsync(stream.fileno())
    return attempt


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def submit_messages(
    messages: tuple['PlannedMail', ...], log_path: Path, *, resend: bool = False,
    mutt_config: Path | None = None, timeout: float = 120,
) -> DeliverySummary:
    if not math.isfinite(timeout) or timeout <= 0:
        raise MailingError('Mail timeout must be finite and positive')
    if any(not message.subject or not message.body for message in messages):
        raise MailingError('Sending requires rendered subjects and bodies')
    if mutt_config is not None:
        mutt_config = mutt_config.absolute()
        if not mutt_config.is_file():
            raise MailingError(f'Mutt configuration file does not exist: {mutt_config}')
    submitted = failed = skipped = 0
    with open_delivery_log(log_path) as (stream, history):
        uncertain = [message.contact.student_code for message in messages
                     if action_for(history, message, resend) == 'uncertain']
        if uncertain:
            raise MailingError('Uncertain previous outcomes for ' + ', '.join(uncertain)
                               + '; review the transport/log before using --only and --resend')
        pending = [message for message in messages if action_for(history, message, resend) != 'submitted']
        mutt = shutil.which('mutt') if pending else None
        if pending and mutt is None:
            raise MailingError('Required mail program not found: mutt')
        for message in messages:
            contact, pdf = message.contact, message.attachment
            if action_for(history, message, resend) == 'submitted':
                prior = next(attempt for attempt in reversed(history.by_student_pdf[(contact.student_code, pdf.sha256)])
                             if attempt.status == 'submitted')
                LOGGER.info('Skipped %s: already submitted to %s', contact.student_code, prior.record['email'])
                if prior.record['email'] != contact.email or prior.record['message_sha256'] != message_hash(message):
                    LOGGER.warning('%s: recipient/message changed; use --resend if another submission is intended', contact.student_code)
                skipped += 1
                continue
            with TemporaryDirectory(prefix='vfo-mail-') as directory:
                attachment = Path(directory) / pdf.pdf_path.name
                try:
                    shutil.copyfile(pdf.pdf_path, attachment)
                    snapshot = describe_pdf(contact.student_code, attachment)
                except (ValueError, OSError) as error:
                    raise MailingError(f'Cannot prepare PDF for {contact.student_code}: {error}') from error
                if snapshot.sha256 != pdf.sha256:
                    raise MailingError(f'PDF changed before submission for {contact.student_code}; regenerate the batch')
                record = {
                    'version': 1, 'event': 'attempt', 'attempt_id': uuid4().hex,
                    'timestamp': timestamp(), 'student_code': contact.student_code,
                    'email': contact.email, 'pdf_path': str(pdf.pdf_path),
                    'pdf_sha256': pdf.sha256, 'message_sha256': message_hash(message),
                    'subject': message.subject, 'resend': resend,
                }
                append_record(stream, history, record)
                command = [mutt]
                if mutt_config is not None:
                    command.extend(['-F', str(mutt_config)])
                command.extend(['-e', 'set charset=utf-8', '-e', 'set sendmail_wait=0',
                                '-s', message.subject, '-a', str(attachment), '--', contact.email])
                outcome, returncode, detail = 'failed', None, ''
                interrupted = False
                try:
                    result = subprocess.run(command, input=message.body, encoding='utf-8', errors='replace',
                                            capture_output=True, timeout=timeout, check=False)
                    returncode = result.returncode
                    outcome = 'submitted' if returncode == 0 else 'uncertain' if returncode < 0 else 'failed'
                    detail = (result.stderr or result.stdout).strip()[:2000]
                except OSError as error:
                    detail = str(error)
                except subprocess.TimeoutExpired:
                    outcome, detail = 'uncertain', f'Mutt timed out after {timeout} seconds'
                except KeyboardInterrupt:
                    outcome, detail, interrupted = 'uncertain', 'Interrupted while Mutt was running', True
                append_record(stream, history, {
                    **record, 'event': outcome, 'timestamp': timestamp(),
                    'returncode': returncode, 'detail': detail,
                })
                if outcome == 'uncertain':
                    raise MailingError(f'{contact.student_code}: {detail or "Mutt was terminated"}; '
                                       'outcome uncertain, review before retrying'
                                       + (' (interrupted)' if interrupted else ''))
                if outcome == 'submitted':
                    submitted += 1
                    LOGGER.info('Submitted %s to Mutt for %s', contact.student_code, contact.email)
                else:
                    failed += 1
                    LOGGER.error('Mutt failed for %s: %s', contact.student_code, detail or f'exit {returncode}')
    return DeliverySummary(submitted, failed, skipped)
