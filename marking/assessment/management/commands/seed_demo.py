"""Create an explicitly synthetic Olympiad in an empty database."""

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from assessment.models import GradeCoordinator, GRADE_PREFIX, MarkerAssignment, Organiser, Problem, Student, Subtask


class Command(BaseCommand):
    help = 'Create 20 problems, 40 markers, 4 coordinators and an organiser in an empty demo database.'

    def add_arguments(self, parser):
        parser.add_argument('--password', required=True, help='initial password for all synthetic demo accounts')
        parser.add_argument('--students', type=int, default=12, help='total synthetic students, 1–150; default 12')

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        if User.objects.exists() or Student.objects.exists() or Problem.objects.exists():
            raise CommandError('Demo seeding requires an empty database; existing accounts and records were kept.')
        if not 1 <= options['students'] <= 150:
            raise CommandError('--students must be between 1 and 150.')
        try:
            validate_password(options['password'])
        except ValidationError as error:
            raise CommandError('; '.join(error.messages)) from error
        for index in range(options['students']):
            grade = 9 + index % 4
            Student.objects.create(code=f'{GRADE_PREFIX[grade]}{index // 4 + 1:03d}')
        for grade in range(9, 13):
            coordinator = User.objects.create_user(f'coordinator{grade}', password=options['password'])
            GradeCoordinator.objects.create(user=coordinator, grade=grade)
            for letter in 'ABCDE':
                problem = Problem.objects.create(grade=grade, letter=letter, title='Example problem')
                for position, maximum in enumerate(('3.00', '4.00', '3.00'), 1):
                    Subtask.objects.create(problem=problem, label=f'{letter}{position}', position=position,
                                           maximum=maximum, increment='0.50')
                for slot in 'AB':
                    marker = User.objects.create_user(f'g{grade}-{letter.lower()}-{slot.lower()}',
                                                      password=options['password'])
                    MarkerAssignment.objects.create(problem=problem, user=marker, slot=slot)
        organiser = User.objects.create_superuser('organiser', password=options['password'])
        Organiser.objects.create(user=organiser)
        self.stdout.write(self.style.SUCCESS(f'Created {options["students"]} synthetic students and 45 accounts.'))
        self.stdout.write('Markers: g9-a-a, g9-a-b, …, g12-e-b. Coordinators: coordinator9, …, coordinator12.')
        self.stdout.write('Configuration account: organiser. All use the password supplied to this command.')
