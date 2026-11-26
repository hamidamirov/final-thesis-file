from django.contrib.auth.views import PasswordResetView

from .auth_forms import PublicPasswordResetForm


class EnvironmentPasswordResetView(PasswordResetView):
    form_class = PublicPasswordResetForm

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "request": self.request}
