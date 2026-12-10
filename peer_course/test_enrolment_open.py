"""Opening and closing a course to new students.

Closing enrolment stops the student code from enrolling anyone. Everyone
already enrolled stays, and the TA and instructor codes still work, so staff
can be added to a course that students can no longer join.
"""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from peer_course.base import CourseBase
from peer_course.forms import CourseForm
from peer_course.models import Course, CourseMember


class EnrolmentOpenTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("enrol-owner")
        self.course = CourseBase.create(self.owner, "CPSC 990 2026W1", True)
        CourseBase._enroll(self.owner, self.course, "instructor")

    def close(self):
        Course.objects.filter(pk=self.course.pk).update(enrolment_open=False)
        self.course.refresh_from_db()

    def enrol(self, username, code):
        user = User.objects.create_user(username)
        self.client.force_login(user)
        self.client.post(reverse("course:enroll"), {"coursecode": code})
        return user

    def messages_for(self, user):
        response = self.client.get(reverse("course:list"))
        return [str(message) for message in response.context["messages"]]

    def test_a_new_course_is_open(self):
        self.assertTrue(self.course.enrolment_open)
        student = self.enrol("joins-open", self.course.stucode)
        self.assertTrue(
            CourseMember.objects.filter(course=self.course, user=student, role="student").exists()
        )

    def test_a_closed_course_turns_the_student_code_away_and_says_why(self):
        self.close()
        student = self.enrol("joins-closed", self.course.stucode)
        self.assertFalse(CourseMember.objects.filter(course=self.course, user=student).exists())
        self.assertTrue(
            any("Enrolment in this course is closed" in m for m in self.messages_for(student))
        )

    def test_students_already_enrolled_stay(self):
        student = self.enrol("joined-before", self.course.stucode)
        self.close()
        self.assertTrue(
            CourseMember.objects.get(course=self.course, user=student).active
        )

    def test_staff_codes_still_work_while_closed(self):
        self.close()
        ta = self.enrol("joins-as-ta", self.course.tascode)
        self.assertEqual(CourseMember.objects.get(course=self.course, user=ta).role, "ta")
        instructor = self.enrol("joins-as-instructor", self.course.instructor_code)
        self.assertEqual(
            CourseMember.objects.get(course=self.course, user=instructor).role, "instructor"
        )

    def test_the_switch_is_with_the_enrolment_codes_in_the_settings(self):
        groups = {group["id"]: group for group in CourseForm(instance=self.course).fieldsets()}
        names = [field.name for field in groups["enrolment"]["fields"]]
        self.assertEqual(names[0], "enrolment_open")
        self.client.force_login(self.owner)
        page = self.client.get(reverse("course:edit", kwargs={"cid": self.course.id}))
        self.assertContains(page, 'name="enrolment_open"')

    def test_the_course_list_says_when_enrolment_is_closed(self):
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(reverse("course:list")), "(Enrolment closed)")
        self.close()
        self.assertContains(self.client.get(reverse("course:list")), "(Enrolment closed)")
