"""All visibility checks are enforced on the server, including direct URLs."""

from django.db.models import Q

from .models import Organiser, Problem


def is_organiser(user):
    return user.is_active and (user.is_superuser or Organiser.objects.filter(user=user).exists())


def can_oversee(user, problem):
    return user.is_active and (is_organiser(user) or user.coordinated_grades.filter(grade=problem.grade).exists())


def visible_problems(user):
    if is_organiser(user):
        return Problem.objects.all()
    return Problem.objects.filter(
        Q(assignments__user=user) | Q(grade__in=user.coordinated_grades.values('grade')),
    ).distinct()
