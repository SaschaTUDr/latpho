"""Prepare personalized previews and explicitly requested Mutt submissions."""

from collections import defaultdict
import csv
from dataclasses import dataclass, replace
import logging
from pathlib import Path
from string import Formatter
import sys

if __package__:
    from .contacts import StudentContact, has_control_characters, read_contacts
    from .delivery import MailingError, action_for, read_history, submit_messages
    from .scan_csv import CsvValidationError
    from .student_pdfs import StudentPdf, read_manifest
else:
    from contacts import StudentContact, has_control_characters, read_contacts
    from delivery import MailingError, action_for, read_history, submit_messages
    from scan_csv import CsvValidationError
    from student_pdfs import StudentPdf, read_manifest


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlannedMail:
    contact: StudentContact
    attachment: StudentPdf
    subject: str | None = None
    body: str | None = None


@dataclass(frozen=True)
class MailingPlan:
    messages: tuple[PlannedMail, ...]
    excluded_contacts: tuple[StudentContact, ...]
    shared_addresses: dict[str, tuple[str, ...]]


def prepare_mailing(contacts_path: str | Path, manifest_path: str | Path) -> MailingPlan:
    contacts = read_contacts(contacts_path)
    pdfs = read_manifest(manifest_path)
    missing = [f'No contact for student code {pdf.student_code}'
               for pdf in pdfs if pdf.student_code not in contacts]
    if missing:
        raise CsvValidationError(missing)
    messages = tuple(PlannedMail(contacts[pdf.student_code], pdf) for pdf in pdfs)
    selected = {pdf.student_code for pdf in pdfs}
    excluded = tuple(contact for code, contact in contacts.items() if code not in selected)
    addresses = defaultdict(list)
    for message in messages:
        addresses[message.contact.email.casefold()].append(message.contact.student_code)
    shared = {email: tuple(codes) for email, codes in addresses.items() if len(codes) > 1}
    return MailingPlan(messages, excluded, shared)


def select_students(plan: MailingPlan, only: list[str] | None) -> MailingPlan:
    if only is None:
        return plan
    selected = set(only)
    available = {message.contact.student_code for message in plan.messages}
    if not selected or len(selected) != len(only) or selected - available:
        raise MailingError('--only must contain distinct student codes present in the selected batch')
    return replace(plan, messages=tuple(message for message in plan.messages
                                        if message.contact.student_code in selected),
                   shared_addresses={email: tuple(code for code in codes if code in selected)
                                     for email, codes in plan.shared_addresses.items()
                                     if len(set(codes) & selected) > 1})


def render_messages(plan: MailingPlan, subject: str, body: str) -> MailingPlan:
    allowed = {'student_code', 'family_name', 'given_name', 'email', 'pdf_name', 'problems'}
    try:
        for template in (subject, body):
            for _, name, specification, conversion in Formatter().parse(template):
                if name is not None and (name not in allowed or specification or conversion):
                    raise MailingError(f'Unsupported template field: {name!r}; use simple named placeholders')
        messages = []
        for message in plan.messages:
            contact, pdf = message.contact, message.attachment
            values = {name: getattr(contact, name) for name in ('student_code', 'family_name', 'given_name', 'email')}
            values.update(pdf_name=pdf.pdf_path.name, problems=pdf.pdf_path.stem.split('-', 1)[1])
            rendered_subject = subject.format_map(values)
            rendered_body = body.format_map(values)
            if not rendered_subject.strip() or has_control_characters(rendered_subject):
                raise MailingError('Subject must be nonempty and contain no control characters')
            if not rendered_body.strip() or '\0' in rendered_body:
                raise MailingError('Message body must be nonempty and contain no null characters')
            if not rendered_body.endswith('\n'):
                rendered_body += '\n'
            messages.append(replace(message, subject=rendered_subject.strip(), body=rendered_body))
    except ValueError as error:
        raise MailingError(f'Invalid message template: {error}') from error
    return replace(plan, messages=tuple(messages))


def report_selection(plan: MailingPlan) -> None:
    for contact in plan.excluded_contacts:
        LOGGER.info('Excluded (no PDF in selected batch): %s %s %s',
                    contact.student_code, contact.given_name, contact.family_name)
    for email, codes in plan.shared_addresses.items():
        LOGGER.warning('Shared email address %s for student codes %s; review this match', email, ', '.join(codes))


def write_preview(plan: MailingPlan, log_path: Path | None = None, resend: bool = False) -> None:
    history = read_history(log_path) if log_path is not None else None
    rendered = bool(plan.messages and plan.messages[0].subject is not None)
    writer = csv.writer(sys.stdout, lineterminator='\n')
    columns = ['student_code', 'family_name', 'given_name', 'email', 'pdf_path', 'size_bytes', 'sha256']
    if rendered:
        columns.extend(('subject', 'body'))
    if history is not None:
        columns.append('status')
    writer.writerow(columns)
    for message in plan.messages:
        contact, pdf = message.contact, message.attachment
        row = [contact.student_code, contact.family_name, contact.given_name,
               contact.email, str(pdf.pdf_path), pdf.size_bytes, pdf.sha256]
        if rendered:
            row.extend((message.subject, message.body))
        if history is not None:
            row.append(action_for(history, message, resend))
        writer.writerow(row)
    LOGGER.info('Preview only: %d recipients, %d bytes of attachments; no messages sent',
                len(plan.messages), sum(message.attachment.size_bytes for message in plan.messages))
    report_selection(plan)


def preview_mailing(contacts_path: Path, manifest_path: Path) -> None:
    write_preview(prepare_mailing(contacts_path, manifest_path))


def run_mailing(
    contacts_path: Path, manifest_path: Path, *, subject: str | None = None,
    body_path: Path | None = None, log_path: Path | None = None,
    send: bool = False, resend: bool = False, only: list[str] | None = None,
    mutt_config: Path | None = None, timeout: float = 120,
) -> int:
    if (subject is None) != (body_path is None):
        raise MailingError('Provide --subject and --body together')
    if send and (subject is None or body_path is None or log_path is None):
        raise MailingError('Sending requires --subject, --body, and --log')
    if resend and log_path is None:
        raise MailingError('--resend requires --log')
    plan = select_students(prepare_mailing(contacts_path, manifest_path), only)
    if body_path is not None:
        plan = render_messages(plan, subject, body_path.read_text(encoding='utf-8-sig'))
    if not send:
        write_preview(plan, log_path, resend)
        return 0
    report_selection(plan)
    summary = submit_messages(plan.messages, log_path, resend=resend, mutt_config=mutt_config, timeout=timeout)
    LOGGER.info('Mail run: %d submitted, %d failed, %d already submitted/skipped',
                summary.submitted, summary.failed, summary.skipped)
    return 1 if summary.failed else 0
