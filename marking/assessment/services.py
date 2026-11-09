"""Transactional entry with revision checks and retained assessment snapshots."""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import Assessment, AssessmentRevision, Mark
from .permissions import can_oversee


class EditConflict(Exception):
    pass


def assessment_snapshot(assessment):
    return [{
        'label': mark.subtask.label, 'value': str(mark.value) if mark.value is not None else None,
        'comment': mark.comment, 'no_submission': mark.no_submission,
    } for mark in assessment.marks.select_related('subtask').order_by('subtask__position', 'subtask__pk')]


@transaction.atomic
def save_assessment(*, assignment, student, author, version, entries, submit=False):
    if not author.is_active or assignment.user_id != author.pk:
        raise PermissionDenied('Only the assigned marker can enter this assessment.')
    if student.grade != assignment.problem.grade:
        raise ValidationError('Student and problem grades do not match.')
    subtasks = list(assignment.problem.subtasks.all())
    if not subtasks:
        raise ValidationError('Configure subtasks before entering marks.')
    if set(entries) != {subtask.pk for subtask in subtasks}:
        raise ValidationError('The subtask list has changed. Reload the assessment.')
    for subtask in subtasks:
        entry = entries[subtask.pk]
        value = entry['value']
        no_submission = entry.get('no_submission', False)
        if not isinstance(no_submission, bool) or (no_submission and value is not None):
            raise ValidationError(f'{subtask.label}: no submission cannot have a numeric mark.')
        if value is not None:
            try:
                valid = (isinstance(value, Decimal) and value.is_finite()
                         and 0 <= value <= subtask.maximum and value % subtask.increment == 0)
            except InvalidOperation:
                valid = False
            if not valid:
                raise ValidationError(f'{subtask.label}: invalid mark or increment.')
        elif submit and not no_submission:
            raise ValidationError('Enter a mark or tick No submission for every subtask before submitting.')
        if not isinstance(entry['comment'], str) or len(entry['comment']) > 2000:
            raise ValidationError(f'{subtask.label}: comments must contain at most 2000 characters.')

    assessment, _ = Assessment.objects.get_or_create(assignment=assignment, student=student)
    now = timezone.now()
    changed = Assessment.objects.filter(pk=assessment.pk, version=version, submitted_at__isnull=True).update(
        version=F('version') + 1, updated_at=now, submitted_at=now if submit else None,
    )
    if not changed:
        raise EditConflict('This assessment was saved or submitted elsewhere. Your changes were not saved. '
                           'Copy any notes you need, then reload to review the current version.')
    for subtask in subtasks:
        entry = entries[subtask.pk]
        Mark.objects.update_or_create(assessment=assessment, subtask=subtask, defaults={
            'value': entry['value'], 'comment': entry['comment'],
            'no_submission': entry.get('no_submission', False),
        })
    AssessmentRevision.objects.create(assessment=assessment, number=version + 1, author=author,
                                      submitted=submit, action='submit' if submit else 'save',
                                      marks=assessment_snapshot(assessment))
    assessment.refresh_from_db()
    return assessment


@transaction.atomic
def reopen_assessment(*, assessment, author, version, reason):
    if not can_oversee(author, assessment.assignment.problem):
        raise PermissionDenied('Only a coordinator for this grade or an organiser can reopen this assessment.')
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        raise ValidationError('Enter a reason for reopening (at most 1000 characters).')
    changed = Assessment.objects.filter(pk=assessment.pk, version=version, submitted_at__isnull=False).update(
        version=F('version') + 1, updated_at=timezone.now(), submitted_at=None,
    )
    if not changed:
        raise EditConflict('This assessment changed or has already been reopened. Reload to review its current state.')
    AssessmentRevision.objects.create(
        assessment=assessment, number=version + 1, author=author, submitted=False,
        action='reopen', reason=reason.strip(), marks=assessment_snapshot(assessment),
    )
    assessment.refresh_from_db()
    return assessment
