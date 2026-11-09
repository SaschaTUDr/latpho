from django.contrib.admin import AdminSite


class ConfigurationAdminSite(AdminSite):
    """Account/password configuration belongs to the organiser's superuser."""

    def has_permission(self, request):
        return request.user.is_active and request.user.is_superuser
