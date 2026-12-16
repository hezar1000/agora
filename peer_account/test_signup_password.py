"""Sign-up never stores the typed password, and compares it with the account."""

from django.contrib.auth.models import User
from django.db.models.signals import pre_save
from django.test import TestCase, override_settings
from django.urls import reverse


def details(**changes):
    data = {
        "username": "newcomer",
        "password": "correct horse battery",
        "email": "newcomer@example.invalid",
        "first_name": "New",
        "last_name": "Comer",
    }
    data.update(changes)
    return data


@override_settings(MFA_ENFORCED=True, SIGNUP_ENABLED=True)
class SignupPasswordTests(TestCase):
    def test_the_typed_password_is_never_written_to_the_account_row(self):
        written = []

        def record(sender, instance, **kwargs):
            written.append(instance.password)

        pre_save.connect(record, sender=User)
        try:
            response = self.client.post(reverse("account:signup"), details())
        finally:
            pre_save.disconnect(record, sender=User)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(written)
        self.assertNotIn("correct horse battery", written)
        user = User.objects.get(username="newcomer")
        self.assertTrue(user.check_password("correct horse battery"))

    def test_a_password_that_is_the_username_is_refused(self):
        response = self.client.post(
            reverse("account:signup"),
            details(username="wintergreen42", password="wintergreen42"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="wintergreen42").exists())
        self.assertContains(response, "too similar")

    def test_a_weak_password_is_still_refused_once(self):
        response = self.client.post(
            reverse("account:signup"), details(password="password")
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="newcomer").exists())
        self.assertEqual(
            response.context["user_form"].errors["password"],
            ["This password is too common."],
        )

    def test_a_good_password_signs_up_and_goes_to_enrolment(self):
        response = self.client.post(reverse("account:signup"), details())

        self.assertRedirects(
            response, reverse("account:mfa_setup"), fetch_redirect_response=False
        )
