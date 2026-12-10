from datetime import date, timedelta
from decimal import Decimal
from importlib import import_module
from io import BytesIO
import re
from unittest.mock import patch
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.thesis_ui_text import THESIS_UI_TEXT
from apps.core.ui_text import translate_ui
from .challenges import prepare_entries
from .forms import RegistrationForm, SavingsGoalForm
from .models import ChallengeTask, SavingChallenge, SavingsGoal, Transaction, UserChallenge
from .report_export import monthly_workbook
from .savings_plans import savings_plan


class PreDefenseTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("tester", "student@example.com", "Secure-existing-42!")
        self.client.force_login(self.user)

    def test_username_limit_does_not_modify_existing_accounts(self):
        old = get_user_model().objects.create_user("existing-long-username", email="legacy@example.com", password="Secure-existing-42!")
        for name, valid in (("abcdefghijkl", True), ("abcdefghijklm", False)):
            form = RegistrationForm({"username": name, "email": "new@example.com", "accept_terms": True, "password1": "Safe-new-code-42!", "password2": "Safe-new-code-42!"})
            self.assertEqual(form.is_valid(), valid, form.errors)
        self.assertEqual(RegistrationForm().fields["username"].widget.attrs["maxlength"], 12)
        old.refresh_from_db()
        self.assertEqual(old.username, "existing-long-username")
        self.client.logout()
        response = self.client.post(reverse("login"), {"username": old.username, "password": "Secure-existing-42!"})
        self.assertRedirects(response, reverse("login_verify"), fetch_redirect_response=False)

    def test_lowercase_is_required_for_new_passwords(self):
        with self.assertRaises(ValidationError):
            validate_password("ONLYUPPERCASE42!")
        validate_password("New-safe-code-42!")

    def test_duplicate_signup_username_returns_form_error_without_sending_code(self):
        from .models import PendingRegistration
        self.client.logout()
        for username in ("tester", "TESTER"):
            with self.subTest(username=username):
                response = self.client.post(reverse("signup"), {
                    "username": username, "email": "new@example.com",
                    "accept_terms": True, "password1": "Safe-new-code-42!", "password2": "Safe-new-code-42!",
                })
                self.assertEqual(response.status_code, 200)
                self.assertIn("username", response.context["form"].errors)
        self.assertFalse(PendingRegistration.objects.filter(email="new@example.com").exists())
        self.assertFalse(mail.outbox)
        self.assertEqual(get_user_model().objects.filter(username="tester").count(), 1)

    def test_all_new_translations_exist(self):
        for key in THESIS_UI_TEXT:
            for language in ("az", "lt", "uk"):
                self.assertNotEqual(translate_ui(key, language), key, (key, language))

    def test_four_languages_and_both_theme_templates(self):
        for language in ("en", "az", "lt", "uk"):
            for theme in ("light", "dark"):
                session = self.client.session
                session.update({"site_language": language, "site_theme": theme})
                session.save()
                response = self.client.get(reverse("dashboard"))
                self.assertContains(response, f'data-theme="{theme}"')
                self.assertContains(response, translate_ui("Password strength", language))
                self.assertContains(response, translate_ui("Start challenge", language))
        self.client.logout()
        response = self.client.get(reverse("home"))
        self.assertContains(response, "© 2026 Hamid Amirov · Information Systems and Cyber Security (ISCS) · Vilnius University")

    def test_calendar_months_weekly_rounding_and_custom_plan(self):
        goal = SavingsGoal(user=self.user, name="Laptop", target_amount=Decimal("3000"), saved_amount=Decimal("0"), target_date=date(2027, 11, 26))
        plan = savings_plan(goal, date(2027, 1, 26))
        self.assertEqual(plan["recommended_amount"], Decimal("300.00"))
        self.assertEqual(plan["periods_remaining"], 10)
        goal.plan_frequency = "weekly"
        goal.target_amount = Decimal("100")
        goal.target_date = date(2027, 2, 10)
        goal.custom_plan_amount = Decimal("20")
        self.assertEqual(savings_plan(goal, date(2027, 1, 26))["recommended_amount"], Decimal("33.34"))
        goal.saved_amount = Decimal("40")
        self.assertEqual(savings_plan(goal, date(2027, 1, 26))["recommended_amount"], Decimal("20.00"))
        self.assertEqual(goal.custom_plan_amount, Decimal("20"))

    def test_plan_expired_completed_and_missing_deadline(self):
        today = timezone.localdate()
        goal = SavingsGoal(user=self.user, target_amount=Decimal("100"), saved_amount=Decimal("30"), target_date=today)
        self.assertEqual(savings_plan(goal)["recommended_amount"], Decimal("70.00"))
        goal.target_date = today - timedelta(days=1)
        self.assertEqual(savings_plan(goal)["plan_status"], "Expired")
        self.assertIsNone(savings_plan(goal)["recommended_amount"])
        goal.saved_amount = Decimal("120")
        self.assertEqual(savings_plan(goal)["progress_percent"], 100)
        self.assertEqual(savings_plan(goal)["recommended_amount"], 0)
        goal.saved_amount = Decimal("10")
        goal.target_date = None
        self.assertIsNone(savings_plan(goal)["recommended_amount"])

    def test_daily_savings_plan_creation_editing_and_recalculation(self):
        today = timezone.localdate()
        response = self.client.post(reverse("dashboard"), {
            "form_type": "savings_goal", "name": "Daily plan", "target_amount": "100",
            "target_date": today + timedelta(days=3), "plan_frequency": "daily", "custom_plan_amount": "25",
        })
        self.assertEqual(response.status_code, 302)
        goal = SavingsGoal.objects.get(user=self.user)
        self.assertEqual(goal.name, "Daily plan")
        self.assertEqual(goal.plan_frequency, "daily")
        self.assertEqual(savings_plan(goal)["recommended_amount"], Decimal("33.34"))
        self.client.post(reverse("dashboard"), {"form_type": "goal_contribution", "goal_id": goal.pk, "amount": "40"})
        goal.refresh_from_db()
        self.assertEqual(savings_plan(goal)["recommended_amount"], Decimal("20.00"))
        self.assertIsNone(goal.custom_plan_amount)
        response = self.client.post(reverse("savings_goal_edit", args=[goal.pk]), {
            "name": goal.name, "target_amount": "100", "target_date": today,
            "plan_frequency": "daily", "custom_plan_amount": "30",
        })
        self.assertEqual(response.status_code, 302)
        goal.refresh_from_db()
        self.assertEqual(savings_plan(goal)["recommended_amount"], Decimal("60.00"))
        goal.target_date = today - timedelta(days=1)
        self.assertIsNone(savings_plan(goal)["recommended_amount"])
        goal.saved_amount = Decimal("100")
        self.assertEqual(savings_plan(goal)["recommended_amount"], Decimal("0.00"))

    def test_contributions_recalculate_and_deny_other_user(self):
        goal = SavingsGoal.objects.create(user=self.user, name="Plan", target_amount=3000, target_date=timezone.localdate() + timedelta(days=70), plan_frequency="weekly", custom_plan_amount=200)
        self.client.post(reverse("dashboard"), {"form_type": "goal_contribution", "goal_id": goal.pk, "amount": "1000"})
        goal.refresh_from_db()
        self.assertEqual(goal.saved_amount, 1000)
        self.assertEqual(goal.custom_plan_amount, 200)
        self.assertEqual(savings_plan(goal)["recommended_amount"], Decimal("200"))
        for amount in ("-1", "0", "NaN", "10000000000"):
            self.client.post(reverse("dashboard"), {"form_type": "goal_contribution", "goal_id": goal.pk, "amount": amount})
        goal.refresh_from_db()
        self.assertEqual(goal.saved_amount, 1000)
        other = get_user_model().objects.create_user("someone")
        self.client.force_login(other)
        for name in ("savings_goal_edit", "savings_goal_delete"):
            self.assertEqual(self.client.get(reverse(name, args=[goal.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("dashboard"), {"form_type": "goal_contribution", "goal_id": goal.pk, "amount": "20"}).status_code, 404)

    def test_goal_form_validates_plan_and_deadline(self):
        data = {"name": "Laptop", "target_amount": "1000", "target_date": timezone.localdate(), "plan_frequency": "monthly", "custom_plan_amount": "25"}
        self.assertTrue(SavingsGoalForm(data).is_valid())
        self.assertNotIn("custom_plan_amount", SavingsGoalForm().fields)
        for field, value in (("target_amount", "-1"), ("target_date", ""), ("plan_frequency", "invalid")):
            form = SavingsGoalForm({**data, field: value})
            self.assertFalse(form.is_valid(), field)

    def start_challenge(self, frequency="daily", days=7, offset=2):
        challenge = SavingChallenge.objects.create(title="Save daily", description="Skip one unnecessary purchase each period.", duration_days=days, task_frequency=frequency)
        response = self.client.post(reverse("dashboard"), {"challenge_action": "start", "challenge_id": challenge.pk, "start_date": timezone.localdate() - timedelta(days=offset)})
        self.assertEqual(response.status_code, 302)
        return UserChallenge.objects.get(user=self.user, challenge=challenge)

    def complete_task(self, entry, task):
        return self.client.post(reverse("dashboard"), {"challenge_action": "task", "enrollment_id": entry.pk, "task_id": task.pk})

    def test_daily_tasks_progress_repeated_posts_and_future_tasks(self):
        entry = self.start_challenge()
        tasks = list(entry.tasks.all())
        for task in tasks[:3]:
            self.complete_task(entry, task)
        self.complete_task(entry, tasks[0])
        self.complete_task(entry, tasks[3])
        prepared = prepare_entries(self.user)[0]
        self.assertEqual(prepared.completed_tasks, 3)
        self.assertEqual(prepared.progress_percent, 43)
        self.assertIsNone(prepared.completed_at)
        self.client.logout()
        self.client.force_login(self.user)
        self.assertEqual(prepare_entries(self.user)[0].completed_tasks, 3)
        other = get_user_model().objects.create_user("other")
        self.client.force_login(other)
        self.assertEqual(self.complete_task(entry, tasks[3]).status_code, 404)

    def test_weekly_completion_and_inactive_history_survives(self):
        entry = self.start_challenge("weekly", 14, 7)
        self.assertEqual(entry.total_tasks, 2)
        for task in entry.tasks.all():
            self.complete_task(entry, task)
        entry.refresh_from_db()
        self.assertIsNotNone(entry.completed_at)
        entry.challenge.is_active = False
        entry.challenge.duration_days = 100
        entry.challenge.save()
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["completed_challenges"][0].total_tasks, 2)
        self.assertEqual(response.context["completed_challenges"][0].progress_percent, 100)

    def test_malformed_challenge_ids_and_csrf_are_rejected(self):
        from django.test import Client
        for value in ("invalid", "0", "-1", "9" * 100, "١"):
            response = self.client.post(reverse("dashboard"), {"challenge_action": "start", "challenge_id": value})
            self.assertEqual(response.status_code, 404)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse("dashboard"), {"challenge_action": "start", "challenge_id": "1"}).status_code, 403)

    def test_reset_removes_all_own_enrollments_only_after_confirmation(self):
        entry = self.start_challenge("weekly", 14, 7)
        for task in entry.tasks.all():
            self.complete_task(entry, task)
        active = self.start_challenge()
        self.complete_task(active, active.tasks.first())
        other_user = get_user_model().objects.create_user("reset-other")
        other_entry = UserChallenge.objects.create(user=other_user, challenge=entry.challenge)
        other_task = ChallengeTask.objects.create(enrollment=other_entry, position=1, completed_at=timezone.now())
        goal = SavingsGoal.objects.create(user=self.user, name="Keep goal", target_amount=100, saved_amount=25)
        definition_ids = set(SavingChallenge.objects.values_list("pk", flat=True))
        url = reverse("reset_challenges")
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url).status_code, 400)
        self.assertEqual(UserChallenge.objects.filter(user=self.user).count(), 2)
        self.assertRedirects(self.client.post(url, {"confirm": "yes", "user_id": other_user.pk}), "/dashboard/#saving-challenges")
        self.assertFalse(UserChallenge.objects.filter(user=self.user).exists())
        self.assertFalse(ChallengeTask.objects.filter(enrollment__user=self.user).exists())
        self.assertTrue(UserChallenge.objects.filter(pk=other_entry.pk).exists())
        self.assertTrue(ChallengeTask.objects.filter(pk=other_task.pk, completed_at__isnull=False).exists())
        self.assertEqual(set(SavingChallenge.objects.values_list("pk", flat=True)), definition_ids)
        goal.refresh_from_db()
        self.assertEqual(goal.saved_amount, 25)

    def test_reset_requires_login_and_csrf(self):
        from django.test import Client
        self.start_challenge()
        url = reverse("reset_challenges")
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(url, {"confirm": "yes"}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self.client.post(url, {"confirm": "yes"}).status_code, 302)
        self.assertTrue(UserChallenge.objects.filter(user=self.user).exists())

    def test_old_restart_url_redirects_without_resetting_progress(self):
        entry = self.start_challenge()
        self.complete_task(entry, entry.tasks.first())
        old_url = f"/challenges/{entry.pk}/restart/"
        self.assertRedirects(self.client.get(old_url), reverse("reset_challenges"))
        self.assertRedirects(self.client.post(old_url, {"confirm": "yes"}), reverse("reset_challenges"))
        self.assertTrue(UserChallenge.objects.filter(pk=entry.pk).exists())
        self.assertEqual(entry.tasks.filter(completed_at__isnull=False).count(), 1)

    def test_reset_returns_first_visit_cards_and_can_start_again(self):
        entry = self.start_challenge()
        url = reverse("reset_challenges")
        for language in ("en", "az", "lt", "uk"):
            for theme in ("light", "dark"):
                session = self.client.session
                session.update({"site_language": language, "site_theme": theme})
                session.save()
                response = self.client.get(url)
                self.assertContains(response, translate_ui("Reset saving challenges?", language))
                self.assertContains(response, f'data-theme="{theme}"')
        self.assertEqual(self.client.post(url, {"confirm": "yes"}).status_code, 302)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["active_challenges"], [])
        self.assertEqual(response.context["completed_challenges"], [])
        self.assertEqual(response.context["challenge_history"], [])
        self.assertIn(entry.challenge_id, [item.pk for item in response.context["saving_challenges"]])
        self.assertContains(response, translate_ui("Start challenge", "uk"))
        self.assertNotContains(response, translate_ui("Active challenges", "uk"))
        self.assertNotContains(response, translate_ui("Challenge history", "uk"))
        challenge_html = response.content.decode().split('id="saving-challenges"', 1)[1].split('</section>', 1)[0]
        self.assertNotIn('type="date" name="start_date"', challenge_html)
        self.assertEqual(self.client.post(reverse("dashboard"), {
            "challenge_action": "start", "challenge_id": entry.challenge_id,
            "start_date": timezone.localdate(),
        }).status_code, 302)
        new_entry = UserChallenge.objects.get(user=self.user, challenge=entry.challenge)
        self.assertNotEqual(new_entry.pk, entry.pk)
        self.assertFalse(new_entry.tasks.filter(completed_at__isnull=False).exists())

    def test_migration_preserves_old_completed_and_active_challenges(self):
        challenge = SavingChallenge.objects.create(title="Old challenge", description="Old", duration_days=3)
        old = UserChallenge.objects.create(user=self.user, challenge=challenge, completed_at=timezone.now())
        module = import_module("apps.finance.migrations.0020_preserve_challenge_progress")
        class Schema:
            pass
        schema = Schema()
        schema.connection = connection
        module.backfill_tasks(apps, schema)
        old.refresh_from_db()
        self.assertIsNotNone(old.completed_at)
        self.assertEqual(old.tasks.filter(completed_at__isnull=False).count(), 3)
        self.assertEqual(old.total_tasks, 3)

    def test_excel_signed_values_formulas_cached_totals_and_empty_report(self):
        entries = [Transaction(type=kind, amount=Decimal(amount), category="Food", date=timezone.localdate(), note="=untrusted") for kind, amount in (("income", "1500"), ("expense", "400"), ("expense", "100"))]
        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        for language in ("en", "az", "lt", "uk"):
            with ZipFile(monthly_workbook(None, iter(entries), Decimal(1500), Decimal(500), language)) as book:
                sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
                for cell, value in (("D2", "1500.0"), ("D3", "-500.0"), ("D4", "1000.0"), ("D7", "1500"), ("D8", "-400"), ("D9", "-100")):
                    self.assertEqual(Decimal(sheet.find(f".//s:c[@r='{cell}']/s:v", ns).text), Decimal(value))
                self.assertEqual(sheet.find(".//s:c[@r='D4']/s:f", ns).text, "SUM(D2:D3)")
                self.assertEqual(sheet.find(".//s:c[@r='D2']/s:f", ns).text, 'SUMIF(D7:D9,">0",D7:D9)')
                self.assertIsNone(sheet.find(".//s:c[@r='E7']/s:f", ns))
                self.assertIn("FF63A27D", book.read("xl/styles.xml").decode())
        with ZipFile(monthly_workbook(None, [], Decimal(0), Decimal(0), "en")) as book:
            self.assertNotIn("D7:D6", book.read("xl/worksheets/sheet1.xml").decode())

    @override_settings(SITE_PUBLIC_URL="https://budget.example.com")
    def test_reset_link_uses_public_origin_and_can_only_be_used_once(self):
        self.client.logout()
        response = self.client.post(reverse("password_reset"), {"email": self.user.email}, HTTP_HOST="localhost")
        self.assertEqual(response.status_code, 302)
        body = mail.outbox[-1].body
        url = re.search(r"https://budget.example.com/\S+", body)[0]
        self.assertNotIn("localhost", body)
        response = self.client.get(urlsplit(url).path)
        self.assertEqual(response.status_code, 302)
        reset_path = response["Location"]
        self.assertContains(self.client.get(reset_path), "data-password-strength")
        self.client.post(reset_path, {"new_password1": "Updated-pass-965!", "new_password2": "Updated-pass-965!"})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Updated-pass-965!"))
        self.assertRedirects(self.client.post(reverse("login"), {"username": self.user.username, "password": "Updated-pass-965!"}), reverse("login_verify"), fetch_redirect_response=False)
        self.assertFalse(self.client.get(urlsplit(url).path).context["validlink"])

    @override_settings(DEBUG=False)
    def test_reset_never_emails_a_local_or_unconfigured_link(self):
        self.client.logout()
        for origin in ("", "http://budget.example.com", "https://127.0.0.1", "https://192.168.1.10", "https://localhost"):
            with override_settings(SITE_PUBLIC_URL=origin):
                response = self.client.post(reverse("password_reset"), {"email": self.user.email})
                self.assertContains(response, "Password reset is not configured")
        self.assertFalse(mail.outbox)

    @override_settings(DEBUG=True, SITE_PUBLIC_URL="", ALLOWED_HOSTS=["localhost", "127.0.0.1", "testserver"])
    def test_local_reset_uses_development_host_and_password_can_be_changed(self):
        self.client.logout()
        response = self.client.post(reverse("password_reset"), {"email": self.user.email}, HTTP_HOST="127.0.0.1:8000")
        self.assertEqual(response.status_code, 302)
        url = re.search(r"http://127\.0\.0\.1:8000/\S+", mail.outbox[-1].body)[0]
        response = self.client.get(urlsplit(url).path, HTTP_HOST="127.0.0.1:8000")
        reset_path = response["Location"]
        response = self.client.post(reset_path, {
            "new_password1": "Local-updated-965!", "new_password2": "Local-updated-965!",
        }, HTTP_HOST="127.0.0.1:8000")
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Local-updated-965!"))
        response = self.client.post(reverse("password_reset"), {"email": self.user.email}, HTTP_HOST="localhost:8080")
        self.assertEqual(response.status_code, 302)
        self.assertIn("http://localhost:8080/accounts/reset/", mail.outbox[-1].body)

    @override_settings(DEBUG=True, SITE_PUBLIC_URL="", ALLOWED_HOSTS=["budget.example.com"])
    def test_development_mode_does_not_trust_arbitrary_hosts(self):
        self.client.logout()
        response = self.client.post(reverse("password_reset"), {"email": self.user.email}, HTTP_HOST="budget.example.com")
        self.assertContains(response, "Password reset is not configured")
        self.assertFalse(mail.outbox)

    @override_settings(SITE_PUBLIC_URL="https://budget.example.com", PASSWORD_RESET_TIMEOUT=1)
    def test_expired_reset_token_is_rejected(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.http import urlsafe_base64_encode
        from django.utils.encoding import force_bytes
        token = default_token_generator.make_token(self.user)
        with patch.object(default_token_generator, "_now", return_value=default_token_generator._now() + timedelta(seconds=2)):
            response = self.client.get(reverse("password_reset_confirm", args=[urlsafe_base64_encode(force_bytes(self.user.pk)), token]))
        self.assertFalse(response.context["validlink"])
