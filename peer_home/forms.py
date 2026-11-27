import pytz
from django import forms
from django.forms import ModelForm

from .models import Institution


class ModelFormControl(ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields:
            self.fields[field].widget.attrs.update({"class": "form-control"})


class InstitutionForm(ModelForm):
    default_timezone = forms.ChoiceField(
        label=Institution._meta.get_field("default_timezone").verbose_name.capitalize(),
        help_text=Institution._meta.get_field("default_timezone").help_text,
        choices=[(tz, tz) for tz in pytz.common_timezones],
    )

    class Meta:
        model = Institution
        fields = [
            "name",
            "support_email",
            "email_domain",
            "brand_colour",
            "policies_name",
            "policies_url",
            "default_timezone",
        ]
        widgets = {
            "brand_colour": forms.TextInput(attrs={"type": "color"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name == "brand_colour":
                field.widget.attrs["class"] = "form-control form-control-color"
            elif name == "default_timezone":
                field.widget.attrs["class"] = "form-select"
            else:
                field.widget.attrs["class"] = "form-control"
        self.fields["name"].widget.attrs["placeholder"] = "Example University"
        self.fields["support_email"].widget.attrs["placeholder"] = "agora-help@example.edu"
        self.fields["email_domain"].widget.attrs["placeholder"] = "example.edu"
        self.fields["policies_url"].widget.attrs["placeholder"] = "https://example.edu/policies"

    def clean_email_domain(self):
        return self.cleaned_data["email_domain"].strip().lstrip("@").lower()
