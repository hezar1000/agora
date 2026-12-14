"""Someone signing in for the first time is pointed at the About page.

On this branch the welcome prompt opens while the account has no first
name, so that is what "the first time" means here.
"""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse


class WelcomeToAgoraTests(TestCase):
    ABOUT = 'id="welcome-about-heading"'

    def test_shown_beside_the_welcome_prompt(self):
        self.client.force_login(User.objects.create_user("newcomer"))
        page = self.client.get(reverse("course:list"))
        self.assertContains(page, self.ABOUT)
        self.assertContains(page, reverse("account:about"))

    def test_stays_for_the_rest_of_the_first_visit(self):
        self.client.force_login(User.objects.create_user("newcomer"))
        self.client.post(reverse("account:update_name"), {"first_name": "Ada"})
        self.assertContains(self.client.get(reverse("course:list")), self.ABOUT)

    def test_gone_from_the_next_sign_in(self):
        user = User.objects.create_user("newcomer")
        self.client.force_login(user)
        self.client.post(reverse("account:update_name"), {"first_name": "Ada"})
        self.client.logout()
        self.client.force_login(user)
        self.assertNotContains(self.client.get(reverse("course:list")), self.ABOUT)
