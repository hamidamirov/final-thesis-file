from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase

from .models import Budget, Transaction


class AdminPermissionChoicesTests(TestCase):
    def setUp(self):
        self.root = get_user_model().objects.create_superuser(
            "permission-reviewer", "reviewer@example.test", password=None,
        )
        self.request = RequestFactory().get("/admin/")
        self.request.user = self.root

    def permission_field(self, model, name, obj=None):
        form_class = admin.site._registry[model].get_form(self.request, obj)
        return form_class.base_fields[name]

    def assert_registered_permissions_only(self, field):
        expected = {
            (model._meta.app_label, model._meta.model_name)
            for model in admin.site._registry
        }
        actual = set(field.queryset.values_list(
            "content_type__app_label", "content_type__model",
        ))
        self.assertSetEqual(actual, expected)
        self.assertNotIn(("finance", "budget"), actual)
        self.assertNotIn(("finance", "transaction"), actual)
        self.assertNotIn(("sessions", "session"), actual)

    def test_group_choices_match_registered_admin_models(self):
        self.assert_registered_permissions_only(self.permission_field(Group, "permissions"))

    def test_user_choices_match_registered_admin_models(self):
        self.assert_registered_permissions_only(self.permission_field(
            get_user_model(), "user_permissions", self.root,
        ))

    def test_excluded_permissions_are_rejected_by_both_selectors(self):
        for model in (Budget, Transaction):
            permission = Permission.objects.get(
                content_type__app_label=model._meta.app_label,
                content_type__model=model._meta.model_name,
                codename="view_" + model._meta.model_name,
            )
            for owner, name, obj in (
                (Group, "permissions", None),
                (get_user_model(), "user_permissions", self.root),
            ):
                with self.subTest(model=model._meta.label, selector=name):
                    with self.assertRaises(ValidationError):
                        self.permission_field(owner, name, obj).clean([permission.pk])

    def test_group_can_save_permissions_for_registered_models(self):
        permission = Permission.objects.get(
            content_type__app_label="finance",
            codename="view_studentoffer",
        )
        form_class = admin.site._registry[Group].get_form(self.request)
        form = form_class(data={"name": "Offer reviewers", "permissions": [permission.pk]})
        self.assertTrue(form.is_valid(), form.errors)
        group = form.save()
        self.assertEqual(list(group.permissions.values_list("pk", flat=True)), [permission.pk])
