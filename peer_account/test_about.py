"""The About page and a page for each key feature it lists."""

import json

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.html import escape

from peer_account import about_features
from peer_account.about_features import INSTRUCTOR, SCREENSHOT_DIR, STUDENT


def page_for(feature):
    return reverse("account:about_feature", kwargs={"slug": feature.slug})


class AboutPageTests(TestCase):
    def test_the_features_come_in_class_order(self):
        # The interface first, then what a lecture uses, then the rest.
        self.assertEqual(
            [feature.slug for feature in about_features.FEATURES],
            ["layout", "hand-lists", "polls", "message-board",
             "session-management", "participation-scoring", "classroom-microphone"],
        )

    def test_the_polls_page_covers_every_kind_of_poll(self):
        titles = " ".join(
            step.title for phase in about_features.BY_SLUG["polls"].phases for step in phase.steps
        )
        for kind in ("Multiple choice", "Likert", "Numerical", "Participation", "Text response"):
            with self.subTest(kind=kind):
                self.assertIn(kind, titles)

    def test_each_key_feature_opens_its_page(self):
        page = self.client.get(reverse("account:about"))
        self.assertEqual(page.status_code, 200)
        for feature in about_features.FEATURES:
            if feature.slug in about_features.HIDDEN_FOR_NOW:
                continue
            with self.subTest(feature=feature.slug):
                self.assertContains(page, page_for(feature))
                if feature.slug not in about_features.IN_WHY_AGORA:
                    self.assertContains(page, escape(feature.title))
                    self.assertContains(page, escape(feature.summary))

    def test_features_hidden_for_now_get_no_card(self):
        page = self.client.get(reverse("account:about"))
        for slug in about_features.HIDDEN_FOR_NOW:
            with self.subTest(feature=slug):
                self.assertNotContains(page, page_for(about_features.BY_SLUG[slug]))

    def test_features_in_why_agora_get_no_card_of_their_own(self):
        page = self.client.get(reverse("account:about"))
        for slug in about_features.IN_WHY_AGORA:
            with self.subTest(feature=slug):
                self.assertNotContains(page, escape(about_features.BY_SLUG[slug].summary))


class DemoButtonTests(TestCase):
    @override_settings(GUEST_SESSIONS_ENABLED=True)
    def test_the_demo_class_is_offered_signed_in_or_out(self):
        from django.contrib.auth.models import User

        demo = reverse("course:sandbox_start")
        self.assertContains(self.client.get(reverse("account:about")), demo)
        self.client.force_login(User.objects.create_user("enrolled-reader"))
        self.assertContains(self.client.get(reverse("account:about")), demo)

    @override_settings(GUEST_SESSIONS_ENABLED=False)
    def test_no_demo_button_when_demo_classes_are_off(self):
        self.assertNotContains(self.client.get(reverse("account:about")), "Try a demo class")


class FeaturePageTests(TestCase):
    def test_each_page_walks_through_every_step(self):
        for feature in about_features.FEATURES:
            with self.subTest(feature=feature.slug):
                page = self.client.get(page_for(feature))
                self.assertEqual(page.status_code, 200)
                for phase in feature.phases:
                    self.assertContains(page, escape(phase.title))
                    for step in phase.steps:
                        self.assertContains(page, escape(step.title))
                        self.assertContains(page, escape(step.text))

    def test_each_feature_explains_both_the_instructor_and_the_student_side(self):
        for feature in about_features.FEATURES:
            with self.subTest(feature=feature.slug):
                who = {step.who for phase in feature.phases for step in phase.steps}
                self.assertEqual(who, {INSTRUCTOR, STUDENT})

    def test_screenshots_have_text_alternatives_and_a_display_size(self):
        for feature in about_features.FEATURES:
            page = self.client.get(page_for(feature)).content.decode()
            for shot in feature.screenshots:
                with self.subTest(feature=feature.slug, shot=shot.file):
                    self.assertIn(f"peer_account/about/{shot.file}", page)
                    self.assertTrue(shot.alt.strip())
                    self.assertIn(f'width="{shot.width}"', page)

    def test_every_screenshot_and_its_size_are_in_the_repository(self):
        # tests/about_screenshots.py writes both; a page naming one that is
        # not there shows a broken image.
        sizes = json.loads((SCREENSHOT_DIR / "manifest.json").read_text())
        for feature in about_features.FEATURES:
            for shot in feature.screenshots:
                with self.subTest(shot=shot.file):
                    self.assertTrue((SCREENSHOT_DIR / shot.file).exists())
                    self.assertIn(shot.file, sizes)

    def test_each_page_opens_with_the_whole_screen_highlighted(self):
        for feature in about_features.FEATURES:
            if feature.slug == "layout":
                continue  # opens with the whole screens instead
            with self.subTest(feature=feature.slug):
                self.assertIsNotNone(feature.overview)
                self.assertEqual(feature.screenshots[0], feature.overview)
                page = self.client.get(page_for(feature)).content.decode()
                overview = page.index(f"peer_account/about/{feature.overview.file}")
                first_step = page.index('<li class="feature-step')
                self.assertLess(overview, first_step)

    def test_only_the_microphone_page_shows_the_microphone(self):
        for feature in about_features.FEATURES:
            if feature.slug == "classroom-microphone":
                continue
            for shot in feature.screenshots:
                with self.subTest(feature=feature.slug, shot=shot.file):
                    self.assertFalse(shot.file.startswith("microphone-"))
                    self.assertNotIn("microphone", shot.file)

    def test_pages_link_to_their_neighbours_and_back(self):
        first, second = about_features.FEATURES[:2]
        page = self.client.get(page_for(second))
        self.assertContains(page, page_for(first))
        self.assertContains(page, reverse("account:about"))

    def test_an_unknown_feature_is_not_found(self):
        response = self.client.get(
            reverse("account:about_feature", kwargs={"slug": "no-such-feature"})
        )
        self.assertEqual(response.status_code, 404)


class MenuPreviewTests(TestCase):
    """Signed out, the About pages show the menu inside a course, locked."""

    def test_someone_signed_out_sees_the_locked_menu(self):
        for url in (reverse("account:about"), page_for(about_features.FEATURES[0])):
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertContains(page, 'class="app-nav-preview"')
                self.assertContains(page, "to use these.")

    def test_a_signed_in_menu_is_left_as_it_was(self):
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.create_user("menu-reader"))
        for url in (reverse("account:about"), page_for(about_features.FEATURES[0])):
            with self.subTest(url=url):
                self.assertNotContains(self.client.get(url), "app-nav-preview")
