"""Money limits are enforced even when browser checks are bypassed."""
import json
import re
from decimal import Decimal

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import override

from apps.core.numeric_fields import MAX_MONEY, MONEY_LIMIT, MoneyField, MoneyInput
from apps.core.ui_text import translate_ui
from .forms import BudgetForm, GoalContributionForm, RegistrationCodeForm, SavingsGoalForm, TransactionForm
from .models import Budget, SavingsGoal, Transaction


class MoneyFieldTests(SimpleTestCase):
    def test_limit_cents_commas_and_normal_values(self):
        field = MoneyField(min_value=Decimal("0.01"))
        for raw, expected in (("99999999.99", MAX_MONEY), ("99999999,99", MAX_MONEY),
                              ("0.01", Decimal("0.01")), (".50", Decimal("0.50")), ("12", Decimal("12"))):
            with self.subTest(raw=raw):
                self.assertEqual(field.clean(raw), expected)
        for raw in ("100000000", "999999999999999999", "000000001", "12.345", "1e3", "NaN", "Infinity", "-1", "+1", "12abc", "1 000", "١٢", "1,2.3", "0"):
            with self.subTest(raw=raw), self.assertRaises(ValidationError):
                field.clean(raw)

    def test_all_financial_forms_use_shared_widget_and_limit(self):
        for form, names in ((BudgetForm(), ("amount",)), (TransactionForm(), ("amount",)),
                            (SavingsGoalForm(), ("target_amount",)), (GoalContributionForm(), ("amount",))):
            for name in names:
                with self.subTest(form=type(form).__name__, field=name):
                    field = form.fields[name]
                    self.assertIsInstance(field, MoneyField)
                    self.assertIsInstance(field.widget, MoneyInput)
                    self.assertIn("data-money-input", str(form[name]))
                    with self.assertRaises(ValidationError):
                        field.clean("100000000")

    def test_warnings_are_localized_in_all_four_languages(self):
        for language in ("en", "az", "lt", "uk"):
            with self.subTest(language=language), override(language):
                with self.assertRaises(ValidationError) as error:
                    MoneyField().clean("100000000")
                self.assertEqual(error.exception.messages, [translate_ui(MONEY_LIMIT, language)])
                if language != "en":
                    self.assertNotEqual(error.exception.messages[0], MONEY_LIMIT)

    def test_verification_codes_keep_their_six_digit_policy(self):
        self.assertTrue(RegistrationCodeForm({"code": "123456"}).is_valid())
        for code in ("12345e", "1234567", "1e0000", "١٢٣٤٥٦"):
            self.assertFalse(RegistrationCodeForm({"code": code}).is_valid())


class MoneyInputFlowTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("money-owner")
        self.client.force_login(self.owner)

    def transaction_data(self, amount):
        return {"form_type": "transaction", "type": "expense", "category_choice": "Food",
                "subcategory": "Coffee", "amount": amount, "date": timezone.localdate().isoformat()}

    def test_forged_transaction_amounts_are_rejected_without_writing(self):
        for amount in ("100000000", "1e3", "coffee", "1.234"):
            response = self.client.post(reverse("dashboard"), self.transaction_data(amount))
            self.assertEqual(response.status_code, 200)
            self.assertIn("amount", response.context["form"].errors)
        self.assertFalse(Transaction.objects.filter(user=self.owner).exists())
        self.assertEqual(self.client.post(reverse("dashboard"), self.transaction_data("99999999,99")).status_code, 302)
        self.assertEqual(Transaction.objects.get(user=self.owner).amount, MAX_MONEY)

    def test_transaction_edit_cannot_bypass_limit(self):
        item = Transaction.objects.create(user=self.owner, type="expense", category="Food", amount=12)
        response = self.client.post(reverse("transaction_edit", args=[item.pk]), self.transaction_data("100000000"))
        self.assertEqual(response.status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.amount, Decimal("12"))

    def test_budget_and_goal_creation_cannot_bypass_limit(self):
        today = timezone.localdate().isoformat()
        response = self.client.post(reverse("dashboard"), {"form_type": "budget", "category": "Food", "month": today, "amount": "100000000"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("amount", response.context["budget_form"].errors)
        self.assertFalse(Budget.objects.filter(user=self.owner).exists())
        response = self.client.post(reverse("dashboard"), {"form_type": "savings_goal", "name": "Trip", "target_date": today, "plan_frequency": "daily", "target_amount": "100000000"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("target_amount", response.context["goal_form"].errors)
        self.assertFalse(SavingsGoal.objects.filter(user=self.owner).exists())

    def test_contributions_and_saved_total_both_respect_limit(self):
        goal = SavingsGoal.objects.create(user=self.owner, name="Trip", target_amount=MAX_MONEY, saved_amount=MAX_MONEY - Decimal("0.01"))
        data = {"form_type": "goal_contribution", "goal_id": goal.pk, "amount": "100000000"}
        response = self.client.post(reverse("dashboard"), data)
        self.assertEqual(response.status_code, 200)
        self.assertIn("amount", list(response.context["savings_goals"])[0].contribution_form.errors)
        data["amount"] = "0.01"
        self.assertEqual(self.client.post(reverse("dashboard"), data).status_code, 302)
        goal.refresh_from_db()
        self.assertEqual(goal.saved_amount, MAX_MONEY)
        self.assertEqual(self.client.post(reverse("dashboard"), data).status_code, 302)
        goal.refresh_from_db()
        self.assertEqual(goal.saved_amount, MAX_MONEY)

    def test_home_loads_shared_validation_in_all_themes_and_languages(self):
        self.client.logout()
        for language in ("en", "az", "lt", "uk"):
            for theme in ("light", "dark"):
                with self.subTest(language=language, theme=theme):
                    session = self.client.session
                    session["site_language"] = language
                    session["site_theme"] = theme
                    session.save()
                    response = self.client.get(reverse("home"))
                    self.assertContains(response, "numeric_validation.js")
                    self.assertContains(response, 'data-money-input')
                    config = json.loads(re.search(r'<script id="numeric-validation-messages" type="application/json">(.*?)</script>', response.content.decode(), re.S)[1])
                    self.assertEqual(config["moneyLimit"], translate_ui(MONEY_LIMIT, language))

    def test_admin_financial_form_factory_uses_same_policy(self):
        # These models stay unregistered in admin; their field form factories
        # still apply the shared policy to any future authorized ModelForm.
        for model in (Transaction, Budget, SavingsGoal):
            self.assertNotIn(model, admin.site._registry)
            for field in model._meta.fields:
                if field.name in ("amount", "target_amount", "saved_amount", "custom_plan_amount"):
                    self.assertIsInstance(field.formfield(), MoneyField)
