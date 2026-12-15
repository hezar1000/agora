"""What a deployment says about the institution running it.

A superuser fills this in once, on the Institution settings page, and the
sign-in pages, contact links, export dialog and course defaults read it from
here. The page can fill it in from a preset (institution_presets.py), but only
the saved row is ever read; no page looks at a preset.
"""

import re

from django.core.validators import RegexValidator
from django.db import models

# A bare domain such as example.edu, without the @.
EMAIL_DOMAIN_REGEX = r"^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"

hex_colour = RegexValidator(
    r"^#[0-9a-fA-F]{6}$", "Use a six-digit hex colour such as #1f3a5f."
)


class Institution(models.Model):
    """The one row of institution-wide settings (primary key 1)."""

    DOMAIN_PATTERN = re.compile(EMAIL_DOMAIN_REGEX)
    # Stands in for the institution's domain in examples until one is set.
    EXAMPLE_DOMAIN = "example.edu"

    name = models.CharField(
        "Institution name",
        max_length=120,
        blank=True,
        help_text="Shown on the sign-in and about pages, e.g. \"Example University\".",
    )
    website = models.URLField(
        "Institution website",
        blank=True,
        help_text="The institution's name links here at the foot of the sign-in pages.",
    )
    support_email = models.EmailField(
        "Support email",
        blank=True,
        help_text="Where people are told to write when something goes wrong.",
    )
    email_domain = models.CharField(
        "Institution email domain",
        max_length=120,
        blank=True,
        validators=[
            RegexValidator(
                EMAIL_DOMAIN_REGEX,
                "Enter a domain such as example.edu, without the @.",
            )
        ],
        help_text="Used in example addresses, e.g. example.edu for you@example.edu.",
    )
    brand_colour = models.CharField(
        "Brand colour",
        max_length=7,
        default="#1f3a5f",
        validators=[hex_colour],
        help_text="Background of the sign-in and about pages.",
    )
    policies_name = models.CharField(
        "Policies to follow",
        max_length=200,
        blank=True,
        help_text=(
            "Named in the terms students accept, e.g. \"the Academic "
            "Integrity Policy and Student Code of Conduct\"."
        ),
    )
    policies_url = models.URLField(
        "Link to those policies",
        blank=True,
    )
    default_timezone = models.CharField(
        "Default course time zone",
        max_length=32,
        default="UTC",
        help_text=(
            "New courses start in this zone; each course can change its own. "
            "Pick the city's zone (America/Chicago), not a fixed offset, so "
            "daylight-saving changes are followed."
        ),
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "institution settings"
        verbose_name_plural = "institution settings"

    def __str__(self):
        return self.name or "Institution settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        # There is always exactly one; deleting it would only bring back the
        # defaults on the next request.
        raise TypeError("Institution settings cannot be deleted.")

    @classmethod
    def current(cls):
        """The settings row, created with the defaults on first use.

        One primary-key lookup, made only by the pages that name the
        institution (templates read it lazily). Not cached across requests:
        a cached copy outlives edits made anywhere but the settings page.
        """
        settings, _ = cls.objects.get_or_create(pk=1)
        return settings

    @property
    def display_name(self):
        """The institution's name, or a neutral phrase when none is set."""
        return self.name or "your institution"

    @property
    def example_email(self):
        return f"you@{self.email_domain or self.EXAMPLE_DOMAIN}"
