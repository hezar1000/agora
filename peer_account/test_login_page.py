"""The sign-in page: one form, and quieter routes beside it."""

import re
from pathlib import Path

from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings

from peer_home.models import Institution
from peer_home.testing import NeutralInstitutionTestCase

PAGE = Path(__file__).resolve().parent / "templates" / "user-signup-and-login.html"


def render(**context):
    return render_to_string("user-signup-and-login.html", context)


class LoginPageTests(SimpleTestCase):
    def setUp(self):
        self.source = PAGE.read_text()

    def test_signing_in_is_the_only_thing_presented_as_a_primary_button(self):
        page = render(is_login=True, SIGNUP_ENABLED=True, GUEST_SESSIONS_ENABLED=True)
        primary = re.findall(r'<button[^>]*class="[^"]*btn-primary[^"]*"[^>]*>(.*?)</button>', page, re.S)
        self.assertEqual(primary, ["Sign in"])

    def test_the_form_can_be_submitted_without_a_mouse(self):
        # A <div> takes no keyboard events, and a form with two fields and no
        # submit button gets no implicit submission either, so Enter did
        # nothing.
        login = self.source[self.source.index('<form id="login-form"'):]
        login = login[: login.index("</form>")]
        self.assertRegex(login, r'<button type="submit"[^>]*>Sign in</button>')

    def test_a_forgotten_password_is_always_one_click_away(self):
        page = render(is_login=True)
        self.assertIn("/account/password_reset/", page)

    def test_signup_rules_are_not_applied_to_the_login_form(self):
        # The rules include a minimum length on `password`, and the login form
        # has a field of that name: applying them there locks out any older
        # account with a shorter password.
        login = self.source[self.source.index('<form id="login-form"'):]
        login = login[: login.index("</form>")]
        signup = self.source[self.source.index('<form id="signup-form"'):]
        signup = signup[: signup.index("</form>")]
        self.assertNotIn("minlength", login)
        self.assertNotIn("pattern=", login)
        self.assertRegex(signup, r'name="password"[^>]*minlength="8"')

    def test_focus_stays_visible_on_the_small_targets(self):
        self.assertIn(".local-login-toggle:focus-visible", self.source)

    def test_the_login_page_does_not_link_to_itself(self):
        # With signup disabled the footer fell through to its else branch and
        # rendered "Already have an account? Log in" -- on the login page,
        # linking to the login page.
        page = render(is_login=True, SIGNUP_ENABLED=False, GUEST_SESSIONS_ENABLED=False)
        self.assertIn("Sign in", page)
        self.assertNotIn("Already have an", page)
        self.assertNotIn("Create an Agora account", page)

    def test_demo_doors_follow_the_guest_sessions_switch(self):
        def page(enabled):
            return render(is_login=True, SIGNUP_ENABLED=True, GUEST_SESSIONS_ENABLED=enabled)
        self.assertIn("Join a lecture or demo class with a code", page(True))
        self.assertIn("Start a demo class as the instructor", page(True))
        self.assertNotIn("demo class with a code", page(False))
        self.assertNotIn("Start a demo class", page(False))

    def test_signup_and_signin_links_preserve_the_destination(self):
        login_page = render(is_login=True, SIGNUP_ENABLED=True, next="/course/list/")
        signup_page = render(is_login=False, next="/course/list/")
        self.assertIn("/account/signup/?next=/course/list/", login_page)
        self.assertIn("/account/login/?next=/course/list/", signup_page)

    def test_no_institution_is_named_in_the_template(self):
        for name in ("UBC", "CWL", "British Columbia"):
            with self.subTest(name=name):
                self.assertNotIn(name, self.source)


class SignupLinkTests(TestCase):
    # Off by default on the ubc-login branch, as on main: at UBC people sign
    # in with CWL. A settings file can still turn it on.
    def test_the_sign_in_page_does_not_offer_signing_up_by_default(self):
        page = self.client.get("/account/login/").content.decode()
        self.assertNotIn('href="/account/signup/"', page)

    @override_settings(SIGNUP_ENABLED=True)
    def test_the_sign_in_page_offers_signing_up_when_enabled(self):
        page = self.client.get("/account/login/").content.decode()
        self.assertIn('href="/account/signup/"', page)
        self.assertEqual(self.client.get("/account/signup/").status_code, 200)


class InstitutionOnTheLoginPageTests(NeutralInstitutionTestCase):
    def test_the_institution_name_and_colour_come_from_its_settings(self):
        institution = Institution.current()
        institution.name = "Example University"
        institution.brand_colour = "#123456"
        institution.save()
        page = self.client.get("/account/login/").content.decode()
        self.assertIn("Example University", page)
        self.assertIn("--agora-brand: #123456", page)

    def test_the_footer_links_the_institution_and_the_source_code(self):
        institution = Institution.current()
        institution.name = "Example University"
        institution.website = "https://www.example.edu"
        institution.save()
        page = self.client.get("/account/login/").content.decode()
        self.assertIn('<a href="https://www.example.edu" target="_blank" rel="noopener">Example University</a>', page)
        self.assertIn('href="https://github.com/hezar1000/agora/tree/agora-2.0"', page)

    def test_without_a_website_the_institution_is_named_but_not_linked(self):
        institution = Institution.current()
        institution.name = "Example University"
        institution.save()
        page = self.client.get("/account/login/").content.decode()
        self.assertIn("Agora at Example University", page)


class HomepageTests(SimpleTestCase):
    def test_the_about_page_is_offered_more_than_once(self):
        # The introduction and the closing banner each link to it, so
        # someone who has not met Agora can find out what it is.
        page = render(is_login=True)
        self.assertGreaterEqual(page.count('href="/account/about/"'), 2)

    def test_the_homepage_shows_only_real_screenshots(self):
        # The pictures are the About pages' own captures of the app, not a
        # drawing of it, and each one exists.
        page = render(is_login=True)
        shots = re.findall(r'src="/static/(peer_account/about/[^"]+)"', page)
        self.assertTrue(shots)
        for shot in shots:
            with self.subTest(shot=shot):
                self.assertTrue((Path(__file__).resolve().parent / "static" / shot).exists())

    def test_the_signup_page_has_no_introduction(self):
        page = render(is_login=False)
        self.assertNotIn("auth-intro", page)
        self.assertNotIn("auth--home", page)
