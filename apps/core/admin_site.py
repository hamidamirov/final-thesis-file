from django.contrib.admin import AdminSite
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponseRedirect
from django.urls import path, reverse
from django.views.decorators.cache import never_cache
from django.utils.decorators import method_decorator


class StudentBudgetAdminSite(AdminSite):
    def get_urls(self):
        # Django's default logout wrapper requires admin permission. Pending
        # sign-ins deliberately have none, but must be able to cancel/flush
        # their own session. LogoutView still enforces POST and CSRF.
        patterns = super().get_urls()
        return [path("logout/", self.logout, name="logout"),
                *[pattern for pattern in patterns if getattr(pattern, "name", None) != "logout"]]

    def has_permission(self, request):
        from apps.finance.admin_auth import admin_session_verified
        return super().has_permission(request) and admin_session_verified(request)

    @method_decorator(never_cache)
    @login_not_required
    def login(self, request, extra_context=None):
        from apps.finance.admin_auth import AdminEmailLoginView
        if request.method == "GET" and self.has_permission(request):
            return HttpResponseRedirect(reverse("admin:index", current_app=self.name))
        context = {**self.each_context(request), "app_path": request.get_full_path(),
                   "username": request.user.get_username(), **(extra_context or {})}
        request.current_app = self.name
        return AdminEmailLoginView.as_view(
            admin_site=self, authentication_form=self.login_form or AdminAuthenticationForm,
            template_name=self.login_template or "admin/login.html", extra_context=context,
        )(request)
