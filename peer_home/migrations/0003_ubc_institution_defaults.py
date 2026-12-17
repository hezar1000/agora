from django.db import migrations

# What main showed hard-coded, and the UBC preset in institution_presets.py.
UBC = {
    "name": "University of British Columbia",
    "website": "https://www.ubc.ca",
    "email_domain": "ubc.ca",
    "support_email": "agora.help@ubc.ca",
    "policies_name": "the Academic Integrity Policy and Student Code of Conduct",
}
# The model's own defaults, which count as "not set yet".
NEUTRAL_COLOUR = "#1f3a5f"
NEUTRAL_TIMEZONE = "UTC"


def fill_in_ubc(apps, schema_editor):
    """Give the Institution settings UBC's values, only where they are unset.

    On the ubc-login branch only. main had these values in its templates and
    started every course in America/Vancouver; without this, the upgrade
    would quietly start new courses in UTC, so their lectures would open at
    the wrong hour, until a superuser filled in the settings page. A value
    somebody already chose is left alone.

    A later peer_home migration from agora-2.0 or sfu-login will also be
    numbered 0003; merging it in needs `manage.py makemigrations --merge`.
    """
    Institution = apps.get_model("peer_home", "Institution")
    institution, _ = Institution.objects.get_or_create(pk=1)
    changed = []
    for field, value in UBC.items():
        if not getattr(institution, field):
            setattr(institution, field, value)
            changed.append(field)
    if institution.brand_colour.lower() == NEUTRAL_COLOUR:
        institution.brand_colour = "#002145"
        changed.append("brand_colour")
    if institution.default_timezone == NEUTRAL_TIMEZONE:
        institution.default_timezone = "America/Vancouver"
        changed.append("default_timezone")
    if changed:
        institution.save(update_fields=changed + ["updated_at"])


class Migration(migrations.Migration):

    dependencies = [
        ("peer_home", "0002_institution_website"),
    ]

    operations = [
        migrations.RunPython(fill_in_ubc, migrations.RunPython.noop),
    ]
