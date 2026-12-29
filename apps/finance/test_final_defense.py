import re
from decimal import Decimal
from importlib import import_module
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from apps.core.final_defense_ui_text import FINAL_DEFENSE_UI_TEXT
from apps.core.ui_text import translate_ui
from .categories import CATEGORY_TREE
from .forms import RegistrationForm
from .models import Budget, Transaction, SavingsGoal, StudentProfile, FinancialTip, SavingChallenge, PendingRegistration

class FinalDefenseTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("final-owner")
        self.client.force_login(self.user)

    def transaction_data(self, **overrides):
        return {"form_type": "transaction", "type": "expense", "category_choice": "Food", "subcategory": "Coffee", "amount": "2.50", "date": timezone.localdate().isoformat(), **overrides}

    def test_delete_all_transactions_requires_confirmation_and_is_user_scoped(self):
        other = get_user_model().objects.create_user("bulk-delete-other")
        own = Transaction.objects.create(
            user=self.user, type="expense", category="Food", amount="2.50"
        )
        foreign = Transaction.objects.create(
            user=other, type="income", category="Salary", amount="100.00"
        )

        confirmation = self.client.get(reverse("transaction_delete_all"))
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "Delete all transactions?")
        self.assertContains(confirmation, "This will permanently delete all of your transactions")
        self.assertTrue(Transaction.objects.filter(pk=own.pk).exists())

        response = self.client.post(reverse("transaction_delete_all"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("home"))
        self.assertFalse(Transaction.objects.filter(pk=own.pk).exists())
        self.assertTrue(Transaction.objects.filter(pk=foreign.pk).exists())

    def test_dashboard_has_quick_period_buttons_and_updates_report_totals(self):
        today = timezone.localdate()
        Transaction.objects.create(user=self.user, type="income", category="Income", amount="25.00", date=today)
        response = self.client.get(reverse("dashboard"), {"period": "daily"})
        self.assertContains(response, 'name="period" value="daily"')
        self.assertContains(response, 'name="period" value="yearly"')
        self.assertContains(response, 'aria-current="true"')
        self.assertEqual(response.context["income_total"], Decimal("25.00"))

    def test_category_subcategory_validation_and_custom_categories(self):
        self.assertEqual(self.client.post(reverse("dashboard"), self.transaction_data()).status_code, 302)
        item = Transaction.objects.get(user=self.user)
        self.assertEqual((item.category, item.subcategory, item.amount), ("Food", "Coffee", Decimal("2.50")))
        response = self.client.post(reverse("dashboard"), self.transaction_data(subcategory="Fuel"))
        self.assertIn("subcategory", response.context["form"].errors)
        response = self.client.post(reverse("dashboard"), self.transaction_data(category_choice="Income", subcategory="Salary"))
        self.assertIn("category_choice", response.context["form"].errors)
        response = self.client.post(reverse("dashboard"), self.transaction_data(category_choice="__custom_category__", category="Personal hobby", subcategory=""))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Transaction.objects.filter(user=self.user, category="Personal hobby").exists())

    def test_legacy_food_alias_keeps_subcategories_available(self):
        from .forms import TransactionForm
        form = TransactionForm(self.transaction_data(category_choice="yemey"), categories=[("expense", "yemey")])
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["subcategory"], "Coffee")
        self.assertEqual(form.category_tree["yemey"], form.category_tree["Food"])

    def test_parent_budget_includes_legacy_and_new_subcategories(self):
        Budget.objects.create(user=self.user, category="Food", amount=100)
        Transaction.objects.create(user=self.user, type="expense", category="Coffee", amount=10)
        Transaction.objects.create(user=self.user, type="expense", category="Food", subcategory="Groceries", amount=20)
        response = self.client.get(reverse("dashboard"))
        budget = list(response.context["budgets"])[0]
        self.assertEqual(budget.spent, Decimal("30"))
        self.assertEqual(budget.remaining, Decimal("70"))
        self.assertEqual(response.context["report_expense_categories"][0]["category"], "Food")
        self.assertEqual(response.context["report_expense_categories"][0]["total"], Decimal("30"))

    def test_subcategory_search_and_export_preserve_hierarchy(self):
        Transaction.objects.create(user=self.user, type="expense", category="Food", subcategory="Coffee", amount=10)
        response = self.client.get(reverse("dashboard"), {"q": "Coffee"})
        self.assertEqual(len(response.context["transactions"]), 1)
        response = self.client.get(reverse("monthly_report_csv"))
        self.assertContains(response, "Food / Coffee")
        session=self.client.session;session["site_language"]="uk";session.save()
        self.assertEqual(len(self.client.get(reverse("dashboard"), {"q": translate_ui("Coffee","uk")}).context["transactions"]), 1)

    def test_signup_requires_agreement_and_records_version_after_otp(self):
        self.client.logout()
        data={"username":"legal-user","email":"legal@example.com","password1":"Different-code-584!","password2":"Different-code-584!"}
        response=self.client.post(reverse("signup"),data)
        self.assertIn("accept_terms",response.context["form"].errors)
        self.assertFalse(PendingRegistration.objects.filter(email=data["email"]).exists())
        self.assertEqual(self.client.post(reverse("signup"),{**data,"accept_terms":"on"}).status_code,302)
        pending=PendingRegistration.objects.get(email=data["email"])
        self.assertIsNotNone(pending.terms_accepted_at)
        code=re.search(r"verification code is ([0-9]{6})\.",mail.outbox[-1].body)[1]
        self.client.post(reverse("signup_verify"),{"code":code})
        profile=StudentProfile.objects.get(user__username="legal-user")
        self.assertEqual(profile.terms_version,settings.LEGAL_VERSION)
        self.assertIsNotNone(profile.terms_accepted_at)
        self.assertEqual(profile.account_type,"other")

    def test_policy_pages_are_public_localized_and_theme_aware(self):
        self.client.logout()
        for language in ("en","az","lt","uk"):
            for theme in ("light","dark"):
                session=self.client.session;session.update({"site_language":language,"site_theme":theme});session.save()
                for name,title in (("privacy_policy","Privacy Policy"),("terms","Terms and Conditions")):
                    response=self.client.get(reverse(name))
                    self.assertContains(response,translate_ui(title,language))
                    self.assertContains(response,f'data-theme="{theme}"')
                    self.assertContains(response,settings.LEGAL_VERSION)

    def test_every_new_text_and_taxonomy_entry_has_translations(self):
        labels=set(FINAL_DEFENSE_UI_TEXT)|set(CATEGORY_TREE)|{child for children in CATEGORY_TREE.values() for child in children}
        for label in labels:
            for language in ("az","lt","uk"):
                self.assertNotEqual(translate_ui(label,language),label,(label,language))

    def test_seed_content_is_idempotent_and_preserves_old_content(self):
        module=import_module("apps.finance.migrations.0026_final_defense_content")
        class Schema: pass
        schema=Schema();schema.connection=connection
        before=(FinancialTip.objects.count(),SavingChallenge.objects.count())
        module.add_content(apps,schema);module.add_content(apps,schema)
        self.assertEqual((FinancialTip.objects.count(),SavingChallenge.objects.count()),before)
        self.assertEqual(SavingChallenge.objects.get(title=module.CHALLENGES[0][0]).task_frequency,"daily")
        self.assertEqual(SavingChallenge.objects.get(title=module.CHALLENGES[1][0]).task_frequency,"weekly")

    def test_one_cent_is_valid_and_financial_endpoints_ignore_other_user_id(self):
        self.assertEqual(self.client.post(reverse("dashboard"),self.transaction_data(amount="0.01")).status_code,302)
        other=get_user_model().objects.create_user("another-final")
        Transaction.objects.create(user=other,type="income",category="Secret income",amount=9999,note="Other secret note")
        response=self.client.get(reverse("dashboard"),{"user_id":other.pk})
        self.assertEqual(response.context["income_total"],0)
        self.assertNotContains(response,"Other secret note")
        self.assertNotContains(self.client.get(reverse("monthly_report_csv"),{"user_id":other.pk}),"Other secret note")
        self.assertEqual(self.client.get("/api/transactions/").status_code,404)

    @override_settings(DEBUG=False,SECURE_SSL_REDIRECT=True,SECURE_PROXY_SSL_HEADER=None)
    def test_production_configuration_redirects_http_to_https(self):
        response=self.client.get(reverse("privacy_policy"))
        self.assertEqual(response.status_code,301)
        self.assertTrue(response["Location"].startswith("https://"))
        self.assertEqual(self.client.get(reverse("privacy_policy"),secure=True).status_code,200)

    def test_unreadable_ciphertext_returns_safe_error_page(self):
        item=Transaction.objects.create(user=self.user,type="expense",category="Food",amount=12,note="Private text")
        with connection.cursor() as cursor:
            cursor.execute("UPDATE finance_transaction SET amount=%s WHERE id=%s",["invalid-ciphertext",item.pk])
        response=self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code,503)
        self.assertNotContains(response,"Private text",status_code=503)
        self.assertNotContains(response,"Traceback",status_code=503)
