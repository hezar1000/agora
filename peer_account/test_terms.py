"""The welcome prompt on the course list, which asks everyone to accept the terms.

Accepting is recorded on the profile. The prompt used to open only while the
account had no first name, so anyone whose name came from the institution's
sign-in never saw the terms. Now the terms are asked for whatever the name,
and the name box shows only when the account has none, and may be left empty.
"""

import re

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from peer_account.models import Profile
from peer_course.base import CourseBase
from peer_course.models import CourseMember


class TermsPromptTests(TestCase):
    def list_page(self, user):
        self.client.force_login(user)
        return self.client.get(reverse("course:list"))

    def accepted_at(self, user):
        return Profile.objects.get(user=user).terms_accepted_at

    def test_named_account_still_asked_for_terms_without_name_box(self):
        user = User.objects.create_user("named", first_name="Ada")
        response = self.list_page(user)
        self.assertContains(response, 'id="termsModal"')
        self.assertContains(response, 'name="accept_terms"')
        self.assertNotContains(response, 'name="first_name"')

    @override_settings(ASK_FOR_NAME=False)
    def test_no_name_box_while_asking_for_names_is_off(self):
        user = User.objects.create_user("unnamed")
        response = self.list_page(user)
        self.assertContains(response, 'id="termsModal"')
        self.assertNotContains(response, 'name="first_name"')

    @override_settings(ASK_FOR_NAME=True)
    def test_unnamed_account_gets_optional_name_box(self):
        user = User.objects.create_user("unnamed")
        response = self.list_page(user)
        self.assertContains(response, 'id="termsModal"')
        self.assertContains(response, 'name="first_name"')
        name_input = re.search(r'<input[^>]*name="first_name"[^>]*>', response.content.decode())
        self.assertNotIn("required", name_input.group(0))

    def test_accepting_records_it_and_closes_the_prompt(self):
        user = User.objects.create_user("named", first_name="Ada")
        self.client.force_login(user)
        self.client.post(reverse("account:update_name"), {"accept_terms": "1"})
        self.assertIsNotNone(self.accepted_at(user))
        self.assertNotContains(self.list_page(user), 'id="termsModal"')

    def test_accepting_without_a_name_keeps_the_name_empty(self):
        user = User.objects.create_user("unnamed")
        self.client.force_login(user)
        self.client.post(reverse("account:update_name"), {"accept_terms": "1", "first_name": "  "})
        user.refresh_from_db()
        self.assertEqual(user.first_name, "")
        self.assertIsNotNone(self.accepted_at(user))
        self.assertNotContains(self.list_page(user), 'id="termsModal"')

    def test_a_given_name_is_saved_when_the_account_had_none(self):
        user = User.objects.create_user("unnamed")
        self.client.force_login(user)
        self.client.post(reverse("account:update_name"), {"accept_terms": "1", "first_name": "Grace"})
        user.refresh_from_db()
        self.assertEqual(user.first_name, "Grace")

    def test_a_given_name_does_not_replace_the_institutions(self):
        user = User.objects.create_user("named", first_name="Ada")
        self.client.force_login(user)
        self.client.post(reverse("account:update_name"), {"accept_terms": "1", "first_name": "Mallory"})
        user.refresh_from_db()
        self.assertEqual(user.first_name, "Ada")

    def test_not_ticking_the_box_records_nothing(self):
        user = User.objects.create_user("unnamed")
        self.client.force_login(user)
        self.client.post(reverse("account:update_name"), {"first_name": "Grace"})
        user.refresh_from_db()
        self.assertEqual(user.first_name, "")
        self.assertIsNone(self.accepted_at(user))
        self.assertContains(self.list_page(user), 'id="termsModal"')

    def test_accepting_again_keeps_the_first_time(self):
        user = User.objects.create_user("named", first_name="Ada")
        self.client.force_login(user)
        self.client.post(reverse("account:update_name"), {"accept_terms": "1"})
        first = self.accepted_at(user)
        self.client.post(reverse("account:update_name"), {"accept_terms": "1"})
        self.assertEqual(self.accepted_at(user), first)

    def test_get_changes_nothing(self):
        user = User.objects.create_user("unnamed")
        self.client.force_login(user)
        response = self.client.get(reverse("account:update_name"))
        self.assertEqual(response.status_code, 405)
        self.assertIsNone(self.accepted_at(user))

    def test_demonstration_guests_are_not_asked(self):
        course = CourseBase.create(
            User.objects.create_user("owner"), "CPSC 999 2026W1", True
        )
        guest = User.objects.create_user("guest-1", first_name="Visitor")
        CourseMember.objects.create(
            course=course, user=guest, role="guest", active=True, is_sandbox_guest=True
        )
        self.assertNotContains(self.list_page(guest), 'id="termsModal"')


class WelcomeToAgoraTests(TestCase):
    """Someone signing in for the first time is pointed at the About page."""

    ABOUT = 'id="welcome-about-heading"'

    def test_shown_beside_the_terms_prompt(self):
        user = User.objects.create_user("newcomer", first_name="Ada")
        self.client.force_login(user)
        page = self.client.get(reverse("course:list"))
        self.assertContains(page, self.ABOUT)
        self.assertContains(page, reverse("account:about"))

    def test_stays_for_the_rest_of_the_first_visit(self):
        user = User.objects.create_user("newcomer", first_name="Ada")
        self.client.force_login(user)
        self.client.post(reverse("account:update_name"), {"accept_terms": "1"})
        self.assertContains(self.client.get(reverse("course:list")), self.ABOUT)

    def test_gone_from_the_next_sign_in(self):
        user = User.objects.create_user("newcomer", first_name="Ada")
        self.client.force_login(user)
        self.client.post(reverse("account:update_name"), {"accept_terms": "1"})
        self.client.logout()
        self.client.force_login(user)
        self.assertNotContains(self.client.get(reverse("course:list")), self.ABOUT)

