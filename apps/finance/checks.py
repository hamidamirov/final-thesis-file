from django.core.checks import Error, Tags, register
from django.core.exceptions import ImproperlyConfigured
from .encryption import keyring

@register(Tags.security)
def financial_key_check(app_configs, **kwargs):
    try:
        keyring()
    except ImproperlyConfigured:
        return [Error("A valid independent financial encryption key is required.", hint="Set FINANCIAL_ENCRYPTION_KEY outside source control; never replace a key without keeping the old one.", id="finance.E001")]
    return []
