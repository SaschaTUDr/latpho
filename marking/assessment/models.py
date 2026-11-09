"""Independent assessments and explicit access scopes for one Olympiad."""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models


GRADES = [(grade, str(grade)) for grade in range(9, 13)]
GRADE_PREFIX = {9: '9', 10: '0', 11: '1', 12: '2'}
CENT = Decimal('0.01')


class Problem(models.Model):
    grade = models.PositiveSmallIntegerField(choices=GRADES)
    letter = models.CharField(max_length=1, choices=[(letter, letter) for letter in 'ABCDE'])
    title = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ['grade', 'letter']
        constraints = [models.UniqueConstraint(fields=['grade', 'letter'], name='unique_grade_problem')]

    def __str__(self):
        return f'Grade {self.grade} · Problem {self.letter}'

    def students(self):
        return Student.objects.filter(code__startswith=GRADE_PREFIX[self.grade])

    def marking_started(self):
        return Assessment.objects.filter(assignment__problem=self).exists()

    def clean(self):
        if self.pk and self.marking_started():
            old = Problem.objects.get(pk=self.pk)
            if (self.grade, self.letter) != (old.grade, old.letter):
                raise ValidationError('Grade and problem letter cannot change after marking starts.')


class Subtask(models.Model):
    problem = models.ForeignKey(Problem, on_delete=models.PROTECT, related_name='subtasks')
    label = models.CharField(max_length=40)
    position = models.PositiveSmallIntegerField(default=1)
    maximum = models.DecimalField(max_digits=6, decimal_places=2, validators=[MinValueValidator(CENT)])
    increment = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal('0.50'),
                                    validators=[MinValueValidator(CENT)])

    class Meta:
        ordering = ['position', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['problem', 'label'], name='unique_subtask_label'),
            models.CheckConstraint(condition=models.Q(maximum__gt=0), name='positive_subtask_maximum'),
            models.CheckConstraint(condition=models.Q(increment__gt=0), name='positive_subtask_increment'),
        ]

    def __str__(self):
        return f'{self.problem} · {self.label}'

    def clean(self):
        if self.maximum is not None and self.increment is not None and self.increment > 0:
            if self.maximum % self.increment:
                raise ValidationError('Maximum mark must be a multiple of the increment.')
        old_problem_id = None
        if self.pk:
            old_problem_id = Subtask.objects.filter(pk=self.pk).values_list('problem_id', flat=True).first()
        if Assessment.objects.filter(assignment__problem_id__in=[self.problem_id, old_problem_id]).exists():
            raise ValidationError('Subtasks cannot change after marking starts for this problem.')


class Student(models.Model):
    code = models.CharField(primary_key=True, max_length=4,
                            validators=[RegexValidator(r'^[0129][0-9]{3}$',
                                                       'Use a four-digit code for grades 9–12.')])

    class Meta:
        ordering = ['code']

    @property
    def grade(self):
        digit = int(self.code[0])
        return digit if digit > 2 else digit + 10

    def __str__(self):
        return self.code


class MarkerAssignment(models.Model):
    problem = models.ForeignKey(Problem, on_delete=models.PROTECT, related_name='assignments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='marker_assignments')
    slot = models.CharField(max_length=1, choices=[('A', 'Marker A'), ('B', 'Marker B')])

    class Meta:
        ordering = ['slot']
        constraints = [
            models.UniqueConstraint(fields=['problem', 'slot'], name='unique_marker_slot'),
            models.UniqueConstraint(fields=['problem', 'user'], name='distinct_problem_markers'),
        ]

    def clean(self):
        if self.pk and self.assessments.exists():
            old = MarkerAssignment.objects.get(pk=self.pk)
            if (self.problem_id, self.user_id, self.slot) != (old.problem_id, old.user_id, old.slot):
                raise ValidationError('An assignment with assessments cannot be reassigned.')

    def __str__(self):
        return f'{self.problem} · Marker {self.slot}: {self.user}'


class GradeCoordinator(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='coordinated_grades')
    grade = models.PositiveSmallIntegerField(choices=GRADES)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'grade'], name='unique_coordinator_grade')]

    def __str__(self):
        return f'{self.user} · Grade {self.grade}'


class Organiser(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='organiser_access')

    def __str__(self):
        return str(self.user)


class Assessment(models.Model):
    assignment = models.ForeignKey(MarkerAssignment, on_delete=models.PROTECT, related_name='assessments')
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='assessments')
    version = models.PositiveIntegerField(default=0)
    submitted_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['assignment', 'student'], name='unique_student_assessment')]

    def __str__(self):
        return f'{self.student} · {self.assignment}'


class Mark(models.Model):
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name='marks')
    subtask = models.ForeignKey(Subtask, on_delete=models.PROTECT)
    value = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    no_submission = models.BooleanField(default=False)
    comment = models.TextField(blank=True, max_length=2000)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['assessment', 'subtask'], name='unique_assessment_subtask'),
            models.CheckConstraint(condition=models.Q(value__gte=0) | models.Q(value__isnull=True), name='nonnegative_mark'),
            models.CheckConstraint(condition=models.Q(no_submission=False) | models.Q(value__isnull=True),
                                   name='no_submission_has_no_mark'),
        ]


class AssessmentRevision(models.Model):
    assessment = models.ForeignKey(Assessment, on_delete=models.PROTECT, related_name='revisions')
    number = models.PositiveIntegerField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)
    submitted = models.BooleanField(default=False)
    action = models.CharField(max_length=10, default='save', choices=[
        ('save', 'Draft saved'), ('submit', 'Submitted'), ('reopen', 'Reopened'),
    ])
    reason = models.TextField(blank=True, max_length=1000)
    marks = models.JSONField()

    class Meta:
        ordering = ['-number']
        constraints = [models.UniqueConstraint(fields=['assessment', 'number'], name='unique_assessment_revision')]
