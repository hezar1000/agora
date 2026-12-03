"""A pending authenticator secret is shown to one browser session only.

The setup page displays the secret. Anyone signed in with the password alone
can open that page before the owner has enrolled. Every visitor used to be
shown the same pending secret, and confirming it kept that secret, so whoever
looked first held a copy of the owner's authenticator from then on.
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice


def code_for(device):
    totp = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift)
    totp.time = __import__("time").time()
    return format(totp.token(), "06d")


@override_settings(MFA_ENFORCED=True)
class PendingAuthenticatorTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("has-a-password", password="hunter2!x")
        self.url = reverse("account:mfa_setup")

    def session(self):
        client = Client()
        self.assertTrue(client.login(username="has-a-password", password="hunter2!x"))
        return client

    def pending(self):
        return TOTPDevice.objects.get(user=self.user, confirmed=False)

    def test_a_second_session_is_not_shown_the_first_ones_secret(self):
        first = self.session()
        first.get(self.url)
        seen_first = self.pending().key

        owner = self.session()
        owner.get(self.url)

        self.assertNotEqual(self.pending().key, seen_first)

    def test_the_owner_does_not_confirm_a_secret_someone_else_saw(self):
        intruder = self.session()
        intruder.get(self.url)
        copied = self.pending().key

        owner = self.session()
        owner.get(self.url)
        owner.post(self.url, {"token": code_for(self.pending())})

        confirmed = TOTPDevice.objects.get(user=self.user, confirmed=True)
        self.assertNotEqual(confirmed.key, copied)

    def test_the_earlier_session_cannot_confirm_what_it_was_shown(self):
        first = self.session()
        first.get(self.url)
        shown_first = self.pending()
        stale_code = code_for(shown_first)

        second = self.session()
        second.get(self.url)
        first.post(self.url, {"token": stale_code})

        self.assertFalse(
            TOTPDevice.objects.filter(user=self.user, confirmed=True).exists()
        )

    def test_reloading_the_page_keeps_the_secret(self):
        client = self.session()
        client.get(self.url)
        shown = self.pending().key

        client.get(self.url)
        client.post(self.url, {"token": "000000"})

        self.assertEqual(self.pending().key, shown)

    def test_a_secret_left_on_the_page_is_replaced_on_the_next_visit(self):
        client = self.session()
        client.get(self.url)
        shown = self.pending()
        TOTPDevice.objects.filter(pk=shown.pk).update(
            created_at=timezone.now() - timedelta(minutes=20)
        )

        client.get(self.url)

        self.assertNotEqual(self.pending().key, shown.key)

    def test_a_slow_scan_still_enrols(self):
        client = self.session()
        client.get(self.url)
        shown = self.pending()
        TOTPDevice.objects.filter(pk=shown.pk).update(
            created_at=timezone.now() - timedelta(minutes=20)
        )

        client.post(self.url, {"token": code_for(shown)})

        confirmed = TOTPDevice.objects.get(user=self.user, confirmed=True)
        self.assertEqual(confirmed.key, shown.key)
