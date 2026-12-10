"""Versioned authenticated encryption. Keys never come from the database."""
import base64
import hashlib
import os
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "sb1."

class FinancialDataError(Exception):
    """Generic error: never include plaintext, keys or ciphertext in messages."""


def keyring():
    encoded = [settings.FINANCIAL_ENCRYPTION_KEY, *settings.FINANCIAL_ENCRYPTION_PREVIOUS_KEYS]
    keys = {}
    for value in encoded:
        try:
            raw = base64.b64decode(value.encode("ascii"), altchars=b"-_", validate=True)
            if len(raw) != 32:
                raise ValueError
        except (ValueError, TypeError, UnicodeError):
            raise ImproperlyConfigured("A valid 32-byte FINANCIAL_ENCRYPTION_KEY is required.") from None
        keys[hashlib.sha256(raw).hexdigest()[:16]] = raw
    return keys


def encrypt(value, context):
    keys = keyring()
    identifier = next(iter(keys))
    nonce = os.urandom(12)
    payload = AESGCM(keys[identifier]).encrypt(nonce, str(value).encode("utf-8"), context.encode("utf-8"))
    return PREFIX + identifier + "." + base64.urlsafe_b64encode(nonce + payload).decode("ascii")


def decrypt(value, context):
    keys = keyring()
    try:
        prefix, identifier, payload = value.split(".", 2)
        if prefix != "sb1" or identifier not in keys:
            raise ValueError
        raw = base64.b64decode(payload.encode("ascii"), altchars=b"-_", validate=True)
        return AESGCM(keys[identifier]).decrypt(raw[:12], raw[12:], context.encode("utf-8")).decode("utf-8")
    except (ValueError, TypeError, UnicodeError, InvalidTag, AttributeError):
        raise FinancialDataError("Financial data cannot be read. Contact the server operator.") from None
