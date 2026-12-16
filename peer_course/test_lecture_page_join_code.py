"""The lecture page does not print the student join code to course members."""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from peer_course.models import Course, CourseMember


IN_MEMORY_CHANNELS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
}
CODE = "amber-falcon-harbour"


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class LecturePageJoinCodeTests(TestCase):
    def setUp(self):
        self.course = Course.objects.create(
            displayname="Contemporary Art", browsable=True, archived=False,
            stucode=CODE,
        )
        self.users = {}
        for role in ("instructor", "ta", "student", "guest"):
            user = User.objects.create_user("page-" + role)
            CourseMember.objects.create(course=self.course, user=user, role=role)
            self.users[role] = user

    def page(self, role, course=None):
        self.client.force_login(self.users[role])
        session = self.client.session
        session["course_id"] = (course or self.course).pk
        session.save()
        response = self.client.get(reverse("home:agora_dash"))
        self.assertEqual(response.status_code, 200)
        return response

    def test_members_are_not_shown_the_join_code(self):
        for role in ("student", "ta", "guest"):
            with self.subTest(role=role):
                response = self.page(role)
                self.assertNotContains(response, CODE)
                self.assertContains(response, "<h2>Contemporary Art</h2>")

    def test_the_instructor_page_is_unchanged(self):
        self.assertContains(self.page("instructor"), "Student Join: " + CODE)

    def test_a_course_without_temp_in_its_name_shows_its_name_to_everyone(self):
        other = Course.objects.create(
            displayname="Linear Algebra", browsable=True, archived=False,
            stucode="quiet-maple-lantern",
        )
        for role in ("instructor", "student"):
            CourseMember.objects.create(course=other, user=self.users[role], role=role)
            with self.subTest(role=role):
                response = self.page(role, other)
                self.assertContains(response, "<h2>Linear Algebra</h2>")
                self.assertNotContains(response, "quiet-maple-lantern")
