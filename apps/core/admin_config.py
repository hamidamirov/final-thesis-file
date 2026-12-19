"""Keep Django admin registration while requiring verified admin sessions."""
from django.contrib.admin.apps import AdminConfig


class StudentBudgetAdminConfig(AdminConfig):
    default_site = "apps.core.admin_site.StudentBudgetAdminSite"
