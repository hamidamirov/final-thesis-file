from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from apps.finance.models import Transaction, Budget, SavingsGoal
from apps.finance.encryption import keyring

class Command(BaseCommand):
    help = "Re-encrypt financial values with the active key after a verified backup."
    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true")
    @transaction.atomic
    def handle(self, *args, **options):
        if not options["confirm"]:
            raise CommandError("A verified backup and --confirm are required. Keep previous keys during rotation.")
        keyring()
        count = 0
        for model, fields in ((Transaction, ["amount", "note"]), (Budget, ["amount"]), (SavingsGoal, ["target_amount", "saved_amount", "custom_plan_amount", "name"])):
            for item in model.objects.select_for_update().iterator():
                item.save(update_fields=fields)
                count += 1
        self.stdout.write(self.style.SUCCESS(f"Re-encrypted {count} records. No values printed."))
