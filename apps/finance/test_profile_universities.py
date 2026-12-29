from django.test import TestCase, SimpleTestCase
from django.contrib.auth import get_user_model
from django.core import mail
from django.urls import reverse
from django.utils.translation import override
from apps.core.ui_text import translate_ui
from .forms import StudentProfileForm, StudentVerificationForm
from .models import StudentProfile
from .universities import UniversityField, university_names

class UniversityCatalogueTests(SimpleTestCase):
    def test_world_catalogue_and_aliases(self):
        names = university_names()
        for name in ("Vilnius University", "University of Oxford", "Harvard University"):
            self.assertIn(name, names)
        self.assertGreater(len(names), 10000)
        self.assertEqual(UniversityField().clean("vilnius tech"), "Vilnius Gediminas Technical University")
        self.assertEqual(UniversityField().clean("VGTU"), "Vilnius Gediminas Technical University")

    def test_invalid_names_rejected_on_server(self):
        for name in ("123456", "Invented University 123", "<script>alert(1)</script>"):
            form = StudentProfileForm({"university": name})
            self.assertFalse(form.is_valid())
            self.assertIn("university", form.errors)
        self.assertTrue(StudentProfileForm({"university": ""}).is_valid())
        form = StudentVerificationForm({"university": "123", "university_email": "student@example.test"})
        self.assertFalse(form.is_valid())
        self.assertIn("university", form.errors)

    def test_legacy_value_preserved_but_not_available_to_other_users(self):
        profile = StudentProfile(university="My old institution 42")
        form = StudentProfileForm({"university": profile.university}, instance=profile)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["university"], profile.university)
        self.assertFalse(StudentProfileForm({"university": profile.university}).is_valid())
        self.assertTrue(StudentProfileForm({"university": "Vilnius University"}, instance=profile).is_valid())

    def test_localized_controls_and_validation_in_all_languages(self):
        for language in ("en", "az", "lt", "uk"):
            with self.subTest(language=language), override(language):
                field = UniversityField()
                for key in ("Choose a university", "Search for your university", "Choose a university from the list.", "No universities found. Try another name.", "Password requirements"):
                    text = translate_ui(key, language)
                    if language != "en":
                        self.assertNotEqual(text, key)
                self.assertEqual(str(field.widget.attrs["data-placeholder"]), translate_ui("Search for your university", language))

class ProfilePrivacyTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.root = users.create_superuser("root-profile", "admin@example.test", "Existing-password-42!")
        self.owner = users.create_user("profile-owner", "owner@example.test", "Existing-password-42!", first_name="Original", last_name="Person")
        self.profile = StudentProfile.objects.create(user=self.owner, university="Vilnius University")
        from apps.core.testing import force_verified_login
        force_verified_login(self.client, self.root)

    def test_superuser_personal_fields_and_profile_are_readonly(self):
        url = reverse("admin:auth_user_change", args=[self.owner.pk])
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        for field in ("username", "first_name", "last_name", "email", "last_login", "date_joined"):
            self.assertNotIn(field, page.context["adminform"].form.fields)
        self.assertNotContains(page, 'name="student_profile-0-university"')
        self.assertNotContains(page, self.owner.email)
        self.assertContains(page, "Reset password")
        response = self.client.post(url, {
            "username": "renamed", "first_name": "Changed", "last_name": "Changed", "email": "hijack@example.test",
            "is_active": "on", "student_profile-TOTAL_FORMS": "1", "student_profile-INITIAL_FORMS": "1",
            "student_profile-MIN_NUM_FORMS": "0", "student_profile-MAX_NUM_FORMS": "1",
            "student_profile-0-id": str(self.profile.pk), "student_profile-0-user": str(self.owner.pk),
            "student_profile-0-university": "Harvard University", "student_profile-0-account_type": "student",
        })
        self.assertEqual(response.status_code, 302)
        self.owner.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual((self.owner.username,self.owner.first_name,self.owner.last_name,self.owner.email), ("profile-owner","Original","Person","owner@example.test"))
        self.assertEqual(self.profile.university,"Vilnius University")
        self.assertEqual(self.profile.account_type,"other")

    def test_admin_password_reset_sends_link_without_setting_password(self):
        url = reverse("admin:auth_user_password_change", args=[self.owner.pk])
        with self.settings(SITE_PUBLIC_URL="https://budget.example.com"):
            response = self.client.get(url, secure=True)
        self.assertEqual(response.status_code, 302)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password("Existing-password-42!"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.owner.email])
        self.assertIn("/accounts/reset/", mail.outbox[0].body)

    def test_admin_account_type_and_permission_filters_are_separate(self):
        student = get_user_model().objects.create_user("verified-filter-student", "student@example.test")
        StudentProfile.objects.create(user=student, account_type=StudentProfile.AccountType.STUDENT)
        url = reverse("admin:auth_user_changelist")
        page = self.client.get(url)
        self.assertContains(page, "Admin")
        self.assertContains(page, "Staff status")
        self.assertContains(page, "Superuser status")
        admin_page = self.client.get(url, {"account_type": "admin"})
        self.assertEqual(list(admin_page.context["cl"].queryset.values_list("username", flat=True)), [self.root.username])
        student_page = self.client.get(url, {"account_type": "student"})
        self.assertEqual(list(student_page.context["cl"].queryset.values_list("username", flat=True)), [student.username])

    def test_owner_can_update_university_without_granting_student_access(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("dashboard"), {"form_type":"profile", "first_name":"Owner", "last_name":"Person", "email":self.owner.email, "university":"Vilnius Tech"})
        self.assertEqual(response.status_code,302)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.university,"Vilnius Gediminas Technical University")
        self.assertEqual(self.profile.account_type,"other")

    def test_profile_renders_both_themes_all_languages(self):
        self.client.force_login(self.owner)
        for language in ("en","az","lt","uk"):
            for theme in ("light","dark"):
                session=self.client.session;session["site_language"]=language;session["site_theme"]=theme;session.save()
                response=self.client.get(reverse("dashboard"))
                self.assertEqual(response.status_code,200)
                self.assertContains(response,"university_select.js")
                self.assertContains(response,'class="profile-secondary"')
