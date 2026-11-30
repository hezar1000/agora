"""Guards for failures found while cutting over a deployment.

Each of these was a real defect in a sister deployment. Agora carried the same
code, would have failed the same way, and none of it is reachable by an ordinary test of the
application: they live in the browser, the logging setup, or systemd.
"""

import os
import subprocess
import sys
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings


class LoggingReachesSomewhereTests(SimpleTestCase):
    """A logger with no handler discards its records silently."""

    def test_a_root_handler_catches_unnamed_loggers(self):
        self.assertIn("root", settings.LOGGING)
        self.assertTrue(settings.LOGGING["root"]["handlers"])

    def test_an_application_logger_resolves_to_a_handler(self):
        import logging

        for name in ("peer_account.views", "peer_home.views", "peer_course.views"):
            with self.subTest(logger=name):
                logger = logging.getLogger(name)
                handlers, current = [], logger
                while current:
                    handlers.extend(current.handlers)
                    current = current.parent if current.propagate else None
                self.assertTrue(handlers, "%s would discard its records" % name)


class DeploymentPathConsistencyTests(SimpleTestCase):
    """The media root and the unit that grants write access must agree.

    ProtectSystem=strict makes ReadWritePaths load-bearing. If the configured
    media root sits outside it, the service starts and then fails every
    upload, which reads as data loss rather than a permissions problem.
    """

    def _unit(self, name):
        return (
            Path(settings.BASE_DIR) / "deploy" / "systemd" / name
        ).read_text(encoding="utf-8")

    def _example_value(self, key):
        source = (
            Path(settings.BASE_DIR) / ".env.example"
        ).read_text(encoding="utf-8")
        for line in source.splitlines():
            if line.startswith("%s=" % key):
                return line.split("=", 1)[1].strip().strip("'\"")
        self.fail("%s missing from .env.example" % key)

    def test_every_unit_grants_write_to_the_configured_media_root(self):
        media_root = self._example_value("DJANGO_MEDIA_ROOT")
        for name in ("agora-web@.service", "agora-live-sessions.service"):
            with self.subTest(unit=name):
                self.assertIn(media_root, self._unit(name))

    def test_units_run_the_release_rather_than_the_old_checkout(self):
        """Every path, not just ExecStart.

        ExecStartPre was missed once and pointed at the old checkout, so the
        worker pool refused to start with "No such file or directory" on a
        preflight script that lives in the release.
        """
        for name in (
            "agora-web@.service",
            "agora-live-sessions.service",
            "agora-live-sessions.timer",
        ):
            with self.subTest(unit=name):
                unit = self._unit(name)
                self.assertNotIn("/home/agora/agora/", unit)

    def test_the_web_unit_runs_preflight_from_the_release(self):
        unit = self._unit("agora-web@.service")
        self.assertIn("/srv/agora/current/deploy/preflight.sh", unit)
        self.assertIn("/srv/agora/current/.venv/bin/", unit)

    def test_nginx_serves_the_configured_static_root(self):
        nginx = (Path(settings.BASE_DIR) / "deploy" / "nginx.conf").read_text(
            encoding="utf-8"
        )
        static_root = self._example_value("DJANGO_STATIC_ROOT").rstrip("/")
        self.assertIn("alias %s/;" % static_root, nginx)

    def test_nginx_the_worker_pool_and_activation_agree_on_ports(self):
        root = Path(settings.BASE_DIR)
        nginx = (root / "deploy" / "nginx.conf").read_text(encoding="utf-8")
        target = self._unit("agora-web.target")
        activate = (root / "deploy" / "activate-release.sh").read_text(
            encoding="utf-8"
        )
        upstream = set(re.findall(r"server 127\.0\.0\.1:(\d+)", nginx))
        required = set(re.findall(r"agora-web@(\d+)\.service", target))
        activated = set(
            re.search(r'AGORA_PORTS:-([0-9 ]+)', activate).group(1).split()
        )
        self.assertEqual(upstream, required)
        self.assertEqual(upstream, activated)

    def test_uploads_do_not_live_under_the_static_root(self):
        static_root = self._example_value("DJANGO_STATIC_ROOT")
        media_root = self._example_value("DJANGO_MEDIA_ROOT")
        self.assertFalse(media_root.startswith(static_root.rstrip("/") + "/"))
        self.assertNotEqual(media_root, static_root)


class UnitGroupTests(SimpleTestCase):
    """systemd does not add supplementary groups once Group= is set.

    The secrets under /etc/agora are root:agora 0640, so any other primary
    group loses access to them and the service fails to start. This was a live
    failure in a production deployment.
    """

    def test_units_run_with_the_group_that_owns_the_secrets(self):
        for name in ("agora-web@.service", "agora-live-sessions.service"):
            unit = (
                Path(settings.BASE_DIR) / "deploy" / "systemd" / name
            ).read_text(encoding="utf-8")
            with self.subTest(unit=name):
                self.assertIn("\nGroup=agora", unit)
                self.assertNotIn("\nGroup=www-data", unit)


class PreflightUsesTheReleaseTests(SimpleTestCase):
    """preflight runs from the release, so it must use the release's venv.

    It hardcoded ./agora_env/bin/python, the old checkout's virtualenv name.
    Running from /srv/agora/current that path does not exist, and the failure
    surfaced as "Python 3.11 or newer is required" rather than as a missing
    interpreter.
    """

    def _source(self):
        return (
            Path(settings.BASE_DIR) / "deploy" / "preflight.sh"
        ).read_text(encoding="utf-8")

    def test_it_uses_the_release_virtualenv(self):
        source = self._source()
        self.assertIn("./.venv/bin/python", source)
        self.assertNotIn("agora_env", source)

    def test_a_missing_interpreter_says_so(self):
        self.assertIn("No interpreter at ./.venv/bin/python", self._source())


class PreflightLocatesItsOwnReleaseTests(SimpleTestCase):
    """A hardcoded cd silently overrides the unit's WorkingDirectory.

    preflight ran `cd /home/agora/agora`, so it checked the old checkout while
    the unit correctly pointed at the release, and reported a missing
    interpreter for a release whose virtualenv was present all along.
    """

    def _source(self):
        return (
            Path(settings.BASE_DIR) / "deploy" / "preflight.sh"
        ).read_text(encoding="utf-8")

    def test_it_resolves_its_own_directory(self):
        self.assertIn('cd "$(dirname "$(readlink -f "$0")")/.."', self._source())

    def test_it_does_not_hardcode_a_checkout(self):
        source = self._source()
        self.assertNotIn("cd /home/agora/agora", source)
        self.assertNotIn("cd /srv/agora", source)

    def test_it_actually_lands_on_the_release_root(self):
        """Run the script's own expression, with $0 as the script path."""
        import subprocess

        release_root = Path(settings.BASE_DIR)
        script = release_root / "deploy" / "preflight.sh"
        result = subprocess.run(
            [
                "bash",
                "-c",
                'cd "$(dirname "$(readlink -f "$0")")/.." && pwd -P',
                str(script),
            ],
            capture_output=True,
            text=True,
            cwd="/",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            Path(result.stdout.strip()).resolve(), release_root.resolve()
        )


class WorkerPoolPortTests(SimpleTestCase):
    """The new pool must not contend with the deployed one.

    The deployed stack serves 8080-8083 under Supervisor. Binding those either
    fails or leaves the readiness probe interrogating the old application,
    which answers 404 for a health route it does not have.
    """

    def _target(self):
        return (
            Path(settings.BASE_DIR) / "deploy" / "systemd" / "agora-web.target"
        ).read_text(encoding="utf-8")

    def test_the_pool_avoids_the_deployed_ports(self):
        target = self._target()
        for port in ("8080", "8081", "8082", "8083"):
            with self.subTest(port=port):
                self.assertNotIn("agora-web@%s.service" % port, target)

    def test_the_pool_is_four_workers(self):
        target = self._target()
        for port in ("8090", "8091", "8092", "8093"):
            with self.subTest(port=port):
                self.assertIn("agora-web@%s.service" % port, target)


class ProfileSignalRespectsRawSavesTests(TestCase):
    """Fixture loading replays serialised rows and supplies its own Profiles.

    A post_save receiver that creates one anyway collides on the one-to-one
    constraint and aborts the entire load, which is how the first attempt at
    migrating Agora's records failed.
    """

    def test_a_raw_save_does_not_create_a_second_profile(self):
        from django.contrib.auth.models import User
        from django.db.models.signals import post_save

        from peer_account.models import Profile

        user = User(username="raw-load", pk=9001)
        # What loaddata does: save the row as-is, then load its Profile.
        post_save.send(
            sender=User, instance=user, created=True, raw=True, using="default"
        )
        self.assertEqual(Profile.objects.filter(user_id=9001).count(), 0)

    def test_an_ordinary_save_still_creates_one(self):
        from django.contrib.auth.models import User

        from peer_account.models import Profile

        user = User.objects.create_user(username="ordinary")
        self.assertEqual(Profile.objects.filter(user=user).count(), 1)
