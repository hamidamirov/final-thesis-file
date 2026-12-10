"""Local university catalogue; selecting an institution never grants student status."""
import json
from functools import lru_cache
from pathlib import Path

from django import forms
from apps.core.ui_text import ui_lazy

@lru_cache(maxsize=1)
def university_names():
    return tuple(json.loads((Path(__file__).parent / "data/universities.json").read_text(encoding="utf-8")))

ALIASES = {"vilnius tech": "Vilnius Gediminas Technical University", "vgtu": "Vilnius Gediminas Technical University"}

@lru_cache(maxsize=1)
def university_index():
    return {**{name.casefold(): name for name in university_names()}, **ALIASES}

class UniversitySelect(forms.Select):
    class Media:
        css = {"all": ("core/university_select.css",)}
        js = ("core/university_select.js",)

class UniversityField(forms.CharField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_length", 180)
        kwargs.setdefault("label", ui_lazy("University"))
        kwargs.setdefault("widget", UniversitySelect)
        super().__init__(*args, **kwargs)
        self.legacy_value = ""
        self.set_legacy_value("")

    def set_legacy_value(self, value):
        self.legacy_value = value or ""
        choices = [("", ui_lazy("Choose a university"))]
        if self.legacy_value and self.legacy_value not in university_names():
            choices.append((self.legacy_value, self.legacy_value))
        self.widget.choices = choices + [(name, name) for name in university_names()]
        self.widget.attrs.update({
            "data-university-select": "",
            "data-placeholder": ui_lazy("Search for your university"),
            "data-empty": ui_lazy("No universities found. Try another name."),
            "data-invalid": ui_lazy("Choose a university from the list."),
        })

    def clean(self, value):
        value = super().clean(value)
        if not value:
            return value
        canonical = university_index().get(value.casefold())
        if canonical:
            return canonical
        if self.legacy_value and value == self.legacy_value:
            return value
        raise forms.ValidationError(ui_lazy("Choose a university from the list."), code="invalid_university")
