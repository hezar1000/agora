"""The Institution settings page, and the pages that read it."""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from peer_home.models import Institution

URL = "/institution/"


class InstitutionPageAccessTests(TestCase):
    def test_signed_out_visitors_are_sent_to_sign_in(self):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account:login"), response["Location"])

    def test_only_a_superuser_may_open_it(self):
        self.client.force_login(User.objects.create_user("instructor"))
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.post(URL, {"name": "Hijacked"}).status_code, 403)
        self.assertEqual(Institution.current().name, "")

    def test_a_superuser_finds_it_in_the_navigation(self):
        self.client.force_login(User.objects.create_superuser("root", "r@example.com", "x!23456"))
        page = self.client.get(reverse("course:list")).content.decode()
        self.assertIn(f'href="{URL}"', page)


class InstitutionSettingsTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("root", "r@example.com", "x!23456"))

    def post(self, **changes):
        data = {
            "name": "Example University",
            "support_email": "help@example.edu",
            "email_domain": "example.edu",
            "brand_colour": "#224466",
            "policies_name": "the Student Code of Conduct",
            "policies_url": "https://example.edu/conduct",
            "default_timezone": "America/Chicago",
        }
        data.update(changes)
        return self.client.post(URL, data)

    def test_saving_takes_effect_at_once(self):
        response = self.post()
        self.assertRedirects(response, URL, fetch_redirect_response=False)
        institution = Institution.current()
        self.assertEqual(institution.name, "Example University")
        self.assertEqual(institution.default_timezone, "America/Chicago")
        self.assertEqual(Institution.objects.count(), 1)

    def test_bad_values_are_refused(self):
        for field, value in (
            ("brand_colour", "red"),
            ("email_domain", "@not a domain"),
            ("default_timezone", "Mars/Olympus_Mons"),
            ("support_email", "not-an-email"),
        ):
            with self.subTest(field=field):
                response = self.post(**{field: value})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors.get(field))

    def test_a_leading_at_sign_is_forgiven_in_the_domain(self):
        self.post(email_domain="@Example.EDU")
        self.assertEqual(Institution.current().email_domain, "example.edu")

    def test_the_pages_that_name_the_institution_use_it(self):
        self.post()
        about = self.client.get(reverse("account:about")).content.decode()
        self.assertIn("help@example.edu", about)
        self.assertIn("#224466", about)

    def test_it_cannot_be_deleted(self):
        with self.assertRaises(TypeError):
            Institution.current().delete()


class NeutralDefaultsTests(TestCase):
    def test_an_unconfigured_deployment_names_no_institution(self):
        institution = Institution.current()
        self.assertEqual(institution.display_name, "your institution")
        self.assertEqual(institution.example_email, "you@example.edu")
        self.assertEqual(institution.default_timezone, "UTC")
