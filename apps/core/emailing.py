"""Transactional mail using the configured provider; never log message bodies."""
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import EmailMessage, get_connection


def send_transactional_mail(subject, body, recipient):
    message = EmailMessage(subject, body, settings.DEFAULT_FROM_EMAIL, [recipient],
                           connection=get_connection(timeout=settings.EMAIL_TIMEOUT))
    # Django generates standards-compliant Date and Message-ID headers.
    message.encoding = "utf-8"
    try:
        return message.send()
    except (OSError, SMTPException):
        return 0
