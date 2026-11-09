"""Configuration is reserved to superusers; assessment history is read-only."""

from django.contrib import admin

from .models import Assessment, AssessmentRevision, GradeCoordinator, MarkerAssignment, Organiser, Problem, Student, Subtask


class ConfigurationAdmin(admin.ModelAdmin):
    actions = None

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Problem)
class ProblemAdmin(ConfigurationAdmin):
    list_display = ['grade', 'letter', 'title']
    list_filter = ['grade']

    def get_readonly_fields(self, request, obj=None):
        return ['grade', 'letter'] if obj and obj.marking_started() else []


@admin.register(Subtask)
class SubtaskAdmin(ConfigurationAdmin):
    list_display = ['problem', 'label', 'position', 'maximum', 'increment']
    list_filter = ['problem__grade', 'problem__letter']

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and (obj is None or not obj.problem.marking_started())

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and obj is not None and not obj.problem.marking_started()


@admin.register(MarkerAssignment)
class AssignmentAdmin(ConfigurationAdmin):
    list_display = ['problem', 'slot', 'user']
    list_filter = ['problem__grade', 'problem__letter']

    def get_readonly_fields(self, request, obj=None):
        return ['problem', 'slot', 'user'] if obj and obj.assessments.exists() else []

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and obj is not None and not obj.assessments.exists()


@admin.register(Student)
class StudentAdmin(ConfigurationAdmin):
    list_display = ['code', 'grade']
    search_fields = ['code']

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(GradeCoordinator)
class CoordinatorAdmin(ConfigurationAdmin):
    list_display = ['user', 'grade']

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(Organiser)
class OrganiserAdmin(ConfigurationAdmin):
    list_display = ['user']

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


class ReadOnlyAdmin(ConfigurationAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Assessment)
class AssessmentAdmin(ReadOnlyAdmin):
    list_display = ['student', 'assignment', 'version', 'submitted_at', 'updated_at']
    list_filter = ['assignment__problem__grade', 'assignment__problem__letter']


@admin.register(AssessmentRevision)
class RevisionAdmin(ReadOnlyAdmin):
    list_display = ['assessment', 'number', 'author', 'recorded_at', 'action']


admin.site.site_header = 'Olympiad marking configuration'
admin.site.site_title = 'Olympiad marking'
