"""Coverage and rendering checks for application-owned translations."""
import ast
import re
from pathlib import Path
from string import Formatter
from django.conf import settings
from django.template.loader import render_to_string
from django.test import SimpleTestCase, RequestFactory
from django.utils.translation import override
from .context_processors import site_preferences
from .ui_text import TRANSLATIONS, EXTRA_TRANSLATIONS, ADDITIONAL_UI_TEXT, translate_ui
from .reviewed_ui_text import REVIEWED_UI_TEXT

class TranslationReviewTests(SimpleTestCase):
    def test_application_labels_have_all_translations(self):
        keys = set()
        for path in (settings.BASE_DIR / "templates").rglob("*.html"):
            keys.update(match[1] for match in re.findall(r"\{%\s*tr\s+([\"'])(.*?)\1", path.read_text(encoding="utf-8")))
        for path in (settings.BASE_DIR / "apps").rglob("*.py"):
            if "migrations" in path.parts or path.name.startswith("test") or path.name.endswith("ui_text.py"):
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    name = getattr(node.func, "id", getattr(node.func, "attr", ""))
                    if name in ("ui_lazy", "localize_ui", "translate_ui"):
                        keys.add(node.args[0].value)
        for language in ("lt", "az", "uk"):
            for key in keys:
                if language == "az" and key == "Status":
                    continue  # Established Azerbaijani term with the same spelling.
                with self.subTest(language=language, key=key):
                    self.assertNotEqual(translate_ui(key, language), key)

    def test_placeholders_are_preserved_across_catalogues(self):
        keys = set(ADDITIONAL_UI_TEXT)
        for catalogue in (*TRANSLATIONS.values(), *EXTRA_TRANSLATIONS.values(), *REVIEWED_UI_TEXT.values()):
            keys.update(catalogue)
        fields = lambda value: {name for _, name, _, _ in Formatter().parse(value) if name is not None}
        for language in ("en", "lt", "az", "uk"):
            for key in keys:
                with self.subTest(language=language, key=key):
                    translated = translate_ui(key, language)
                    self.assertEqual(fields(key), fields(translated))
                    values = {name: "CHECK" for name in fields(key)}
                    self.assertEqual(translate_ui(key, language, **values), translated.format(**values))

    def test_ua_label_keeps_uk_language_code_all_themes(self):
        for language in ("en", "lt", "az", "uk"):
            for theme in ("light", "dark"):
                request = RequestFactory().get("/")
                request.session = {"site_language": language, "site_theme": theme}
                context = {**site_preferences(request), "request": request, "csrf_token": "render-only"}
                with override(language):
                    for template, extra in (("includes/navbar_preferences.html", {}), ("includes/preferences.html", {"header_mode": True})):
                        html = render_to_string(template, {**context, **extra})
                        self.assertRegex(html, r">\s*UA\s*<")
                        self.assertNotRegex(html, r">\s*UK\s*<")
                        self.assertIn('value="uk"', html)
                        self.assertNotIn('value="ua"', html)
                        if language == "uk" and template == "includes/navbar_preferences.html":
                            self.assertRegex(html, r'<option value="uk"\s+selected\s*>UA</option>')

    def test_admin_navigation_accessibility_labels_are_localized(self):
        for language in ("en", "lt", "az", "uk"):
            with override(language):
                html = render_to_string("admin/nav_sidebar.html", {"site_language": language, "available_apps": []})
                self.assertIn(translate_ui("Toggle navigation", language), html)
                self.assertIn(translate_ui("Filter navigation items", language), html)
                self.assertIn(translate_ui("You don’t have permission to view or edit anything.", language), html)

    def test_password_help_matches_configured_validators_in_all_languages(self):
        from django.contrib.auth import password_validation
        from django.test import override_settings
        from .password_validation import localized_password_help
        for language in ("en", "lt", "az", "uk"):
            with override(language):
                html = str(localized_password_help())
                self.assertEqual(html.count("<li>"), len(password_validation.get_default_password_validators()))
                self.assertIn(translate_ui("Your password must not be entirely numeric.", language), html)
                self.assertIn(translate_ui("Your password must contain at least {min_length} characters.", language, min_length=8), html)
                with override_settings(AUTH_PASSWORD_VALIDATORS=[{"NAME":"django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS":{"min_length":12}}]):
                    self.assertIn(translate_ui("Your password must contain at least {min_length} characters.", language, min_length=12), str(localized_password_help()))
