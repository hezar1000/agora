"""Starting a demonstration class does not make an account an instructor.

Where course creation is by invitation, an account may create a course once
it is an instructor of one. Anyone signed in can start a demonstration class
and is its instructor, which used to count.
"""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from peer_course import sandbox
from peer_course.base import CourseBase
from peer_course.models import Course, CourseMember


@override_settings(
    GUEST_SESSIONS_ENABLED=True,
    OPEN_COURSE_CREATION=False,
    ALLOWED_HOSTS=["*", "testserver"],
)
class DemoHostCourseCreationTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user("plain-student")
        self.client.force_login(self.student)

    def create_course(self, name):
        return self.client.post(reverse("course:create"), {"cname": name})

    def test_hosting_a_demo_does_not_open_course_creation(self):
        demo = sandbox.create(self.student)
        self.assertTrue(
            CourseMember.objects.filter(
                course=demo, user=self.student, role="instructor", active=True
            ).exists()
        )

        response = self.create_course("Squatted name")

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Course.objects.filter(displayname="Squatted name").exists())
        self.assertFalse(CourseBase.is_instructor_some_course(self.student))

    def test_starting_a_demo_through_the_page_does_not_open_it_either(self):
        self.client.post(reverse("course:sandbox_start"))

        response = self.create_course("Squatted name")

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Course.objects.filter(displayname="Squatted name").exists())

    def test_an_instructor_of_a_real_course_can_still_create_one(self):
        real = Course.objects.create(
            displayname="A real course", browsable=True, archived=False
        )
        CourseMember.objects.create(course=real, user=self.student, role="instructor")

        self.create_course("A second course")

        self.assertTrue(Course.objects.filter(displayname="A second course").exists())
        self.assertTrue(CourseBase.is_instructor_some_course(self.student))

    def test_the_host_still_runs_their_demo(self):
        demo = sandbox.create(self.student)

        self.assertTrue(CourseBase.is_instructor(self.student, demo.pk))
