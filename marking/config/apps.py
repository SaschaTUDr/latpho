from django.contrib.admin.apps import AdminConfig


class ConfigurationAdminConfig(AdminConfig):
    default_site = 'config.admin_site.ConfigurationAdminSite'
