from io import BytesIO
from tempfile import TemporaryDirectory

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import StudentProfile


@override_settings(DEBUG=False)
class ProfilePhotoTests(TestCase):
    def setUp(self):
        temporary_media = TemporaryDirectory()
        self.addCleanup(temporary_media.cleanup)
        media_settings = override_settings(MEDIA_ROOT=temporary_media.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)
        self.user = get_user_model().objects.create_user("photo-owner", email="photo-owner@example.test")
        self.profile = StudentProfile.objects.create(user=self.user)
        self.client.force_login(self.user)

    def upload(self, profile=None, color="blue"):
        buffer = BytesIO()
        Image.new("RGB", (12, 12), color).save(buffer, format="PNG")
        content = buffer.getvalue()
        profile = profile or self.profile
        profile.profile_picture.save("avatar.png", SimpleUploadedFile(
            "avatar.png", content, content_type="image/png",
        ))
        return content

    def read_image(self, response):
        self.assertEqual(response.status_code, 200)
        content = b"".join(response.streaming_content)
        response.close()
        return content

    def test_existing_picture_is_served_with_debug_disabled(self):
        content = self.upload()
        response = self.client.get(reverse("profile_picture"))
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("private", response["Cache-Control"])
        self.assertEqual(self.read_image(response), content)

    @override_settings(DEBUG=True)
    def test_picture_is_also_served_in_local_debug_mode(self):
        content = self.upload()
        self.assertEqual(self.read_image(self.client.get(reverse("profile_picture"))), content)

    def test_anonymous_requests_require_login(self):
        self.upload()
        self.client.logout()
        response = self.client.get(reverse("profile_picture"))
        self.assertRedirects(
            response, reverse("login") + "?next=" + reverse("profile_picture"),
            fetch_redirect_response=False,
        )

    def test_other_accounts_cannot_select_someone_elses_photo(self):
        owner_content = self.upload()
        root = get_user_model().objects.create_superuser(
            "photo-admin", "photo-admin@example.test", password=None,
        )
        root_profile = StudentProfile.objects.create(user=root)
        own_content = self.upload(root_profile, color="red")
        self.assertNotEqual(owner_content, own_content)
        self.client.force_login(root)
        response = self.client.get(reverse("profile_picture"), {"user_id": self.user.pk})
        self.assertEqual(self.read_image(response), own_content)

    def test_missing_profile_or_image_returns_404(self):
        self.assertEqual(self.client.get(reverse("profile_picture")).status_code, 404)
        self.profile.delete()
        self.assertEqual(self.client.get(reverse("profile_picture")).status_code, 404)

    def test_missing_stored_file_returns_404(self):
        self.profile.profile_picture = "profile_pictures/missing.png"
        self.profile.save(update_fields=["profile_picture"])
        self.assertEqual(self.client.get(reverse("profile_picture")).status_code, 404)

    def test_profile_upload_display_and_remove_work_in_all_languages(self):
        for language in ("en", "az", "lt", "uk"):
            with self.subTest(language=language):
                session = self.client.session
                session["site_language"] = language
                session.save()
                buffer = BytesIO()
                Image.new("RGB", (12, 12), "green").save(buffer, format="PNG")
                content = buffer.getvalue()
                response = self.client.post(reverse("dashboard"), {
                    "form_type": "profile", "first_name": "", "last_name": "",
                    "email": self.user.email, "university": "",
                    "profile_picture": SimpleUploadedFile("uploaded.png", content, content_type="image/png"),
                })
                self.assertEqual(response.status_code, 302)
                self.assertEqual(self.read_image(self.client.get(reverse("profile_picture"))), content)
                for theme in ("light", "dark"):
                    session = self.client.session
                    session["site_theme"] = theme
                    session.save()
                    page = self.client.get(reverse("dashboard"))
                    self.assertContains(page, 'src="' + reverse("profile_picture") + '"', count=2)
                response = self.client.post(reverse("dashboard"), {
                    "form_type": "profile", "first_name": "", "last_name": "",
                    "email": self.user.email, "university": "", "remove_profile_picture": "on",
                })
                self.assertEqual(response.status_code, 302)
                self.assertEqual(self.client.get(reverse("profile_picture")).status_code, 404)
