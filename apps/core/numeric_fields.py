"""Shared input policy; existing financial database values remain unchanged."""
import re
from decimal import Decimal

from django import forms

from .ui_text import ui_lazy

MAX_MONEY = Decimal("99999999.99")
MONEY_LIMIT = "Maximum amount: 99,999,999.99 EUR"
MONEY_FORMAT = "Use digits only"


class MoneyInput(forms.TextInput):
    def __init__(self, attrs=None):
        super().__init__({
            "inputmode": "decimal", "data-money-input": "", "maxlength": "11",
            "pattern": r"(?:[0-9]{1,8}(?:[.,][0-9]{1,2})?|[.,][0-9]{1,2})",
            **(attrs or {}),
        })


class MoneyField(forms.DecimalField):
    widget = MoneyInput

    def __init__(self, *args, **kwargs):
        kwargs.update(max_digits=10, decimal_places=2, max_value=MAX_MONEY)
        errors = dict(kwargs.pop("error_messages", {}) or {})
        errors.update(invalid=ui_lazy(MONEY_FORMAT), max_value=ui_lazy(MONEY_LIMIT),
                      max_digits=ui_lazy(MONEY_LIMIT), max_whole_digits=ui_lazy(MONEY_LIMIT),
                      max_decimal_places=ui_lazy(MONEY_FORMAT))
        super().__init__(*args, error_messages=errors, **kwargs)

    def to_python(self, value):
        if value in self.empty_values:
            return None
        text = str(value).strip()
        if not re.fullmatch(r"(?:[0-9]+(?:[.,][0-9]{0,2})?|[.,][0-9]{1,2})", text):
            raise forms.ValidationError(ui_lazy(MONEY_FORMAT), code="invalid")
        if len(re.split(r"[.,]", text, maxsplit=1)[0]) > 8:
            raise forms.ValidationError(ui_lazy(MONEY_LIMIT), code="max_value")
        return super().to_python(text.replace(",", "."))
