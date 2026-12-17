"""Guards for upgrading UBC's server from main to the ubc-login branch.

Each of these keeps something main's deployment relied on working: its
institution's values, its old module names, and a way back to main's release
if a deploy has to be undone.
"""

import importlib
import os
import subprocess
import sys
import unittest

from django.apps import apps
from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.test import SimpleTestCase, TestCase

from peer_home.models import Institution

ubc_defaults = importlib.import_module("peer_home.migrations.0003_ubc_institution_defaults")


class UbcInstitutionDefaultsTests(TestCase):
    def setUp(self):
        Institution.objects.filter(pk=1).delete()

    def test_an_unset_institution_gets_ubcs_values(self):
        ubc_defaults.fill_in_ubc(apps, None)
        institution = Institution.current()
        self.assertEqual(institution.name, "University of British Columbia")
        self.assertEqual(institution.email_domain, "ubc.ca")
        self.assertEqual(institution.support_email, "agora.help@ubc.ca")
        self.assertEqual(institution.brand_colour, "#002145")
        # main started every course in Vancouver; UTC would open lectures at
        # the wrong hour.
        self.assertEqual(institution.default_timezone, "America/Vancouver")

    def test_values_somebody_chose_are_kept(self):
        institution = Institution.current()
        institution.name = "UBC Okanagan"
        institution.default_timezone = "America/Edmonton"
        institution.brand_colour = "#123456"
        institution.save()
        ubc_defaults.fill_in_ubc(apps, None)
        institution = Institution.current()
        self.assertEqual(institution.name, "UBC Okanagan")
        self.assertEqual(institution.default_timezone, "America/Edmonton")
        self.assertEqual(institution.brand_colour, "#123456")
        self.assertEqual(institution.email_domain, "ubc.ca")


class UbcSettingsDefaultsTests(SimpleTestCase):
    def _setting(self, name, **env):
        environment = {
            k: v for k, v in os.environ.items()
            if k not in ("DJANGO_TIME_ZONE", "SIGNUP_ENABLED")
        }
        environment.update(DJANGO_ALLOW_INSECURE_LOCAL_DEFAULTS="1",
                           DJANGO_SETTINGS_MODULE="agora.settings", **env)
        result = subprocess.run(
            [sys.executable, "-c",
             f"import django; django.setup(); from django.conf import settings; print(settings.{name})"],
            capture_output=True, text=True, env=environment, cwd=str(settings.BASE_DIR),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_a_settings_file_from_main_keeps_vancouver_time(self):
        self.assertEqual(self._setting("TIME_ZONE"), "America/Vancouver")

    def test_a_settings_file_from_main_keeps_sign_up_off(self):
        self.assertEqual(self._setting("SIGNUP_ENABLED"), "False")


class OldModuleNamesTests(SimpleTestCase):
    """UBC's systemd units name mta2.settings and mta2.asgi:application."""

    def test_the_old_settings_name_gives_the_same_settings(self):
        old = importlib.import_module("mta2.settings")
        new = importlib.import_module("agora.settings")
        names = [n for n in dir(new) if n.isupper() and not n.startswith("_")]
        self.assertTrue(names)
        for name in names:
            with self.subTest(setting=name):
                self.assertEqual(getattr(old, name), getattr(new, name))

    def test_the_old_asgi_name_starts(self):
        environment = dict(os.environ, DJANGO_ALLOW_INSECURE_LOCAL_DEFAULTS="1",
                           DJANGO_SETTINGS_MODULE="mta2.settings")
        result = subprocess.run(
            [sys.executable, "-c", "import mta2.asgi; print(type(mta2.asgi.application).__name__)"],
            capture_output=True, text=True, env=environment, cwd=str(settings.BASE_DIR),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ProtocolTypeRouter")


@unittest.skipUnless(connection.vendor == "postgresql", "column defaults are set on PostgreSQL only")
class RollbackToMainTests(TestCase):
    """main's code does not know the columns added since; it must still be
    able to insert rows if a deploy is switched back to main's release."""

    def test_a_profile_can_be_inserted_without_a_student_number(self):
        user = User.objects.create_user("rollback-user")
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM peer_account_profile WHERE user_id = %s", [user.pk])
            cursor.execute(
                "INSERT INTO peer_account_profile (user_id, preferred_first_name, preferred_last_name) "
                "VALUES (%s, '', '')",
                [user.pk],
            )
            cursor.execute("SELECT student_number FROM peer_account_profile WHERE user_id = %s", [user.pk])
            self.assertEqual(cursor.fetchone()[0], "")

    def test_the_new_course_column_has_a_database_default(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT column_default FROM information_schema.columns "
                "WHERE table_name = 'course' AND column_name = 'enrolment_open'"
            )
            self.assertEqual(cursor.fetchone()[0], "true")
