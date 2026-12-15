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
            "website",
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
        # The examples use the institution's own domain once one is given
        # (the page's script keeps them in step while typing).
        domain = self._domain_for_examples()
        self.fields["support_email"].widget.attrs["placeholder"] = f"agora-help@{domain}"
        self.fields["email_domain"].widget.attrs["placeholder"] = Institution.EXAMPLE_DOMAIN
        self.fields["policies_url"].widget.attrs["placeholder"] = f"https://{domain}/policies"
        self.fields["website"].widget.attrs["placeholder"] = f"https://www.{domain}"

    def _domain_for_examples(self):
        """The domain to show in example addresses: what was just submitted,
        else what is saved, else Institution.EXAMPLE_DOMAIN."""
        if self.is_bound:
            domain = self.data.get(self.add_prefix("email_domain"), "")
        else:
            domain = self.initial.get("email_domain") or self.instance.email_domain
        domain = (domain or "").strip().lstrip("@").lower()
        return domain if Institution.DOMAIN_PATTERN.match(domain) else Institution.EXAMPLE_DOMAIN

    def clean_email_domain(self):
        return self.cleaned_data["email_domain"].strip().lstrip("@").lower()
