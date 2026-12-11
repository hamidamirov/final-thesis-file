from django.core.exceptions import ValidationError

from .ui_text import ui_lazy


class PasswordCompositionValidator:
    def validate(self, password, user=None):
        requirements = (
            (str.isupper, "Include at least one uppercase letter."),
            (str.islower, "Include at least one lowercase letter."),
            (str.isdecimal, "Include at least one digit."),
            (lambda character: not character.isalnum() and character.isprintable()
             and not character.isspace(), "Include at least one special character."),
        )
        errors = [
            ValidationError(ui_lazy(message), code="password_composition")
            for matches, message in requirements if not any(map(matches, password))
        ]
        if errors:
            raise ValidationError(errors)

    def get_help_text(self):
        return ui_lazy("Include uppercase and lowercase letters, a digit, and a special character.")


def localized_password_help():
    """Describe configured validators without changing password validation."""
    from django.contrib.auth import password_validation
    from django.utils.html import format_html, format_html_join
    from .ui_text import localize_ui

    messages = []
    for validator in password_validation.get_default_password_validators():
        if isinstance(validator, password_validation.UserAttributeSimilarityValidator):
            message = localize_ui("Your password must not be too similar to your other personal information.")
        elif isinstance(validator, password_validation.MinimumLengthValidator):
            message = localize_ui("Your password must contain at least {min_length} characters.", min_length=validator.min_length)
        elif isinstance(validator, password_validation.CommonPasswordValidator):
            message = localize_ui("Your password must not be a commonly used password.")
        elif isinstance(validator, password_validation.NumericPasswordValidator):
            message = localize_ui("Your password must not be entirely numeric.")
        else:
            message = validator.get_help_text()
        messages.append((message,))
    return format_html("<ul>{}</ul>", format_html_join("", "<li>{}</li>", messages))
