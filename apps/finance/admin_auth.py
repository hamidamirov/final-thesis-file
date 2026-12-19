"""Email-based two-step admin sign-in; not authenticator or phishing-resistant MFA."""
from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.http import HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from apps.core.ui_text import localize_ui
from .account_verification import _account_hash, issue_code, verification_timer, verify_code
from .forms import RegistrationCodeForm
from .models import AccountVerification

ADMIN_VERIFIED = "admin_email_verified"
PENDING_ADMIN = "pending_admin_login"
ADMIN_FLOW_SECONDS = 15 * 60
ADMIN_RESEND_LIMIT = 3


def mark_admin_verified(request, user):
    if user.is_active and user.is_staff:
        request.session.pop(PENDING_ADMIN, None)
        request.session.pop("verification_admin", None)
        request.session[ADMIN_VERIFIED] = {
            "user_id": user.pk, "account_hash": _account_hash(user),
            "session_key": request.session.session_key,
        }


def admin_session_verified(request):
    marker = request.session.get(ADMIN_VERIFIED)
    user = request.user
    return bool(user.is_authenticated and user.is_active and user.is_staff
                and isinstance(marker, dict) and marker.get("user_id") == user.pk
                and marker.get("session_key") == request.session.session_key
                and isinstance(marker.get("account_hash"), str)
                and constant_time_compare(marker["account_hash"], _account_hash(user)))


def clear_admin_pending(request):
    for key in (PENDING_ADMIN, "verification_admin", ADMIN_VERIFIED):
        request.session.pop(key, None)


def pending_admin(request):
    pending = request.session.get(PENDING_ADMIN)
    if not isinstance(pending, dict):
        return None, None
    started = pending.get("started_at")
    if not isinstance(started, (int, float)) or not 0 <= timezone.now().timestamp() - started < ADMIN_FLOW_SECONDS:
        return None, None
    if pending.get("backend") not in settings.AUTHENTICATION_BACKENDS:
        return None, None
    user_id = pending.get("user_id")
    if not isinstance(user_id, int):
        return None, None
    user = get_user_model().objects.filter(pk=user_id, is_active=True, is_staff=True).first()
    account_hash = pending.get("account_hash")
    if user is None or not isinstance(account_hash, str) or not constant_time_compare(account_hash, _account_hash(user)):
        return None, None
    return pending, user


class AdminEmailLoginView(LoginView):
    admin_site = None
    next_page = reverse_lazy("admin:index")

    def form_valid(self, form):
        user = form.get_user()
        old_pending, old_user = pending_admin(self.request)
        # A previous authenticated session must not survive a fresh admin login.
        if self.request.user.is_authenticated:
            preferences = {key: self.request.session.get(key) for key in ("site_language", "site_theme")}
            logout(self.request)
            for key, value in preferences.items():
                if value is not None:
                    self.request.session[key] = value
            old_pending = old_user = None
        else:
            self.request.session.pop(ADMIN_VERIFIED, None)
        if old_user and old_user.pk == user.pk and old_pending.get("resend_count", 0) >= ADMIN_RESEND_LIMIT:
            timer = verification_timer(user.pk, AccountVerification.Purpose.ADMIN)
            if not timer["can_verify"]:
                form.add_error(None, localize_ui("The resend limit has been reached. Wait 15 minutes from your first sign-in attempt, then sign in again."))
                return self.form_invalid(form)
        error = issue_code(self.request, user, AccountVerification.Purpose.ADMIN)
        if error:
            form.add_error(None, localize_ui(error))
            return self.form_invalid(form)
        self.request.session.pop("pending_login", None)
        self.request.session.pop("verification_login", None)
        self.request.session.cycle_key()
        self.request.session[PENDING_ADMIN] = {
            "user_id": user.pk, "backend": user.backend, "next": self.get_success_url(),
            "started_at": old_pending["started_at"] if old_user and old_user.pk == user.pk else timezone.now().timestamp(),
            "resend_count": old_pending.get("resend_count", 0) if old_user and old_user.pk == user.pk else 0,
            "account_hash": _account_hash(user),
        }
        return redirect("admin_login_verify")


@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters("code")
@transaction.atomic
def admin_login_verify(request):
    if admin_session_verified(request):
        return redirect("admin:index")
    pending, user = pending_admin(request)
    if not pending or request.user.is_authenticated:
        clear_admin_pending(request)
        return redirect("admin:login")
    purpose = AccountVerification.Purpose.ADMIN
    resend_error = None
    form = RegistrationCodeForm(request.POST if request.method == "POST" and request.POST.get("action") != "resend" else None)
    if request.method == "POST" and request.POST.get("action") == "resend":
        timer = verification_timer(user.pk, purpose)
        if timer["is_blocked"]:
            resend_error = "Too many incorrect codes. Try again in 15 minutes."
        elif pending.get("resend_count", 0) >= ADMIN_RESEND_LIMIT:
            resend_error = "The resend limit has been reached. Wait 15 minutes from your first sign-in attempt, then sign in again."
        elif timer["remaining_ms"] > 0:
            resend_error = "A code was recently sent. Wait 2 minutes before trying again."
        else:
            resend_error = issue_code(request, user, purpose)
            if not resend_error:
                pending["resend_count"] = pending.get("resend_count", 0) + 1
                request.session[PENDING_ADMIN] = pending
                return redirect("admin_login_verify")
    elif form.is_bound and form.is_valid():
        verified, error = verify_code(request, user.pk, purpose, form.cleaned_data["code"])
        if verified:
            target = pending.get("next", "")
            if not url_has_allowed_host_and_scheme(target, {request.get_host()}, require_https=request.is_secure()):
                target = reverse("admin:index")
            clear_admin_pending(request)
            login(request, verified, backend=pending["backend"])
            mark_admin_verified(request, verified)
            return HttpResponseRedirect(target)
        form.add_error("code", localize_ui(error))
    timer = verification_timer(user.pk, purpose)
    resends_left = max(0, ADMIN_RESEND_LIMIT - pending.get("resend_count", 0))
    return render(request, "admin/email_verify.html", {
        "form": form, "resend_error": resend_error, "resends_left": resends_left,
        "title": "Verify your sign-in", "submit_label": "Verify",
        "back_url": reverse("admin:login"), "back_label": "Back to login",
        "can_resend": bool(resends_left and not timer["is_blocked"] and not timer["remaining_ms"]),
        **timer,
    })
