import base64
from decimal import Decimal
from importlib import import_module
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.db.utils import NotSupportedError
from django.test import TestCase, TransactionTestCase, override_settings
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .encryption import encrypt, decrypt, FinancialDataError
from .models import Transaction, Budget, SavingsGoal

class EncryptionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("crypto-owner")
        self.client.force_login(self.user)

    def test_roundtrip_random_nonce_tampering_and_context_binding(self):
        first = encrypt("42.37", "finance_transaction.amount")
        second = encrypt("42.37", "finance_transaction.amount")
        self.assertNotEqual(first, second)
        self.assertEqual(decrypt(first, "finance_transaction.amount"), "42.37")
        with self.assertRaises(FinancialDataError):
            decrypt(first, "finance_budget.amount")
        with self.assertRaises(FinancialDataError):
            decrypt(first[:-8] + "AAAAAAAA", "finance_transaction.amount")

    def test_raw_database_has_no_plain_amount_note_or_goal_name(self):
        item = Transaction.objects.create(user=self.user, type="expense", category="Food", amount=Decimal("42.37"), note="Private purchase")
        goal = SavingsGoal.objects.create(user=self.user, name="Private future plan", target_amount=1000, saved_amount=200)
        budget = Budget.objects.create(user=self.user, category="Food", amount=100)
        with connection.cursor() as c:
            for table, field, pk in (("finance_transaction", "amount", item.pk), ("finance_transaction", "note", item.pk), ("finance_savingsgoal", "name", goal.pk), ("finance_savingsgoal", "target_amount", goal.pk), ("finance_budget", "amount", budget.pk)):
                c.execute(f"SELECT {field} FROM {table} WHERE id=%s", [pk])
                self.assertTrue(c.fetchone()[0].startswith("sb1."))
        item.refresh_from_db(); goal.refresh_from_db()
        self.assertEqual(item.amount, Decimal("42.37"))
        self.assertEqual(item.note, "Private purchase")
        self.assertEqual(goal.name, "Private future plan")
        self.assertNotIn("42.37", str(item))

    def test_wrong_and_missing_keys_fail_closed_without_secret_in_error(self):
        value = encrypt("42.37", "amount")
        new_key = base64.urlsafe_b64encode(AESGCM.generate_key(bit_length=256)).decode()
        with override_settings(FINANCIAL_ENCRYPTION_KEY=new_key, FINANCIAL_ENCRYPTION_PREVIOUS_KEYS=[]):
            with self.assertRaises(FinancialDataError) as caught:
                decrypt(value, "amount")
            self.assertNotIn("42.37", str(caught.exception))
        with override_settings(FINANCIAL_ENCRYPTION_KEY=""):
            with self.assertRaises(ImproperlyConfigured):
                encrypt("42.37", "amount")

    def test_key_rotation_can_read_old_key(self):
        from django.conf import settings
        original = settings.FINANCIAL_ENCRYPTION_KEY
        value = encrypt("42.37", "amount")
        new_key = base64.urlsafe_b64encode(AESGCM.generate_key(bit_length=256)).decode()
        with override_settings(FINANCIAL_ENCRYPTION_KEY=new_key, FINANCIAL_ENCRYPTION_PREVIOUS_KEYS=[original]):
            self.assertEqual(decrypt(value, "amount"), "42.37")
            rotated = encrypt("42.37", "amount")
        with override_settings(FINANCIAL_ENCRYPTION_KEY=new_key, FINANCIAL_ENCRYPTION_PREVIOUS_KEYS=[]):
            self.assertEqual(decrypt(rotated, "amount"), "42.37")

    def test_note_search_and_financial_totals_still_work(self):
        Transaction.objects.create(user=self.user, type="income", category="Salary", amount=100)
        Transaction.objects.create(user=self.user, type="expense", category="Food", amount=25, note="Lunch search")
        response = self.client.get(reverse("dashboard"), {"q": "Lunch"})
        self.assertEqual(response.context["balance"], Decimal("75"))
        self.assertEqual(len(response.context["transactions"]), 1)
        with self.assertRaises(NotSupportedError):
            Transaction.objects.filter(amount__gt=10).exists()

    def test_every_private_finance_action_checks_owner(self):
        other = get_user_model().objects.create_user("crypto-other")
        item = Transaction.objects.create(user=other, type="expense", category="Food", amount=25)
        goal = SavingsGoal.objects.create(user=other, name="Private goal", target_amount=200)
        budget = Budget.objects.create(user=other, category="Food", amount=100)
        for route, pk in (("transaction_edit", item.pk), ("transaction_delete", item.pk), ("savings_goal_edit", goal.pk), ("savings_goal_delete", goal.pk), ("budget_delete", budget.pk)):
            self.assertEqual(self.client.get(reverse(route, args=[pk])).status_code, 404)
            self.assertEqual(self.client.post(reverse(route, args=[pk]), {}).status_code, 404)

class EncryptionMigrationTests(TransactionTestCase):
    def test_existing_plaintext_is_encrypted_and_reversible(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [("finance", "0022_alter_savingsgoal_plan_frequency")]
        executor.migrate(previous)
        old = executor.loader.project_state(previous).apps
        user = get_user_model().objects.create_user("migration-crypto")
        old_item = old.get_model("finance", "Transaction").objects.create(user_id=user.pk, type="expense", category="Food", amount="17.25", note="Existing private note")
        try:
            executor = MigrationExecutor(connection); executor.migrate(latest)
            item = Transaction.objects.get(pk=old_item.pk)
            self.assertEqual(item.amount, Decimal("17.25"))
            self.assertEqual(item.note, "Existing private note")
            with connection.cursor() as c:
                c.execute("SELECT amount FROM finance_transaction WHERE id=%s", [item.pk])
                self.assertTrue(c.fetchone()[0].startswith("sb1."))
            executor = MigrationExecutor(connection); executor.migrate(previous)
            restored = old.get_model("finance", "Transaction").objects.get(pk=item.pk)
            self.assertEqual(restored.amount, Decimal("17.25"))
            self.assertEqual(restored.note, "Existing private note")
        finally:
            MigrationExecutor(connection).migrate(latest)
