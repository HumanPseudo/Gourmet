"""What a restaurant admin may edit about their own restaurant.

Fiscal data (business name, NIT, tax regime), slug, domain, modules and
activation stay with the platform superadmin.
"""

from __future__ import annotations

from typing import Any

from django import forms

from gourmet.apps.menu.models import Category, CategoryAvailabilityRule

from .models import Tenant

DEFAULT_ACCENT = "#8a6a43"


def _style(form: forms.BaseForm) -> None:
    for field in form.fields.values():
        widget = field.widget
        if not isinstance(widget, forms.CheckboxInput | forms.FileInput):
            widget.attrs.setdefault("class", "g-input")


class BrandForm(forms.ModelForm):
    class Meta:
        model = Tenant
        fields = [
            "logo",
            "accent_color",
            "font_pair",
            "transfer_qr",
            "transfer_info",
            "whatsapp_phone",
        ]
        widgets = {
            "accent_color": forms.TextInput(
                attrs={"type": "color", "style": "height:42px;padding:4px;"}
            )
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _style(self)
        if not self.instance.accent_color:
            # An empty colour input shows (and submits) black: start from the
            # default, which clean_accent_color maps back to "no colour".
            self.initial["accent_color"] = DEFAULT_ACCENT

    def clean_accent_color(self) -> str:
        accent = (self.cleaned_data.get("accent_color") or "").lower()
        # The colour picker always submits a value; the default means "none".
        return "" if accent == DEFAULT_ACCENT else accent

    def clean_whatsapp_phone(self) -> str:
        digits = "".join(
            ch for ch in self.cleaned_data.get("whatsapp_phone") or "" if ch.isdigit()
        )
        if len(digits) == 10:
            digits = f"57{digits}"  # Colombian mobile without country code
        if digits and not 11 <= len(digits) <= 15:
            raise forms.ValidationError("Escribe el WhatsApp con indicativo.")
        return digits


class OperationForm(forms.ModelForm):
    class Meta:
        model = Tenant
        fields = [
            "auto_close_minutes",
            "loyalty_points_per_1000",
            "loyalty_point_value",
        ]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _style(self)

    def clean_auto_close_minutes(self) -> int:
        minutes = self.cleaned_data["auto_close_minutes"]
        if minutes > 24 * 60:
            raise forms.ValidationError("Máximo 1.440 minutos (un día).")
        return minutes


DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class MenuRuleForm(forms.ModelForm):
    class Meta:
        model = CategoryAvailabilityRule
        fields = ["category", "name", "start_time", "end_time", *DAYS, "badge_text"]
        widgets = {
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "end_time": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args: Any, tenant: Tenant, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _style(self)
        field = self.fields["category"]
        assert isinstance(field, forms.ModelChoiceField)
        field.queryset = Category.objects.filter(tenant=tenant).order_by("name")

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if not any(data.get(day) for day in DAYS):
            raise forms.ValidationError("Elige al menos un día.")
        return data
