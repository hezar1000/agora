"""Only an instructor starts or ends a lecture, as the lecture page offers."""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from peer_course.models import Course, CourseMember

from .models import Lecture


IN_MEMORY_CHANNELS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
}


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class LectureToggleRoleTests(TestCase):
    def setUp(self):
        self.course = Course.objects.create(
            displayname="Course One", browsable=True, archived=False
        )
        self.users = {}
        for role in ("instructor", "ta", "student"):
            user = User.objects.create_user(role, password="pw")
            CourseMember.objects.create(course=self.course, user=user, role=role)
            self.users[role] = user
        self.url = reverse("home:polling_instructor")

    def login(self, role):
        self.client.force_login(self.users[role])
        session = self.client.session
        session["course_id"] = self.course.pk
        session.save()

    def open_lectures(self):
        return Lecture.objects.filter(course=self.course, end_time__isnull=True).count()

    def test_ta_cannot_start_a_lecture(self):
        self.login("ta")

        response = self.client.post(self.url, {"toggle-lecture": "start"})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.open_lectures(), 0)

    def test_ta_cannot_end_a_lecture(self):
        Lecture.objects.create(course=self.course)
        self.login("ta")

        response = self.client.post(self.url, {"toggle-lecture": "end"})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.open_lectures(), 1)

    def test_student_cannot_start_a_lecture(self):
        self.login("student")

        response = self.client.post(self.url, {"toggle-lecture": "start"})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.open_lectures(), 0)

    def test_instructor_starts_and_ends_a_lecture(self):
        self.login("instructor")

        started = self.client.post(self.url, {"toggle-lecture": "start"})
        self.assertEqual(started.status_code, 200)
        self.assertTrue(started.json()["begin"])
        self.assertEqual(self.open_lectures(), 1)

        ended = self.client.post(self.url, {"toggle-lecture": "end"})
        self.assertEqual(ended.status_code, 200)
        self.assertFalse(ended.json()["begin"])
        self.assertEqual(self.open_lectures(), 0)

    def test_superuser_can_still_start_a_lecture(self):
        admin = User.objects.create_superuser("admin", password="pw")
        self.client.force_login(admin)
        session = self.client.session
        session["course_id"] = self.course.pk
        session.save()

        response = self.client.post(self.url, {"toggle-lecture": "start"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.open_lectures(), 1)

    def test_ta_still_reaches_the_polling_console(self):
        Lecture.objects.create(course=self.course)
        self.login("ta")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
