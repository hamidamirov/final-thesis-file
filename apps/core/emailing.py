"""Transactional mail using the configured provider; never log message bodies."""
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.template.loader import render_to_string
from django.utils.translation import get_language

from .ui_text import localize_ui


def send_transactional_mail(subject, body, recipient, *, verification_code=None):
    message = EmailMultiAlternatives(subject, body, settings.DEFAULT_FROM_EMAIL, [recipient],
                           connection=get_connection(timeout=settings.EMAIL_TIMEOUT))
    # Django generates standards-compliant Date and Message-ID headers.
    message.encoding = "utf-8"
    if verification_code is not None:
        html = render_to_string("emails/verification_code.html", {
            "language": (get_language() or "en").split("-")[0],
            "subject": subject,
            "intro": localize_ui("Your StudentBudget verification code:"),
            "code": verification_code,
            "expiry": localize_ui("It expires in 2 minutes. If you did not request this, ignore this email."),
        })
        message.attach_alternative(html, "text/html")
    try:
        return message.send()
    except (OSError, SMTPException):
        return 0
