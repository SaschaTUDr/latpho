"""Real requests and database changes for the independent-marking prototype."""

from decimal import Decimal
from html.parser import HTMLParser
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import Assessment, AssessmentRevision, GradeCoordinator, MarkerAssignment, Mark, Organiser, Problem, Student, Subtask
from .services import EditConflict, reopen_assessment, save_assessment


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MarkingCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.marker_a = User.objects.create_user('marker-a', password='Test-password-2026!')
        cls.marker_b = User.objects.create_user('marker-b', password='Test-password-2026!')
        cls.other_marker = User.objects.create_user('other-marker', password='Test-password-2026!')
        cls.coordinator = User.objects.create_user('coordinator', password='Test-password-2026!')
        cls.organiser = User.objects.create_user('organiser', password='Test-password-2026!')
        cls.admin = User.objects.create_superuser('admin', password='Test-password-2026!')
        cls.problem = Problem.objects.create(grade=9, letter='A')
        cls.other_problem = Problem.objects.create(grade=9, letter='B')
        cls.other_grade = Problem.objects.create(grade=10, letter='A')
        cls.task_1 = Subtask.objects.create(problem=cls.problem, label='A1', maximum='3.00', increment='0.50')
        cls.task_2 = Subtask.objects.create(problem=cls.problem, label='A2', position=2, maximum='4.00', increment='0.25')
        cls.assignment_a = MarkerAssignment.objects.create(problem=cls.problem, user=cls.marker_a, slot='A')
        cls.assignment_b = MarkerAssignment.objects.create(problem=cls.problem, user=cls.marker_b, slot='B')
        cls.assignment_other = MarkerAssignment.objects.create(problem=cls.other_problem, user=cls.other_marker, slot='A')
        GradeCoordinator.objects.create(user=cls.coordinator, grade=9)
        Organiser.objects.create(user=cls.organiser)
        cls.student = Student.objects.create(code='9001')
        cls.student_2 = Student.objects.create(code='9002')
        cls.student_10 = Student.objects.create(code='0001')

    def url(self, assignment=None, student=None):
        return reverse('assessment', args=[(assignment or self.assignment_a).pk, (student or self.student).pk])

    def payload(self, version=0, first='1.50', second='', comment='', action='save', confirmed=True,
                absent_first=False, absent_second=False):
        return {'version': version, 'action': action, 'confirm_submission': 'yes' if confirmed else '',
                f'mark_{self.task_1.pk}': first, f'mark_{self.task_2.pk}': second,
                f'no_submission_{self.task_1.pk}': absent_first, f'no_submission_{self.task_2.pk}': absent_second,
                f'comment_{self.task_1.pk}': comment, f'comment_{self.task_2.pk}': ''}

    def save(self, assignment=None, version=0, submit=False, first='1.50', second=None, comment=''):
        assignment = assignment or self.assignment_a
        return save_assessment(
            assignment=assignment, student=self.student, author=assignment.user,
            version=version, submit=submit,
            entries={self.task_1.pk: {'value': Decimal(first) if first is not None else None, 'comment': comment},
                     self.task_2.pk: {'value': Decimal(second) if second is not None else None, 'comment': ''}},
        )


class AccessTests(MarkingCase):
    def test_anonymous_requests_redirect_and_do_not_create_assessments(self):
        for url in (reverse('dashboard'), reverse('problem', args=[self.problem.pk]), self.url()):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn('/accounts/login/', response.url)
        self.assertFalse(Assessment.objects.exists())

    def test_login_logout_and_no_open_redirect(self):
        response = self.client.post(reverse('login'), {'username': 'marker-a', 'password': 'Test-password-2026!',
                                                     'next': 'https://example.org/steal'})
        self.assertRedirects(response, reverse('dashboard'))
        self.assertEqual(self.client.get(reverse('logout')).status_code, 405)
        self.assertRedirects(self.client.post(reverse('logout')), reverse('login'))
        self.assertTrue(self.client.login(username='marker-a', password='Test-password-2026!'))

    def test_markers_and_coordinators_cannot_change_passwords_by_direct_urls(self):
        password_data = {'old_password': 'Test-password-2026!', 'new_password1': 'Changed-password-2026!',
                         'new_password2': 'Changed-password-2026!'}
        for user in (self.marker_a, self.coordinator):
            # Staff status alone must not grant access to account management.
            user.is_staff = True
            user.save()
            self.client.force_login(user)
            with self.subTest(user=user):
                dashboard = self.client.get(reverse('dashboard'))
                self.assertNotContains(dashboard, '/accounts/password/')
                self.assertNotContains(dashboard, '>Password</a>')
                for url in ('/accounts/password/', '/accounts/password/done/'):
                    self.assertEqual(self.client.get(url).status_code, 404)
                    self.assertEqual(self.client.post(url, password_data).status_code, 404)
                for url in (reverse('admin:password_change'), reverse('admin:password_change_done'),
                            reverse('admin:auth_user_password_change', args=[user.pk])):
                    self.assertEqual(self.client.get(url).status_code, 302)
                    self.assertEqual(self.client.post(url, password_data).status_code, 302)
                self.assertEqual(self.client.get(reverse('admin:auth_user_changelist')).status_code, 302)
                user.refresh_from_db()
                self.assertTrue(user.check_password('Test-password-2026!'))

    def test_organiser_configuration_account_can_reset_marker_and_coordinator_passwords(self):
        self.client.force_login(self.admin)
        for user in (self.marker_a, self.coordinator):
            with self.subTest(user=user):
                url = reverse('admin:auth_user_password_change', args=[user.pk])
                self.assertEqual(self.client.get(url).status_code, 200)
                response = self.client.post(url, {
                    'password1': 'Organiser-assigned-password-2026!',
                    'password2': 'Organiser-assigned-password-2026!',
                })
                self.assertEqual(response.status_code, 302)
                user.refresh_from_db()
                self.assertTrue(user.check_password('Organiser-assigned-password-2026!'))

    def test_coordinator_with_organiser_oversight_still_cannot_manage_passwords(self):
        Organiser.objects.create(user=self.coordinator)
        self.coordinator.is_staff = True
        self.coordinator.save()
        self.client.force_login(self.coordinator)
        self.assertEqual(self.client.get(reverse('admin:password_change')).status_code, 302)
        self.assertEqual(self.client.get(reverse('admin:auth_user_changelist')).status_code, 302)

    def test_inactive_accounts_cannot_login(self):
        self.marker_a.is_active = False
        self.marker_a.save()
        self.assertFalse(self.client.login(username='marker-a', password='Test-password-2026!'))

    def test_marker_sees_only_assigned_problems_and_own_marks(self):
        self.save(assignment=self.assignment_b, comment='PRIVATE-B-NOTE')
        self.client.force_login(self.marker_a)
        dashboard = self.client.get(reverse('dashboard'))
        self.assertEqual([card['problem'] for card in dashboard.context['cards']], [self.problem])
        self.assertEqual(self.client.get(reverse('problem', args=[self.other_problem.pk])).status_code, 404)
        response = self.client.get(reverse('problem', args=[self.problem.pk]))
        self.assertEqual(list(response.context['assignments']), [self.assignment_a])
        self.assertNotContains(response, 'PRIVATE-B-NOTE')
        self.assertNotContains(self.client.get(self.url()), 'PRIVATE-B-NOTE')
        self.assertEqual(self.client.get(self.url(self.assignment_b)).status_code, 403)
        self.assertEqual(self.client.post(self.url(self.assignment_b), self.payload()).status_code, 403)
        self.assertEqual(AssessmentRevision.objects.count(), 1)

    def test_wrong_grade_and_unknown_students_are_rejected(self):
        self.client.force_login(self.marker_a)
        self.assertEqual(self.client.get(self.url(student=self.student_10)).status_code, 404)
        self.assertEqual(self.client.post(self.url(student=self.student_10), self.payload()).status_code, 404)
        self.assertEqual(self.client.get(reverse('assessment', args=[self.assignment_a.pk, '9999'])).status_code, 404)
        self.assertFalse(Assessment.objects.exists())

    def test_coordinator_can_review_their_grade_but_cannot_edit_markers(self):
        self.save(comment='GRADE-NINE-NOTE')
        self.client.force_login(self.coordinator)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual({card['problem'] for card in response.context['cards']}, {self.problem, self.other_problem})
        self.assertContains(self.client.get(self.url()), 'GRADE-NINE-NOTE')
        self.assertEqual(self.client.get(reverse('problem', args=[self.other_grade.pk])).status_code, 404)
        self.assertEqual(self.client.post(self.url(), self.payload(version=1, first='0')).status_code, 403)
        self.assertEqual(Assessment.objects.get().version, 1)

    def test_organiser_sees_all_problems_without_automatic_edit_permission(self):
        self.client.force_login(self.organiser)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(len(response.context['cards']), 3)
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        self.assertEqual(self.client.post(self.url(), self.payload()).status_code, 403)
        self.assertFalse(Assessment.objects.exists())

    def test_roles_can_be_combined_without_granting_edits_to_others(self):
        GradeCoordinator.objects.create(user=self.marker_a, grade=9)
        self.client.force_login(self.marker_a)
        self.assertEqual(self.client.get(self.url(self.assignment_b)).status_code, 200)
        self.assertEqual(self.client.post(self.url(self.assignment_b), self.payload()).status_code, 403)
        self.assertEqual(self.client.post(self.url(), self.payload()).status_code, 302)

    def test_unassigned_account_has_an_empty_dashboard(self):
        user = get_user_model().objects.create_user('unassigned')
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse('dashboard')), 'No problems assigned')
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_csrf_is_required_and_marking_pages_are_not_cached(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.marker_a)
        self.assertEqual(client.post(self.url(), self.payload()).status_code, 403)
        response = client.get(self.url())
        self.assertIn('no-store', response.headers['Cache-Control'])
        token = client.cookies['csrftoken'].value
        response = client.post(self.url(), {**self.payload(), 'csrfmiddlewaretoken': token})
        self.assertEqual(response.status_code, 302)


class EntryTests(MarkingCase):
    def setUp(self):
        self.client.force_login(self.marker_a)

    def test_get_does_not_write_and_zero_is_distinct_from_unmarked(self):
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        self.assertFalse(Assessment.objects.exists())
        self.assertEqual(self.client.post(self.url(), self.payload(first='0')).status_code, 302)
        assessment = Assessment.objects.get()
        self.assertIsNone(assessment.submitted_at)
        self.assertEqual(assessment.marks.get(subtask=self.task_1).value, Decimal(0))
        self.assertIsNone(assessment.marks.get(subtask=self.task_2).value)

    def test_partial_draft_and_comments_survive_a_reload(self):
        self.client.post(self.url(), self.payload(first='2.50', comment='Partial credit for the diagram.'))
        response = self.client.get(self.url())
        self.assertContains(response, 'Partial credit for the diagram.')
        self.assertEqual(response.context['form'][f'mark_{self.task_1.pk}'].value(), Decimal('2.50'))
        self.assertEqual(response.context['form']['version'].value(), 1)
        self.assertContains(response, 'Revision 1')

    def test_invalid_marks_do_not_write_anything(self):
        for first in ('-0.50', '3.50', '0.30', 'NaN', 'Infinity', 'text', '0.001'):
            with self.subTest(first=first):
                self.assertEqual(self.client.post(self.url(), self.payload(first=first)).status_code, 400)
                self.assertFalse(Assessment.objects.exists())

    def test_long_comments_and_missing_revision_are_rejected(self):
        self.assertEqual(self.client.post(self.url(), self.payload(comment='a' * 2001)).status_code, 400)
        payload = self.payload()
        del payload['version']
        self.assertEqual(self.client.post(self.url(), payload).status_code, 400)
        self.assertFalse(Assessment.objects.exists())

    def test_submission_requires_all_marks_and_locks_complete_assessment(self):
        self.assertEqual(self.client.post(self.url(), self.payload(action='submit')).status_code, 400)
        self.assertFalse(Assessment.objects.exists())
        response = self.client.post(self.url(), self.payload(first='0', second='3.25', action='submit'))
        self.assertEqual(response.status_code, 302)
        assessment = Assessment.objects.get()
        self.assertIsNotNone(assessment.submitted_at)
        self.assertTrue(assessment.revisions.get().submitted)
        self.assertContains(self.client.get(self.url()), 'This assessment is locked.')
        self.assertEqual(self.client.post(self.url(), self.payload(version=1, first='3')).status_code, 409)
        self.assertEqual(assessment.marks.get(subtask=self.task_1).value, Decimal(0))

    def test_two_browser_tabs_cannot_overwrite_each_other(self):
        self.client.post(self.url(), self.payload(comment='FIRST SAVED NOTE'))
        response = self.client.post(self.url(), self.payload(comment='UNSAVED OLDER TAB'))
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, 'UNSAVED OLDER TAB', status_code=409)
        self.assertEqual(Assessment.objects.get().marks.get(subtask=self.task_1).comment, 'FIRST SAVED NOTE')
        self.assertEqual(AssessmentRevision.objects.count(), 1)

    def test_revisions_retain_original_marks_and_author(self):
        self.client.post(self.url(), self.payload(first='0', comment='First observation'))
        self.client.post(self.url(), self.payload(version=1, first='1.50', comment='Reconsidered the diagram'))
        revisions = list(AssessmentRevision.objects.order_by('number'))
        self.assertEqual([revision.number for revision in revisions], [1, 2])
        self.assertEqual(Decimal(revisions[0].marks[0]['value']), Decimal(0))
        self.assertEqual(revisions[0].marks[0]['comment'], 'First observation')
        self.assertEqual(revisions[1].marks[0]['value'], '1.50')
        self.assertEqual(revisions[1].author, self.marker_a)

    def test_comments_and_history_escape_html(self):
        self.client.post(self.url(), self.payload(comment='<script>alert("comment")</script>'))
        response = self.client.get(self.url())
        self.assertNotContains(response, '<script>alert(')
        self.assertContains(response, '&lt;script&gt;')

    def test_submitted_counts_are_scoped_to_the_current_marker(self):
        self.save(assignment=self.assignment_b, second='1', submit=True)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.context['cards'][0]['submitted'], 0)
        self.assertEqual(response.context['cards'][0]['expected'], 2)

    def test_unconfigured_problem_cannot_receive_marks(self):
        self.client.force_login(self.other_marker)
        url = self.url(self.assignment_other)
        self.assertContains(self.client.get(url), 'No subtasks configured.')
        self.assertEqual(self.client.post(url, self.payload()).status_code, 409)
        self.assertFalse(Assessment.objects.exists())

    def test_no_submission_is_distinct_from_zero_and_can_be_submitted(self):
        self.client.post(self.url(), self.payload(first='0', second='', absent_second=True, action='submit'))
        assessment = Assessment.objects.get()
        zero = assessment.marks.get(subtask=self.task_1)
        absent = assessment.marks.get(subtask=self.task_2)
        self.assertEqual(zero.value, Decimal(0))
        self.assertFalse(zero.no_submission)
        self.assertIsNone(absent.value)
        self.assertTrue(absent.no_submission)
        self.assertIsNotNone(assessment.submitted_at)
        response = self.client.get(self.url())
        self.assertContains(response, '— No submission')
        self.assertEqual(response.context['total'], Decimal(0))
        snapshot = assessment.revisions.get().marks
        self.assertFalse(snapshot[0]['no_submission'])
        self.assertTrue(snapshot[1]['no_submission'])

    def test_all_subtasks_can_be_explicitly_absent_without_becoming_zero(self):
        response = self.client.post(self.url(), self.payload(first='', absent_first=True, absent_second=True,
                                                             action='submit'))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(all(mark.no_submission and mark.value is None for mark in Mark.objects.all()))
        self.assertIsNone(self.client.get(self.url()).context['total'])

    def test_no_submission_draft_round_trip_and_mark_can_be_restored(self):
        self.client.post(self.url(), self.payload(first='', absent_first=True))
        response = self.client.get(self.url())
        self.assertTrue(response.context['form'][f'no_submission_{self.task_1.pk}'].value())
        self.client.post(self.url(), self.payload(version=1, first='0'))
        mark = Mark.objects.get(subtask=self.task_1)
        self.assertFalse(mark.no_submission)
        self.assertEqual(mark.value, Decimal(0))

    def test_numeric_mark_and_no_submission_are_rejected_together(self):
        for value in ('0', '1.50'):
            with self.subTest(value=value):
                response = self.client.post(self.url(), self.payload(first=value, absent_first=True))
                self.assertEqual(response.status_code, 400)
                self.assertFalse(Assessment.objects.exists())

    def test_submit_requires_confirmation_and_cancel_preserves_input_without_saving(self):
        payload = self.payload(first='', absent_first=True, second='0', comment='KEEP THIS NOTE',
                               action='submit', confirmed=False)
        response = self.client.post(self.url(), payload)
        self.assertTemplateUsed(response, 'assessment/confirm_submission.html')
        self.assertContains(response, 'Confirm submission')
        self.assertContains(response, '— No submission')
        self.assertFalse(Assessment.objects.exists())
        payload['action'] = 'edit'
        response = self.client.post(self.url(), payload)
        self.assertContains(response, 'KEEP THIS NOTE')
        self.assertTemplateUsed(response, 'assessment/entry.html')
        self.assertFalse(Assessment.objects.exists())
        payload.update(action='submit', confirm_submission='yes')
        self.assertEqual(self.client.post(self.url(), payload).status_code, 302)
        self.assertIsNotNone(Assessment.objects.get().submitted_at)

    def test_modal_is_present_but_saving_a_draft_needs_no_confirmation(self):
        self.assertContains(self.client.get(self.url()), 'id="submit-dialog"')
        response = self.client.post(self.url(), self.payload(confirmed=False))
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(Assessment.objects.get().submitted_at)

    def test_confirmation_page_hidden_fields_work_without_javascript(self):
        response = self.client.post(self.url(), self.payload(first='0', second='', absent_second=True,
                                                             confirmed=False, action='submit'))

        class HiddenFields(HTMLParser):
            def __init__(self):
                super().__init__()
                self.values = {}

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'input' and attrs.get('type') == 'hidden' and attrs.get('name'):
                    self.values[attrs['name']] = attrs.get('value', '')

        parser = HiddenFields()
        parser.feed(response.content.decode())
        self.assertFalse(Assessment.objects.exists())
        result = self.client.post(self.url(), {**parser.values, 'action': 'submit'})
        self.assertEqual(result.status_code, 302)
        self.assertEqual(Mark.objects.get(subtask=self.task_1).value, Decimal(0))
        self.assertFalse(Mark.objects.get(subtask=self.task_1).no_submission)
        self.assertTrue(Mark.objects.get(subtask=self.task_2).no_submission)


class ReopeningTests(MarkingCase):
    def setUp(self):
        self.assessment = self.save(first='0', second='2.25', submit=True, comment='Original note')
        self.reopen_url = reverse('assessment_reopen', args=[self.assignment_a.pk, self.student.pk])
        self.data = {'version': self.assessment.version, 'reason': 'Submitted before the diagram was checked.'}

    def test_coordinator_reopens_with_preserved_marks_and_attributed_history(self):
        self.client.force_login(self.coordinator)
        self.assertContains(self.client.get(self.url()), 'Reopen assessment')
        self.assertEqual(self.client.get(self.reopen_url).status_code, 200)
        self.assessment.refresh_from_db()
        self.assertIsNotNone(self.assessment.submitted_at)
        self.assertEqual(self.client.post(self.reopen_url, self.data).status_code, 302)
        self.assessment.refresh_from_db()
        self.assertIsNone(self.assessment.submitted_at)
        self.assertEqual(self.assessment.version, 2)
        revisions = list(self.assessment.revisions.order_by('number'))
        self.assertEqual([revision.action for revision in revisions], ['submit', 'reopen'])
        self.assertTrue(revisions[0].submitted)
        self.assertEqual(revisions[0].marks, revisions[1].marks)
        self.assertEqual(revisions[1].reason, self.data['reason'])
        self.assertEqual(revisions[1].author, self.coordinator)
        # Reopening grants editing to the assigned marker, not the coordinator.
        self.assertEqual(self.client.post(self.url(), self.payload(version=2)).status_code, 403)
        self.client.force_login(self.marker_a)
        self.assertEqual(self.client.post(self.url(), self.payload(version=2, first='2', second='2.25',
                                                                 action='submit')).status_code, 302)
        revisions[0].refresh_from_db()
        self.assertEqual(Decimal(revisions[0].marks[0]['value']), Decimal(0))
        self.assertEqual(self.assessment.revisions.count(), 3)

    def test_marker_and_other_grade_coordinator_cannot_reopen_even_by_direct_post(self):
        GradeCoordinator.objects.create(user=self.other_marker, grade=10)
        for user in (self.marker_a, self.marker_b, self.other_marker):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.reopen_url).status_code, 403)
                self.assertEqual(self.client.post(self.reopen_url, self.data).status_code, 403)
        self.assessment.refresh_from_db()
        self.assertIsNotNone(self.assessment.submitted_at)
        self.assertEqual(self.assessment.revisions.count(), 1)

    def test_organiser_can_reopen_and_reasons_are_escaped(self):
        self.client.force_login(self.organiser)
        self.data['reason'] = '<script>reason</script>'
        self.assertEqual(self.client.post(self.reopen_url, self.data).status_code, 302)
        response = self.client.get(self.url())
        self.assertContains(response, '&lt;script&gt;reason&lt;/script&gt;')
        self.assertNotContains(response, '<script>reason</script>')

    def test_reason_is_required_and_reopening_does_not_accept_stale_forms(self):
        self.client.force_login(self.coordinator)
        for reason in ('', '  ', 'a' * 1001):
            with self.subTest(reason=reason):
                self.assertEqual(self.client.post(self.reopen_url, {**self.data, 'reason': reason}).status_code, 400)
        self.assertEqual(self.client.post(self.reopen_url, {**self.data, 'version': 0}).status_code, 409)
        self.assessment.refresh_from_db()
        self.assertIsNotNone(self.assessment.submitted_at)
        self.assertEqual(self.client.post(self.reopen_url, self.data).status_code, 302)
        self.assertEqual(self.client.post(self.reopen_url, self.data).status_code, 409)
        self.assertEqual(self.assessment.revisions.count(), 2)

    def test_reopening_invalidates_forms_loaded_before_submission(self):
        reopen_assessment(assessment=self.assessment, author=self.coordinator, version=1, reason='Correction requested')
        self.client.force_login(self.marker_a)
        self.assertEqual(self.client.post(self.url(), self.payload(version=0)).status_code, 409)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.version, 2)
        self.assertEqual(self.assessment.marks.get(subtask=self.task_1).value, Decimal(0))

    def test_reopening_and_audit_snapshot_are_atomic(self):
        with patch.object(AssessmentRevision.objects, 'create', side_effect=RuntimeError('simulated log failure')):
            with self.assertRaises(RuntimeError):
                reopen_assessment(assessment=self.assessment, author=self.coordinator, version=1, reason='Correction')
        self.assessment.refresh_from_db()
        self.assertIsNotNone(self.assessment.submitted_at)
        self.assertEqual(self.assessment.version, 1)
        self.assertEqual(self.assessment.revisions.count(), 1)

    def test_reopening_requires_csrf_and_the_service_enforces_scope(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.coordinator)
        self.assertEqual(client.post(self.reopen_url, self.data).status_code, 403)
        with self.assertRaises(PermissionDenied):
            reopen_assessment(assessment=self.assessment, author=self.marker_a, version=1, reason='Correction')
        with self.assertRaises(ValidationError):
            reopen_assessment(assessment=self.assessment, author=self.coordinator, version=1, reason=' ')


class IntegrityTests(MarkingCase):
    def test_database_rejects_no_submission_with_numeric_zero(self):
        self.save(first='0')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Mark.objects.filter(subtask=self.task_1).update(no_submission=True)
        self.assertFalse(Mark.objects.get(subtask=self.task_1).no_submission)

    def test_two_distinct_markers_and_unique_slots_are_enforced(self):
        for slot, user in (('A', self.other_marker), ('B', self.marker_a)):
            with self.subTest(slot=slot, user=user):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    MarkerAssignment.objects.create(problem=self.problem, slot=slot, user=user)

    def test_saved_assessment_and_history_roll_back_together(self):
        self.save()
        with patch.object(AssessmentRevision.objects, 'create', side_effect=RuntimeError('simulated write failure')):
            with self.assertRaises(RuntimeError):
                self.save(version=1, first='3')
        assessment = Assessment.objects.get()
        self.assertEqual(assessment.version, 1)
        self.assertEqual(assessment.marks.get(subtask=self.task_1).value, Decimal('1.50'))
        self.assertEqual(AssessmentRevision.objects.count(), 1)

    def test_service_checks_owner_student_grade_and_complete_subtask_set(self):
        entries = {self.task_1.pk: {'value': Decimal('1'), 'comment': ''}}
        with self.assertRaises(PermissionDenied):
            save_assessment(assignment=self.assignment_a, student=self.student, author=self.marker_b,
                            version=0, entries=entries)
        with self.assertRaises(ValidationError):
            save_assessment(assignment=self.assignment_a, student=self.student_10, author=self.marker_a,
                            version=0, entries=entries)
        with self.assertRaises(ValidationError):
            save_assessment(assignment=self.assignment_a, student=self.student, author=self.marker_a,
                            version=0, entries=entries)
        self.assertFalse(Assessment.objects.exists())

    def test_service_rejects_out_of_range_and_nonfinite_marks(self):
        for value in ('NaN', 'Infinity', '-1', '4', '0.1'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                self.save(first=value)
        self.assertFalse(Assessment.objects.exists())

    def test_stale_and_submitted_revisions_are_rejected_by_the_service(self):
        self.save()
        with self.assertRaises(EditConflict):
            self.save(version=0)
        self.save(version=1, second='0', submit=True)
        with self.assertRaises(EditConflict):
            self.save(version=2)
        self.assertEqual(AssessmentRevision.objects.count(), 2)

    def test_subtask_schema_and_assignments_cannot_change_after_marking_starts(self):
        self.save()
        self.task_1.maximum = Decimal('5')
        with self.assertRaises(ValidationError):
            self.task_1.full_clean()
        new = Subtask(problem=self.problem, label='A3', maximum=Decimal('1'), increment=Decimal('0.5'))
        with self.assertRaises(ValidationError):
            new.full_clean()
        self.assignment_a.user = self.other_marker
        with self.assertRaises(ValidationError):
            self.assignment_a.full_clean()
        self.problem.grade = 10
        with self.assertRaises(ValidationError):
            self.problem.full_clean()

    def test_subtask_maximum_must_be_positive_and_match_increment(self):
        for maximum, increment in (('0', '0.50'), ('2', '0'), ('2.10', '0.50')):
            task = Subtask(problem=self.other_problem, label='B1', maximum=Decimal(maximum), increment=Decimal(increment))
            with self.subTest(maximum=maximum, increment=increment), self.assertRaises(ValidationError):
                task.full_clean()

    def test_admin_cannot_edit_assessments_or_history_and_freezes_started_schema(self):
        self.save()
        self.client.force_login(self.admin)
        assessment = Assessment.objects.get()
        url = reverse('admin:assessment_assessment_change', args=[assessment.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {'version': 99}).status_code, 403)
        url = reverse('admin:assessment_subtask_change', args=[self.task_1.pk])
        self.assertEqual(self.client.post(url, {'maximum': '9'}).status_code, 403)
        self.assertEqual(Assessment.objects.get().version, 1)


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class CommandTests(TestCase):
    def test_demo_matches_all_twenty_problems_and_forty_marker_assignments(self):
        output = StringIO()
        call_command('seed_demo', password='Test-demo-password-2026!', students=150, stdout=output)
        self.assertEqual(Problem.objects.count(), 20)
        self.assertEqual(MarkerAssignment.objects.count(), 40)
        self.assertEqual(GradeCoordinator.objects.count(), 4)
        self.assertEqual(get_user_model().objects.count(), 45)
        self.assertEqual(Student.objects.count(), 150)
        for grade in range(9, 13):
            self.assertLessEqual(Problem.objects.filter(grade=grade).first().students().count(), 40)
        self.assertTrue(self.client.login(username='g10-e-b', password='Test-demo-password-2026!'))
        self.assertContains(self.client.get(reverse('dashboard')), 'Problem E')
        with self.assertRaises(CommandError):
            call_command('seed_demo', password='A-different-demo-password!', stdout=StringIO())
        self.assertTrue(self.client.login(username='g10-e-b', password='Test-demo-password-2026!'))

    def test_demo_rejects_invalid_size_and_weak_password_without_writes(self):
        for count, password in ((0, 'Test-demo-password-2026!'), (151, 'Test-demo-password-2026!'), (12, '123')):
            with self.subTest(count=count, password=password), self.assertRaises(CommandError):
                call_command('seed_demo', students=count, password=password, stdout=StringIO())
            self.assertFalse(Problem.objects.exists())
            self.assertFalse(get_user_model().objects.exists())

    def test_shared_and_legacy_roster_import_is_validated_and_additive(self):
        with TemporaryDirectory() as temporary:
            roster = Path(temporary) / 'students.csv'
            roster.write_text('email,given_name,student_code,family_name\n,,0001,\n,,9001,\n')
            call_command('import_students', roster, stdout=StringIO())
            self.assertEqual(list(Student.objects.values_list('code', flat=True)), ['0001', '9001'])
            roster.write_text('student_code\n9001\n1001\n')
            call_command('import_students', roster, stdout=StringIO())
            self.assertEqual(Student.objects.count(), 3)
            for contents in ('student_code\n2001\n2001\n', 'student_code\n2001\n5746\n',
                             'student_code\n2001\n8888\n', 'code,family_name,given_name,email\n2001,A,B,x\n'):
                with self.subTest(contents=contents):
                    roster.write_text(contents)
                    with self.assertRaises(CommandError):
                        call_command('import_students', roster, stdout=StringIO())
                    self.assertFalse(Student.objects.filter(code='2001').exists())
            self.assertFalse(hasattr(Student.objects.first(), 'email'))
