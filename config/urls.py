from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.conf import settings
from django.conf.urls.static import static
from django.urls import path, reverse_lazy
from django.views.generic.base import RedirectView

from apps.core.views import database_health, home, manage_admin_activity, save_preferences
from apps.core.auth_views import EnvironmentPasswordResetView
from apps.core.legal import privacy_policy, terms
from apps.finance.challenges import reset_challenges
from apps.finance.profile_photos import profile_picture
from apps.finance.admin_auth import admin_login_verify
from apps.finance.account_views import (
    EmailVerificationLoginView, account_deletion_status, login_verify, request_account_deletion, verify_email_change,
)
from apps.finance.student_verification import request_student_verification
from apps.finance.views import (
    budget_delete,
    dashboard,
    monthly_report_csv,
    monthly_report_xlsx,
    savings_goal_delete,
    savings_goal_edit,
    signup,
    signup_verify,
    transaction_delete,
    transaction_delete_all,
    transaction_edit,
)

urlpatterns = [
    path("privacy/", privacy_policy, name="privacy_policy"),
    path("terms/", terms, name="terms"),
    path("admin/activity/", admin.site.admin_view(manage_admin_activity), name="manage_admin_activity"),
    path("admin/login/verify/", admin_login_verify, name="admin_login_verify"),
    path("admin/", admin.site.urls),
    path("accounts/login/", EmailVerificationLoginView.as_view(template_name="registration/login.html"), name="login"),
    path("accounts/login/verify/", login_verify, name="login_verify"),
    path("accounts/email/verify/", verify_email_change, name="verify_email_change"),
    path("accounts/delete-request/", request_account_deletion, name="request_account_deletion"),
    path("accounts/delete-request/status/", account_deletion_status, name="account_deletion_status"),
    path("accounts/student-verification/", request_student_verification, name="request_student_verification"),
    path(
        "accounts/password-reset/",
        EnvironmentPasswordResetView.as_view(
            template_name="registration/password_reset_form.html",
            email_template_name="registration/password_reset_email.html",
            subject_template_name="registration/password_reset_subject.txt",
            success_url="/accounts/password-reset/done/",
        ),
        name="password_reset",
    ),
    path(
        "accounts/password-reset/done/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="registration/password_reset_done.html"
        ),
        name="password_reset_done",
    ),
    path(
        "accounts/reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="registration/password_reset_confirm.html",
            success_url="/accounts/reset/complete/",
        ),
        name="password_reset_confirm",
    ),
    path(
        "accounts/reset/complete/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="registration/password_reset_complete.html"
        ),
        name="password_reset_complete",
    ),
    path("accounts/signup/", signup, name="signup"),
    path("accounts/signup/verify/", signup_verify, name="signup_verify"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("dashboard/", dashboard, name="dashboard"),
    path("accounts/profile-picture/", profile_picture, name="profile_picture"),
    path("challenges/reset/", reset_challenges, name="reset_challenges"),
    path("challenges/<int:pk>/restart/", RedirectView.as_view(url=reverse_lazy("reset_challenges"), permanent=False), name="legacy_restart_challenge"),
    path("budgets/<int:pk>/delete/", budget_delete, name="budget_delete"),
    path("savings-goals/<int:pk>/edit/", savings_goal_edit, name="savings_goal_edit"),
    path("savings-goals/<int:pk>/delete/", savings_goal_delete, name="savings_goal_delete"),
    path("transactions/<int:pk>/edit/", transaction_edit, name="transaction_edit"),
    path("transactions/<int:pk>/delete/", transaction_delete, name="transaction_delete"),
    path("transactions/delete-all/", transaction_delete_all, name="transaction_delete_all"),
    path("reports/monthly.csv", monthly_report_csv, name="monthly_report_csv"),
    path("reports/monthly.xlsx", monthly_report_xlsx, name="monthly_report_xlsx"),
    path("", home, name="home"),
    path("health/database/", database_health, name="database_health"),
    path("preferences/", save_preferences, name="save_preferences"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
