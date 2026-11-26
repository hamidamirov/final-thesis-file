from ipaddress import ip_address
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.forms import PasswordResetForm
from django.core.exceptions import ValidationError

from .ui_text import ui_lazy


def public_reset_origin():
    raw = settings.SITE_PUBLIC_URL.strip().rstrip("/")
    url = urlsplit(raw)
    hostname = (url.hostname or "").lower()
    invalid = (url.scheme != "https" or not hostname or url.username or url.password
               or url.path not in ("", "/") or url.query or url.fragment
               or hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal", ".test"))
               or "." not in hostname)
    try:
        invalid = invalid or not ip_address(hostname).is_global
    except ValueError:
        pass
    if invalid:
        raise ValidationError(ui_lazy("Password reset is not configured. Please contact support."))
    return url.netloc


class PublicPasswordResetForm(PasswordResetForm):
    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request

    def reset_origin(self):
        # Development accounts belong to the local database: keep their reset
        # links on the same loopback host and port, even if a public URL is set.
        if settings.DEBUG and self.request is not None:
            host = self.request.get_host()
            hostname = urlsplit("//" + host).hostname
            try:
                is_loopback = ip_address(hostname).is_loopback
            except ValueError:
                is_loopback = hostname == "localhost"
            if is_loopback:
                return host, self.request.is_secure()
        return public_reset_origin(), True

    def clean(self):
        data = super().clean()
        self.reset_origin()
        return data

    def save(self, **kwargs):
        domain, use_https = self.reset_origin()
        kwargs.update(domain_override=domain, use_https=use_https)
        return super().save(**kwargs)
