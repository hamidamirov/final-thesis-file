from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from apps.finance.encryption import decrypt, keyring
from importlib import import_module

class Command(BaseCommand):
    help = "Verify encrypted financial columns without printing personal values."
    def handle(self, *args, **options):
        keyring()
        fields = import_module("apps.finance.migrations.0023_encrypted_financial_fields").FIELDS
        checked = 0
        for table, names in fields.items():
            with connection.cursor() as cursor:
                cursor.execute("SELECT " + ", ".join(connection.ops.quote_name(name) for name in names) + " FROM " + connection.ops.quote_name(table))
                for row in cursor.fetchall():
                    for name, value in zip(names, row):
                        if value is not None:
                            try: decrypt(value, table + "." + name)
                            except Exception:
                                raise CommandError("Encryption verification failed; no personal values were logged.") from None
                            checked += 1
        self.stdout.write(self.style.SUCCESS(f"Verified {checked} encrypted field values. No plaintext values printed."))
