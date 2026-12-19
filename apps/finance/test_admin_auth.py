"""Functional/security checks using synthetic admins and the in-memory mail backend."""
import copy
import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .admin_auth import ADMIN_VERIFIED, PENDING_ADMIN
from .models import AccountVerification


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", SECURE_SSL_REDIRECT=False)
class AdminEmailVerificationTests(TestCase):
    password = "Synthetic-admin-only-42!"

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.root = users.create_superuser("test-root-2step", "root@example.test", cls.password)
        cls.staff = users.create_user("test-staff-2step", "staff@example.test", cls.password, is_staff=True)
        cls.regular = users.create_user("test-regular-2step", "regular@example.test", cls.password)

    def begin(self, user=None, client=None, **extra):
        user = user or self.root
        client = client or self.client
        return client.post(reverse("admin:login"), {"username": user.username,
            "password": self.password, "next": extra.pop("next", reverse("admin:index"))}, secure=True, **extra)

    def code(self):
        return re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body)[1]

    def verify(self, code=None, client=None):
        return (client or self.client).post(reverse("admin_login_verify"), {"code": code or self.code()}, secure=True)

    def record(self, user=None):
        return AccountVerification.objects.get(user=user or self.root, purpose=AccountVerification.Purpose.ADMIN)

    def expire(self):
        AccountVerification.objects.filter(pk=self.record().pk).update(expires_at=timezone.now()-timedelta(seconds=1))

    def resend(self):
        return self.client.post(reverse("admin_login_verify"), {"action": "resend"}, secure=True)

    def assert_anonymous(self, client=None):
        self.assertNotIn("_auth_user_id", (client or self.client).session)
        self.assertNotIn(ADMIN_VERIFIED, (client or self.client).session)

    def test_superuser_requires_code_then_can_open_admin(self):
        response = self.begin()
        self.assertRedirects(response, reverse("admin_login_verify"), fetch_redirect_response=False)
        self.assert_anonymous()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.root.email])
        self.assertEqual(len(self.code()), 6)
        record = self.record()
        self.assertNotIn(self.code(), record.code_hash)
        self.assertGreater((record.expires_at-timezone.now()).total_seconds(), 115)
        self.assertLessEqual((record.expires_at-timezone.now()).total_seconds(), 120)
        self.assertEqual(self.verify().status_code, 302)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.root.pk))
        self.assertIn(ADMIN_VERIFIED, self.client.session)
        self.assertEqual(self.client.get(reverse("admin:index"), secure=True).status_code, 200)
        self.assertFalse(AccountVerification.objects.filter(user=self.root, purpose="admin").exists())

    def test_staff_account_also_requires_both_steps(self):
        self.assertEqual(self.begin(self.staff).status_code, 302)
        self.assert_anonymous()
        self.assertEqual(self.verify().status_code, 302)
        self.assertEqual(self.client.get(reverse("admin:index"), secure=True).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:auth_user_changelist"), secure=True).status_code, 403)

    def test_regular_user_cannot_start_admin_verification(self):
        self.assertEqual(self.begin(self.regular).status_code, 200)
        self.assertFalse(mail.outbox)
        self.assertNotIn(PENDING_ADMIN, self.client.session)
        self.assert_anonymous()

    def test_inactive_admin_cannot_start_verification(self):
        get_user_model().objects.filter(pk=self.root.pk).update(is_active=False)
        self.assertEqual(self.begin().status_code, 200)
        self.assertFalse(mail.outbox)
        self.assert_anonymous()

    def test_missing_email_fails_closed(self):
        get_user_model().objects.filter(pk=self.root.pk).update(email="")
        response = self.begin()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "needs an email address")
        self.assertFalse(mail.outbox)
        self.assert_anonymous()

    @patch("apps.finance.account_verification.send_transactional_mail", return_value=0)
    def test_email_failure_never_creates_authenticated_session(self, send):
        self.client.force_login(self.root)
        response = self.begin()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "could not be sent")
        self.assertNotIn(PENDING_ADMIN, self.client.session)
        self.assertFalse(AccountVerification.objects.filter(purpose="admin").exists())
        self.assert_anonymous()

    def test_wrong_code_rejected_and_attempt_count_decreases(self):
        self.begin()
        wrong = "000000" if self.code() != "000000" else "111111"
        response = self.verify(wrong)
        self.assertContains(response, "incorrect")
        self.assertEqual(self.record().attempts_left, 4)
        self.assert_anonymous()

    def test_expired_code_rejected(self):
        self.begin(); code = self.code(); self.expire()
        self.assertContains(self.verify(code), "no longer valid")
        self.assert_anonymous()

    def test_consumed_code_cannot_authenticate_a_new_session(self):
        self.begin(); code=self.code()
        pending=copy.deepcopy(self.client.session[PENDING_ADMIN])
        browser_token=self.client.session["verification_admin"]
        self.verify(code)
        other=Client();session=other.session
        session[PENDING_ADMIN]=pending;session["verification_admin"]=browser_token;session.save()
        self.assertContains(self.verify(code, other), "no longer valid")
        self.assert_anonymous(other)

    def test_second_stage_blocks_admin_index_and_deep_links(self):
        self.begin()
        for path in (reverse("admin:index"), reverse("admin:auth_user_changelist"),
                     reverse("admin:auth_group_changelist"), reverse("manage_admin_activity")):
            response=self.client.get(path,secure=True)
            self.assertEqual(response.status_code,302)
            self.assertIn(reverse("admin:login"),response["Location"])
        self.assert_anonymous()

    def test_password_only_existing_session_has_no_admin_permission(self):
        self.client.force_login(self.root)
        response=self.client.get(reverse("admin:auth_user_changelist"),secure=True)
        self.assertEqual(response.status_code,302)
        self.assertIn(reverse("admin:login"),response["Location"])

    def test_email_code_is_bound_to_original_browser(self):
        self.begin(); code=self.code()
        other=Client();session=other.session
        session[PENDING_ADMIN]=copy.deepcopy(self.client.session[PENDING_ADMIN]);session.save()
        self.assertContains(self.verify(code, other), "Start verification again")
        self.assert_anonymous(other)
        self.assertEqual(self.verify(code).status_code,302)

    def test_resend_before_expiry_does_not_send_or_reset_attempts(self):
        self.begin(); wrong="000000" if self.code()!="000000" else "111111"
        self.verify(wrong);expires=self.record().expires_at
        self.assertContains(self.resend(), "Wait 2 minutes")
        self.assertEqual(len(mail.outbox),1)
        self.assertEqual(self.record().expires_at,expires)
        self.assertEqual(self.record().attempts_left,4)

    def test_resend_after_expiry_replaces_old_code(self):
        with patch("apps.finance.account_verification.randbelow", side_effect=[123456,654321]):
            self.begin();old=self.code();self.expire()
            expired_page=self.client.get(reverse("admin_login_verify"),secure=True)
            resend_form=re.search(r'<form[^>]+id="admin-resend-form"[^>]*>',expired_page.content.decode())[0]
            self.assertNotIn("hidden",resend_form)
            self.assertEqual(self.resend().status_code,302)
        self.assertEqual(len(mail.outbox),2)
        self.assertEqual(self.client.session[PENDING_ADMIN]["resend_count"],1)
        self.assertContains(self.verify(old),"incorrect")
        self.assertEqual(self.verify(self.code()).status_code,302)

    def test_three_resends_per_pending_flow_and_login_does_not_reset_budget(self):
        self.begin()
        for count in range(1,4):
            self.expire();self.assertEqual(self.resend().status_code,302)
            self.assertEqual(self.client.session[PENDING_ADMIN]["resend_count"],count)
        self.expire()
        self.assertContains(self.resend(),"resend limit")
        self.assertEqual(len(mail.outbox),4)
        self.assertEqual(self.begin().status_code,200)
        self.assertEqual(len(mail.outbox),4)

    def test_email_failure_on_resend_keeps_session_unauthenticated(self):
        self.begin(); self.expire()
        with patch("apps.finance.account_verification.send_transactional_mail",return_value=0):
            self.assertContains(self.resend(),"could not be sent")
        self.assertEqual(self.client.session[PENDING_ADMIN]["resend_count"],0)
        self.assert_anonymous()

    def test_five_wrong_codes_lock_verification_and_resend(self):
        self.begin();correct=self.code();wrong="000000" if correct!="000000" else "111111"
        for _ in range(5): self.verify(wrong)
        record=self.record()
        self.assertEqual(record.attempts_left,0)
        self.assertGreater(record.blocked_until,timezone.now())
        self.assertLessEqual((record.blocked_until-timezone.now()).total_seconds(),900)
        self.assertContains(self.verify(correct),"15 minutes")
        self.assertContains(self.resend(),"15 minutes")
        other=Client();self.assertContains(self.begin(client=other),"15 minutes")
        self.assertEqual(len(mail.outbox),1)
        self.assert_anonymous()

    def test_new_browser_cannot_bypass_account_send_cooldown(self):
        self.begin()
        other=Client()
        self.assertContains(self.begin(client=other),"Wait 2 minutes")
        self.assertEqual(len(mail.outbox),1)
        self.assert_anonymous(other)

    def test_pending_logout_clears_session_and_preserves_lockout(self):
        self.begin()
        wrong="000000" if self.code()!="000000" else "111111"
        for _ in range(5): self.verify(wrong)
        self.client.post(reverse("admin:logout"),secure=True)
        self.assertNotIn(PENDING_ADMIN,self.client.session)
        self.assertNotIn("verification_admin",self.client.session)
        self.assert_anonymous()
        self.assertContains(self.begin(),"15 minutes")

    def test_authenticated_logout_clears_verified_mark(self):
        self.begin();self.verify()
        old_session_key=self.client.session.session_key
        self.client.post(reverse("admin:logout"),secure=True)
        self.assert_anonymous()
        self.assertNotIn(PENDING_ADMIN,self.client.session)
        self.assertNotEqual(old_session_key,self.client.session.session_key)
        self.assertEqual(self.client.get(reverse("admin:index"),secure=True).status_code,302)

    def test_session_key_rotates_at_each_authentication_stage(self):
        session=self.client.session;session["site_language"]="en";session.save();old=session.session_key
        self.begin();pending_key=self.client.session.session_key
        self.assertNotEqual(old,pending_key)
        self.verify();verified_key=self.client.session.session_key
        self.assertNotEqual(pending_key,verified_key)
        self.assertEqual(self.client.session[ADMIN_VERIFIED]["session_key"],verified_key)

    def test_copying_verified_mark_to_another_session_does_not_grant_admin(self):
        self.begin();self.verify()
        marker=copy.deepcopy(self.client.session[ADMIN_VERIFIED])
        other=Client();other.force_login(self.root)
        session=other.session;session[ADMIN_VERIFIED]=marker;session.save()
        self.assertEqual(other.get(reverse("admin:index"),secure=True).status_code,302)
        second=Client();second.force_login(self.regular)
        session=second.session;session[ADMIN_VERIFIED]=marker;session.save()
        self.assertEqual(second.get(reverse("admin:index"),secure=True).status_code,302)

    def test_regular_user_login_is_unchanged(self):
        response=self.client.post(reverse("login"),{"username":self.regular.username,"password":self.password},secure=True)
        self.assertEqual(response.status_code,302)
        self.assert_anonymous()
        response=self.client.post(reverse("login_verify"),{"code":self.code()},secure=True)
        self.assertEqual(response.status_code,302)
        self.assertEqual(self.client.session["_auth_user_id"],str(self.regular.pk))
        self.assertNotIn(ADMIN_VERIFIED,self.client.session)
        self.assertEqual(self.client.get(reverse("admin:index"),secure=True).status_code,302)

    def test_staff_regular_login_still_requires_email_before_admin_access(self):
        self.client.post(reverse("login"),{"username":self.staff.username,"password":self.password},secure=True)
        self.assert_anonymous()
        self.client.post(reverse("login_verify"),{"code":self.code()},secure=True)
        self.assertIn(ADMIN_VERIFIED,self.client.session)
        self.assertEqual(self.client.get(reverse("admin:index"),secure=True).status_code,200)

    def test_external_next_url_is_rejected(self):
        self.begin(next="https://outside.example/")
        self.assertEqual(self.verify()["Location"],reverse("admin:index"))

    def test_tampered_pending_next_is_rechecked_after_verification(self):
        self.begin();session=self.client.session
        pending=session[PENDING_ADMIN];pending["next"]="//outside.example/";session[PENDING_ADMIN]=pending;session.save()
        self.assertEqual(self.verify()["Location"],reverse("admin:index"))

    def test_account_email_change_invalidates_pending_code_and_resend(self):
        self.begin();code=self.code()
        get_user_model().objects.filter(pk=self.root.pk).update(email="changed@example.test")
        self.assertEqual(self.verify(code)["Location"],reverse("admin:login"))
        self.assert_anonymous()
        self.assertNotIn(PENDING_ADMIN,self.client.session)

    def test_account_password_change_invalidates_pending_flow(self):
        self.begin();code=self.code()
        self.root.set_password("Another-synthetic-password-42!");self.root.save(update_fields=["password"])
        self.assertEqual(self.verify(code)["Location"],reverse("admin:login"))
        self.assert_anonymous()

    def test_staff_permission_revocation_blocks_second_stage(self):
        self.begin(self.staff);code=self.code()
        get_user_model().objects.filter(pk=self.staff.pk).update(is_staff=False)
        self.assertEqual(self.verify(code)["Location"],reverse("admin:login"))
        self.assert_anonymous()

    def test_pending_password_verification_expires_after_fifteen_minutes(self):
        self.begin();code=self.code();session=self.client.session
        pending=session[PENDING_ADMIN];pending["started_at"]-=901;session[PENDING_ADMIN]=pending;session.save()
        self.assertEqual(self.verify(code)["Location"],reverse("admin:login"))
        self.assert_anonymous()

    def test_admin_code_cannot_be_substituted_with_regular_login_code(self):
        self.client.post(reverse("login"),{"username":self.root.username,"password":self.password},secure=True)
        regular_code=self.code()
        with patch("apps.finance.account_verification.randbelow",return_value=123456 if regular_code!="123456" else 654321):
            self.begin()
        self.assertContains(self.verify(regular_code),"incorrect")
        self.assert_anonymous()

    def test_get_resend_and_missing_pending_never_authenticate(self):
        self.assertEqual(self.client.get(reverse("admin_login_verify"),secure=True).status_code,302)
        self.begin();sent=len(mail.outbox)
        self.client.get(reverse("admin_login_verify"),{"action":"resend"},secure=True)
        self.assertEqual(len(mail.outbox),sent)
        self.assert_anonymous()

    def test_verification_pages_are_not_cached(self):
        self.begin()
        response=self.client.get(reverse("admin_login_verify"),secure=True)
        self.assertIn("no-store",response.headers["Cache-Control"])

    def test_csrf_required_for_password_code_resend_and_logout(self):
        client=Client(enforce_csrf_checks=True)
        self.assertEqual(self.begin(client=client).status_code,403)
        client.get(reverse("admin:login"),secure=True)
        token=client.cookies["csrftoken"].value
        self.assertEqual(self.begin(client=client,HTTP_X_CSRFTOKEN=token,HTTP_ORIGIN="https://testserver").status_code,302)
        for url,data in ((reverse("admin_login_verify"),{"code":self.code()}),
                         (reverse("admin_login_verify"),{"action":"resend"}),
                         (reverse("admin:logout"),{})):
            self.assertEqual(client.post(url,data,secure=True).status_code,403)
        self.assert_anonymous(client)

    def test_translations_themes_and_existing_email_design(self):
        self.begin()
        self.assertTrue(mail.outbox[0].alternatives)
        self.assertIn(self.code(),mail.outbox[0].alternatives[0].content)
        for language in ("en","az","lt","uk"):
            for theme in ("light","dark"):
                session=self.client.session;session["site_language"]=language;session["site_theme"]=theme;session.save()
                response=self.client.get(reverse("admin_login_verify"),secure=True)
                self.assertEqual(response.status_code,200)
                self.assertContains(response,f'data-theme="{theme}"')
                self.assertContains(response,'id="verification-resend"')
                self.assertContains(response,'inputmode="numeric"')
                self.assertContains(response,'verification_code.js')
                from apps.core.ui_text import translate_ui
                self.assertContains(response, translate_ui("Verify your sign-in", language))
                self.assertContains(response, 'class="verification-back"')
                self.assertNotContains(response, 'class="resend-note"')
                self.assertNotContains(response, 'admin-verification-preferences')
                resend_form = re.search(r'<form[^>]+id="admin-resend-form"[^>]*>', response.content.decode())[0]
                self.assertIn("hidden", resend_form)

    def test_private_financial_admin_urls_remain_unavailable_after_verification(self):
        self.begin();self.verify()
        for model in ("transaction","budget","savingsgoal","userchallenge"):
            self.assertEqual(self.client.get(f"/admin/finance/{model}/",secure=True).status_code,404)

    def test_admin_email_subject_is_localized_in_all_four_languages(self):
        from apps.core.ui_text import translate_ui
        for language in ("en", "az", "lt", "uk"):
            client=Client();session=client.session;session["site_language"]=language;session.save()
            self.assertEqual(self.begin(client=client).status_code,302)
            message=mail.outbox[-1]
            self.assertEqual(message.subject,translate_ui("Your StudentBudget administrator sign-in code",language))
            self.assertIn(self.code(),message.alternatives[0].content)
            self.expire()

    def test_email_change_invalidates_previously_verified_admin_mark(self):
        self.begin();self.verify()
        get_user_model().objects.filter(pk=self.root.pk).update(email="updated-after-login@example.test")
        self.assertEqual(self.client.get(reverse("admin:index"),secure=True).status_code,302)
