import os
import runpy
from pathlib import Path
from unittest.mock import patch
from django.conf import settings
from django.test import Client, SimpleTestCase, TestCase, override_settings


class DeploymentSettingsTests(SimpleTestCase):
    def test_render_postgres_url_host_tls_and_static_backend(self):
        with patch.dict(os.environ, {
            "DATABASE_URL": "postgresql://test:test@db.example.test:5432/testdb",
            "DJANGO_DEBUG": "False", "DJANGO_ALLOWED_HOSTS": "localhost",
            "RENDER_EXTERNAL_HOSTNAME": "example.onrender.com", "TRUST_PROXY_HTTPS": "True",
        }):
            config = runpy.run_path(str(settings.BASE_DIR / "config/settings.py"))
        self.assertEqual(config["DATABASES"]["default"]["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(config["DATABASES"]["default"]["NAME"], "testdb")
        self.assertEqual(config["DATABASES"]["default"]["OPTIONS"]["sslmode"], "require")
        self.assertIn("example.onrender.com", config["ALLOWED_HOSTS"])
        self.assertEqual(config["SECURE_PROXY_SSL_HEADER"], ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertTrue(config["SESSION_COOKIE_SECURE"])
        self.assertTrue(config["CSRF_COOKIE_SECURE"])
        self.assertEqual(config["STORAGES"]["staticfiles"]["BACKEND"], "whitenoise.storage.CompressedManifestStaticFilesStorage")

    def test_no_database_url_preserves_local_mysql(self):
        with patch.dict(os.environ, {"DATABASE_URL": "", "DJANGO_DEBUG": "True", "DB_NAME": "local_test_only", "RENDER_EXTERNAL_HOSTNAME": ""}):
            config = runpy.run_path(str(settings.BASE_DIR / "config/settings.py"))
        self.assertEqual(config["DATABASES"]["default"]["ENGINE"], "django.db.backends.mysql")
        self.assertEqual(config["DATABASES"]["default"]["NAME"], "local_test_only")
        self.assertEqual(config["DATABASES"]["default"]["OPTIONS"]["charset"], "utf8mb4")

    def test_startup_checks_schema_without_automatically_mutating_it(self):
        script = (settings.BASE_DIR / "start.sh").read_text(encoding="utf-8")
        self.assertIn("python manage.py migrate --check", script)
        self.assertNotIn("migrate --noinput", script)
        self.assertIn("python -m gunicorn config.wsgi:application", script)
        self.assertNotIn("manage.py migrate", (settings.BASE_DIR / "build.sh").read_text(encoding="utf-8"))


@override_settings(SECURE_SSL_REDIRECT=False)
class PreferencesDeploymentTests(TestCase):
    def test_language_and_theme_post_are_persisted_and_policy_pages_exist(self):
        for language in ("en", "az", "lt", "uk"):
            for theme in ("light", "dark"):
                response = self.client.post("/preferences/", {"language": language, "theme": theme, "next": "/privacy/"})
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response["Location"], "/privacy/")
                self.assertEqual(self.client.session["site_language"], language)
                self.assertEqual(self.client.session["site_theme"], theme)
                self.assertEqual(self.client.get("/privacy/").status_code, 200)
                self.assertEqual(self.client.get("/terms/").status_code, 200)

    def test_preferences_do_not_allow_external_redirect_and_require_csrf(self):
        response = self.client.post("/preferences/", {"language": "az", "next": "https://external.example/"})
        self.assertEqual(response["Location"], "/")
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post("/preferences/", {"language": "az"}).status_code, 403)
