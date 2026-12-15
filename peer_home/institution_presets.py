"""Institutions the settings page can fill in with one click.

A preset only fills in the form; nothing is saved until the superuser saves
it, and every value can still be changed. Only facts that were checked are
here. Support addresses and policy links are left out rather than guessed.

Websites: each institution's own home page.

Brand colours:
- SFU red, #A6192E: the red block of SFU's own logo (sfu-logo-only@2x.png on
  www.sfu.ca), sampled pixel by pixel.
- UBC Blue, #002145 (PMS 282): UBC's colour guide,
  https://brand.ubc.ca/guidelines/downloads/ubc-colour-and-fonts/.
"""

INSTITUTION_PRESETS = {
    "sfu": {
        "name": "Simon Fraser University",
        "website": "https://www.sfu.ca",
        "email_domain": "sfu.ca",
        "brand_colour": "#a6192e",
        "default_timezone": "America/Vancouver",
    },
    "ubc": {
        "name": "University of British Columbia",
        "website": "https://www.ubc.ca",
        "email_domain": "ubc.ca",
        "brand_colour": "#002145",
        "default_timezone": "America/Vancouver",
    },
}
