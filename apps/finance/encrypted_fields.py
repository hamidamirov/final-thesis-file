from django.db import models
from django.db.utils import NotSupportedError
from .encryption import decrypt, encrypt

class EncryptedStorage:
    def get_internal_type(self):
        return "TextField"

    def db_type(self, connection):
        return connection.data_types["TextField"]

    @property
    def encryption_context(self):
        return self.model._meta.db_table + "." + self.column

    def from_db_value(self, value, expression, connection):
        if value is None:
            return None
        return self.to_python(decrypt(value, self.encryption_context))

    def get_prep_value(self, value):
        if value is None:
            return None
        if hasattr(value, "resolve_expression"):
            raise NotSupportedError("Encrypted values require application-level arithmetic.")
        return encrypt(self.to_python(value), self.encryption_context)

    def get_db_prep_value(self, value, connection, prepared=False):
        return value if prepared else self.get_prep_value(value)

    def get_db_prep_save(self, value, connection):
        return self.get_prep_value(value)

    def get_lookup(self, lookup_name):
        if lookup_name != "isnull":
            raise NotSupportedError("Encrypted fields cannot be searched with SQL lookups.")
        return super().get_lookup(lookup_name)

class EncryptedDecimalField(EncryptedStorage, models.DecimalField):
    """Decimal validation/forms with authenticated encrypted TEXT storage."""

    def formfield(self, **kwargs):
        from apps.core.numeric_fields import MoneyField
        kwargs.setdefault("form_class", MoneyField)
        return super().formfield(**kwargs)

class EncryptedCharField(EncryptedStorage, models.CharField):
    """Bounded text validation/forms with authenticated encrypted TEXT storage."""
