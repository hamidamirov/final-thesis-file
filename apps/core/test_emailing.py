from django.core import mail
from django.test import SimpleTestCase, override_settings
from django.utils.translation import override
from apps.core.emailing import send_transactional_mail
from apps.core.ui_text import localize_ui


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class VerificationEmailTests(SimpleTestCase):
    def test_localized_html_and_plain_text_alternatives_preserve_code(self):
        for language in ("en", "az", "lt", "uk"):
            with self.subTest(language=language), override(language):
                body = localize_ui("Your StudentBudget verification code is {code}.", code="012345")
                self.assertEqual(send_transactional_mail("Verify <request>", body, "test@example.com", verification_code="012345"), 1)
                message = mail.outbox[-1]
                self.assertEqual(message.body, body)
                self.assertEqual(message.to, ["test@example.com"])
                self.assertEqual(message.alternatives[0].mimetype, "text/html")
                html = message.alternatives[0].content
                self.assertIn("012345", html)
                self.assertIn(localize_ui("Your StudentBudget verification code:"), html)
                self.assertIn(localize_ui("It expires in 2 minutes. If you did not request this, ignore this email."), html)
                self.assertIn("Verify &lt;request&gt;", html)
                self.assertNotIn("Verify <request>", html)
