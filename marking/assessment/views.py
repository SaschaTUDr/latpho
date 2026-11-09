from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .forms import AssessmentForm, ReopenForm
from .models import Assessment, MarkerAssignment
from .permissions import can_oversee, visible_problems
from .services import EditConflict, reopen_assessment, save_assessment


@never_cache
@login_required
@require_http_methods(['GET'])
def dashboard(request):
    cards = []
    for problem in visible_problems(request.user).prefetch_related('subtasks', 'assignments__user'):
        oversight = can_oversee(request.user, problem)
        assessments = Assessment.objects.filter(assignment__problem=problem)
        assignments = list(problem.assignments.all())
        if not oversight:
            assessments = assessments.filter(assignment__user=request.user)
            assignments = [item for item in assignments if item.user_id == request.user.pk]
        cards.append({
            'problem': problem, 'oversight': oversight,
            'submitted': assessments.filter(submitted_at__isnull=False).count(),
            'expected': problem.students().count() * len(assignments),
            'maximum': sum((task.maximum for task in problem.subtasks.all()), Decimal(0)),
        })
    return render(request, 'assessment/dashboard.html', {'cards': cards})


@never_cache
@login_required
@require_http_methods(['GET'])
def problem_detail(request, problem_id):
    problem = get_object_or_404(visible_problems(request.user), pk=problem_id)
    oversight = can_oversee(request.user, problem)
    assignments = list(problem.assignments.select_related('user'))
    if not oversight:
        assignments = [item for item in assignments if item.user_id == request.user.pk]
    assessments = {
        (item.student_id, item.assignment_id): item
        for item in Assessment.objects.filter(assignment__in=assignments)
    }
    rows = []
    for student in problem.students():
        cells = []
        for assignment in assignments:
            assessment = assessments.get((student.pk, assignment.pk))
            status = 'Submitted' if assessment and assessment.submitted_at else 'Draft' if assessment else 'Not started'
            cells.append({'assignment': assignment, 'status': status})
        rows.append({'student': student, 'cells': cells})
    return render(request, 'assessment/problem.html', {
        'problem': problem, 'assignments': assignments, 'rows': rows, 'oversight': oversight,
        'subtasks': problem.subtasks.all(),
    })


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def assessment_detail(request, assignment_id, student_code):
    assignment = get_object_or_404(MarkerAssignment.objects.select_related('problem', 'user'), pk=assignment_id)
    own = assignment.user_id == request.user.pk
    if not own and not can_oversee(request.user, assignment.problem):
        raise PermissionDenied
    student = get_object_or_404(assignment.problem.students(), pk=student_code)
    assessment = Assessment.objects.filter(assignment=assignment, student=student).first()
    subtasks = list(assignment.problem.subtasks.all())
    marks = {mark.subtask_id: mark for mark in assessment.marks.all()} if assessment else {}
    editable = own and (assessment is None or assessment.submitted_at is None) and bool(subtasks)
    status = 200
    form = AssessmentForm(subtasks=subtasks, marks=marks, version=assessment.version if assessment else 0)
    if request.method == 'POST':
        if not own:
            raise PermissionDenied('Oversight access does not allow changing a marker’s assessment.')
        if not editable:
            return render(request, 'assessment/locked.html', {'assignment': assignment, 'student': student}, status=409)
        action = request.POST.get('action')
        if action not in ('save', 'submit', 'edit'):
            raise PermissionDenied('Unknown assessment action.')
        form = AssessmentForm(request.POST, subtasks=subtasks)
        if form.is_valid():
            try:
                entries = form.mark_entries()
                if action == 'submit' and any(
                    entry['value'] is None and not entry['no_submission'] for entry in entries.values()
                ):
                    raise ValidationError('Enter a mark or tick No submission for every subtask before submitting.')
                if action == 'submit' and request.POST.get('confirm_submission') != 'yes':
                    return render(request, 'assessment/confirm_submission.html', {
                        'form': form, 'student': student, 'assignment': assignment,
                        'review_rows': [{'label': task.label, **entries[task.pk]} for task in subtasks],
                    })
                if action != 'edit':
                    save_assessment(assignment=assignment, student=student, author=request.user,
                                    version=form.cleaned_data['version'], entries=entries,
                                    submit=action == 'submit')
            except EditConflict as error:
                form.add_error(None, str(error))
                status = 409
            except ValidationError as error:
                form.add_error(None, error)
                status = 400
            else:
                if action != 'edit':
                    messages.success(request, 'Assessment submitted.' if action == 'submit' else 'Draft saved.')
                    return redirect('assessment', assignment_id=assignment.pk, student_code=student.pk)
        else:
            status = 400

    display_rows = [{'subtask': task, 'mark': marks.get(task.pk)} for task in subtasks]
    values = [mark.value for mark in marks.values() if mark.value is not None]
    total = sum(values, Decimal(0)) if values else None
    revisions = assessment.revisions.select_related('author') if assessment else []
    return render(request, 'assessment/entry.html', {
        'assignment': assignment, 'problem': assignment.problem, 'student': student,
        'assessment': assessment, 'editable': editable, 'own': own, 'form': form,
        'can_reopen': bool(assessment and assessment.submitted_at and can_oversee(request.user, assignment.problem)),
        'display_rows': display_rows, 'total': total, 'revisions': revisions,
        'maximum': sum((task.maximum for task in subtasks), Decimal(0)),
    }, status=status)


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def assessment_reopen(request, assignment_id, student_code):
    assignment = get_object_or_404(MarkerAssignment.objects.select_related('problem', 'user'), pk=assignment_id)
    if not can_oversee(request.user, assignment.problem):
        raise PermissionDenied
    assessment = get_object_or_404(Assessment.objects.select_related('student'), assignment=assignment,
                                   student_id=student_code)
    form = ReopenForm(request.POST if request.method == 'POST' else None,
                      initial={'version': assessment.version})
    status = 200
    if request.method == 'POST':
        if form.is_valid():
            try:
                reopen_assessment(assessment=assessment, author=request.user,
                                  version=form.cleaned_data['version'], reason=form.cleaned_data['reason'])
            except EditConflict as error:
                form.add_error(None, str(error))
                status = 409
            except ValidationError as error:
                form.add_error(None, error)
                status = 400
            else:
                messages.success(request, 'Assessment reopened. The assigned marker can edit it again.')
                return redirect('assessment', assignment_id=assignment.pk, student_code=student_code)
        else:
            status = 400
    return render(request, 'assessment/reopen.html', {
        'form': form, 'assessment': assessment, 'assignment': assignment,
    }, status=status)
