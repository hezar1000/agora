"""The Institution settings page, and the pages that read it."""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from peer_home.models import Institution
from peer_home.testing import NeutralInstitutionTestCase

URL = "/institution/"


class InstitutionPageAccessTests(NeutralInstitutionTestCase):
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


class InstitutionSettingsTests(NeutralInstitutionTestCase):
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


class ExampleAddressTests(NeutralInstitutionTestCase):
    """Example email addresses use the institution's email domain."""

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("root", "r@example.com", "x!23456"))

    def set_domain(self, domain):
        institution = Institution.current()
        institution.email_domain = domain
        institution.save()

    def support_placeholder(self, response):
        return response.context["form"].fields["support_email"].widget.attrs["placeholder"]

    def test_without_a_domain_the_examples_are_neutral(self):
        self.assertEqual(self.support_placeholder(self.client.get(URL)), "agora-help@example.edu")

    def test_the_examples_use_the_saved_domain(self):
        self.set_domain("sfu.ca")
        response = self.client.get(URL)
        self.assertEqual(self.support_placeholder(response), "agora-help@sfu.ca")
        policies = response.context["form"].fields["policies_url"].widget.attrs["placeholder"]
        self.assertEqual(policies, "https://sfu.ca/policies")

    def test_no_page_shows_example_edu_once_a_domain_is_set(self):
        self.set_domain("sfu.ca")
        pages = [URL, reverse("account:password_reset")]
        for url in pages:
            with self.subTest(url=url):
                page = self.client.get(url).content.decode()
                self.assertNotIn('placeholder="agora-help@example.edu"', page)
                self.assertNotIn('placeholder="you@example.edu"', page)
                self.assertNotIn('placeholder="https://example.edu', page)

    def test_a_refused_form_shows_the_domain_just_typed(self):
        self.set_domain("sfu.ca")
        response = self.client.post(URL, {"email_domain": "ubc.ca", "brand_colour": "red"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.support_placeholder(response), "agora-help@ubc.ca")

    def test_an_invalid_domain_just_typed_is_not_shown(self):
        response = self.client.post(URL, {"email_domain": "not a domain", "brand_colour": "red"})
        self.assertEqual(self.support_placeholder(response), "agora-help@example.edu")

    def test_password_reset_uses_it(self):
        self.set_domain("sfu.ca")
        self.client.logout()
        reset = self.client.get(reverse("account:password_reset")).content.decode()
        self.assertIn('placeholder="you@sfu.ca"', reset)


class NeutralDefaultsTests(NeutralInstitutionTestCase):
    def test_an_unconfigured_deployment_names_no_institution(self):
        institution = Institution.current()
        self.assertEqual(institution.display_name, "your institution")
        self.assertEqual(institution.example_email, "you@example.edu")
        self.assertEqual(institution.default_timezone, "UTC")


class InstitutionPresetTests(NeutralInstitutionTestCase):
    """SFU and UBC can be filled in from the page; nothing is saved by choosing."""

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("root", "r@example.com", "x!23456"))

    def test_the_page_offers_sfu_and_ubc(self):
        import json
        import re

        page = self.client.get(URL).content.decode()
        self.assertIn('<option value="sfu">Simon Fraser University</option>', page)
        self.assertIn('<option value="ubc">University of British Columbia</option>', page)
        # The picker is not a form field: choosing a preset is never submitted.
        self.assertRegex(page, r'<select id="institution-preset" class="form-select"')
        self.assertNotRegex(page, r'<select[^>]*name="[^"]*preset')
        data = json.loads(
            re.search(
                r'<script id="institution-presets" type="application/json">(.*?)</script>',
                page,
                re.S,
            ).group(1)
        )
        self.assertEqual(data["ubc"]["brand_colour"], "#002145")
        self.assertEqual(data["sfu"]["brand_colour"], "#a6192e")

    def test_opening_the_page_changes_nothing(self):
        self.client.get(URL)
        self.assertEqual(Institution.current().name, "")

    def test_each_preset_saves_as_it_is_filled_in(self):
        from peer_home.institution_presets import INSTITUTION_PRESETS

        for key, preset in INSTITUTION_PRESETS.items():
            with self.subTest(preset=key):
                data = {
                    "name": "", "support_email": "", "email_domain": "",
                    "brand_colour": "#1f3a5f", "policies_name": "",
                    "policies_url": "", "default_timezone": "UTC",
                    **preset,
                }
                response = self.client.post(URL, data)
                self.assertRedirects(response, URL, fetch_redirect_response=False)
                saved = Institution.current()
                for field, value in preset.items():
                    self.assertEqual(getattr(saved, field), value, field)
