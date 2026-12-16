"""Who may change an account, and what a demonstration-class guest may reach.

An instructor may open the edit page of anyone in their course, and may put
anyone on the site into their course. Together those must not add up to owning
the account: the address is where a password reset goes, and the username is
what a first single sign-in is matched against.

A guest who starts a demonstration class from the sign-in page holds the
instructor role in it without anyone having vouched for them, so none of the
above may be reachable from there at all.
"""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from peer_account.models import Profile
from peer_course.models import Course, CourseMember


def _edit_post(user, **changes):
    data = {
        "username": user.username,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "preferred_first_name": "",
        "preferred_last_name": "",
    }
    data.update(changes)
    return data


class InstructorEditingAMemberTests(TestCase):
    def setUp(self):
        self.course = Course.objects.create(
            displayname="Boundaries 101", browsable=False, archived=False,
        )
        self.instructor = User.objects.create_user("prof", email="prof@example.invalid")
        self.student = User.objects.create_user(
            "12345678", email="student@example.invalid", password="a-real-password-1",
        )
        self.admin = User.objects.create_user(
            "site-admin", email="admin@example.invalid", password="a-real-password-2",
            is_staff=True, is_superuser=True,
        )
        CourseMember.objects.create(course=self.course, user=self.instructor, role="instructor")
        CourseMember.objects.create(course=self.course, user=self.student, role="student")
        CourseMember.objects.create(course=self.course, user=self.admin, role="student")
        self.client.force_login(self.instructor)

    def _url(self, user):
        return reverse("account:edit", kwargs={"uid": user.pk})

    def test_an_instructor_can_still_open_a_members_edit_page(self):
        self.assertEqual(self.client.get(self._url(self.student)).status_code, 200)

    def test_an_instructor_cannot_change_a_members_address(self):
        response = self.client.post(
            self._url(self.student), _edit_post(self.student, email="thief@example.invalid"),
        )

        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.assertEqual(self.student.email, "student@example.invalid")

    def test_an_instructor_cannot_change_an_administrators_address(self):
        self.client.post(
            self._url(self.admin), _edit_post(self.admin, email="thief@example.invalid"),
        )

        self.admin.refresh_from_db()
        self.assertEqual(self.admin.email, "admin@example.invalid")

    def test_an_instructor_cannot_rename_a_staff_account(self):
        # A staff account's username used to be editable by anyone who could
        # open the form. Renaming it to a student number hands it to whoever
        # signs in with that number.
        self.client.post(
            self._url(self.admin), _edit_post(self.admin, username="87654321"),
        )

        self.admin.refresh_from_db()
        self.assertEqual(self.admin.username, "site-admin")

    def test_an_instructor_can_still_set_a_members_preferred_name(self):
        self.client.post(
            self._url(self.student), _edit_post(self.student, preferred_first_name="Sam"),
        )

        self.assertEqual(
            Profile.objects.get(user=self.student).preferred_first_name, "Sam"
        )

    def test_the_owner_can_change_their_own_address(self):
        self.client.force_login(self.student)
        self.client.post(
            self._url(self.student), _edit_post(self.student, email="new@example.invalid"),
        )

        self.student.refresh_from_db()
        self.assertEqual(self.student.email, "new@example.invalid")

    def test_a_staff_member_cannot_rename_themselves(self):
        staff = User.objects.create_user("staffer", email="s@example.invalid", is_staff=True)
        self.client.force_login(staff)
        self.client.post(self._url(staff), _edit_post(staff, username="87654321"))

        staff.refresh_from_db()
        self.assertEqual(staff.username, "staffer")

    def test_a_site_administrator_can_change_both(self):
        self.client.force_login(self.admin)
        self.client.post(
            self._url(self.student),
            _edit_post(self.student, username="11112222", email="fixed@example.invalid"),
        )

        self.student.refresh_from_db()
        self.assertEqual(self.student.username, "11112222")
        self.assertEqual(self.student.email, "fixed@example.invalid")


class AddingAMemberTests(TestCase):
    def setUp(self):
        self.course = Course.objects.create(
            displayname="Boundaries 102", browsable=False, archived=False,
        )
        self.instructor = User.objects.create_user("prof2")
        self.outsider = User.objects.create_user("outsider", email="o@example.invalid")
        CourseMember.objects.create(course=self.course, user=self.instructor, role="instructor")
        self.client.force_login(self.instructor)
        self.url = "/course/%s/add_user/" % self.course.id

    def test_an_instructor_can_add_someone_as_a_ta(self):
        self.client.post(self.url, {"user": self.outsider.id, "role": "ta"})

        member = CourseMember.objects.get(course=self.course, user=self.outsider)
        self.assertEqual(member.role, "ta")

    def test_a_role_the_form_does_not_offer_is_refused(self):
        # "superuser" is stored as text and counts as an instructor.
        for role in ("superuser", "guest", "Instructor", "anything"):
            self.client.post(self.url, {"user": self.outsider.id, "role": role})

        self.assertFalse(
            CourseMember.objects.filter(course=self.course, user=self.outsider).exists()
        )

    def test_a_blank_role_still_means_student(self):
        self.client.post(self.url, {"user": self.outsider.id, "role": ""})

        member = CourseMember.objects.get(course=self.course, user=self.outsider)
        self.assertEqual(member.role, "student")

    def test_a_student_cannot_add_anyone(self):
        student = User.objects.create_user("stu")
        CourseMember.objects.create(course=self.course, user=student, role="student")
        self.client.force_login(student)

        response = self.client.post(self.url, {"user": self.outsider.id, "role": "student"})

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            CourseMember.objects.filter(course=self.course, user=self.outsider).exists()
        )


@override_settings(GUEST_SESSIONS_ENABLED=True, ALLOWED_HOSTS=["*", "testserver"])
class DemonstrationGuestTests(TestCase):
    """Starting from nothing but the sign-in page."""

    def setUp(self):
        self.victim = User.objects.create_user(
            "site-admin", email="admin@example.invalid", password="a-real-password-3",
            is_staff=True, is_superuser=True,
        )
        # Start a demonstration class exactly as an anonymous visitor does.
        response = self.client.post(reverse("course:sandbox_start"), {"name": "Mallory"})
        self.assertEqual(response.status_code, 302)
        self.course = Course.objects.get(is_sandbox=True)
        self.host = CourseMember.objects.get(course=self.course, role="instructor").user

    def test_the_guest_really_is_the_instructor_of_its_class(self):
        # The premise of every test below.
        member = CourseMember.objects.get(course=self.course, user=self.host)
        self.assertTrue(member.is_sandbox_guest)
        self.assertTrue(member.is_instructor())

    def test_a_guest_cannot_add_an_existing_account_to_its_class(self):
        response = self.client.post(
            "/course/%s/add_user/" % self.course.id,
            {"user": self.victim.id, "role": "student"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            CourseMember.objects.filter(course=self.course, user=self.victim).exists()
        )

    def test_a_guest_cannot_search_the_sites_accounts(self):
        response = self.client.get(
            reverse("account:get_unenrolled_users", kwargs={"cid": self.course.id}),
            {"term": "example"},
            headers={"x-requested-with": "XMLHttpRequest"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "admin@example.invalid", status_code=404)

    def test_a_guest_cannot_open_or_edit_a_real_account_in_its_class(self):
        # Someone joins the demonstration with the account they already have.
        visitor = User.objects.create_user(
            "22223333", email="visitor@example.invalid", password="a-real-password-4",
        )
        CourseMember.objects.create(course=self.course, user=visitor, role="student")

        for name in ("account:view", "account:edit"):
            response = self.client.get(reverse(name, kwargs={"uid": visitor.id}))
            self.assertEqual(response.status_code, 404, name)

        self.client.post(
            reverse("account:edit", kwargs={"uid": visitor.id}),
            _edit_post(visitor, email="thief@example.invalid"),
        )
        visitor.refresh_from_db()
        self.assertEqual(visitor.email, "visitor@example.invalid")

    def test_the_whole_chain_ends_nowhere(self):
        # Add the administrator, repoint their address, ask for a reset.
        self.client.post(
            "/course/%s/add_user/" % self.course.id,
            {"user": self.victim.id, "role": "student"},
        )
        self.client.post(
            reverse("account:edit", kwargs={"uid": self.victim.id}),
            _edit_post(self.victim, email="thief@example.invalid", username="87654321"),
        )

        self.victim.refresh_from_db()
        self.assertEqual(self.victim.email, "admin@example.invalid")
        self.assertEqual(self.victim.username, "site-admin")

    def test_a_guest_can_still_see_its_own_account(self):
        response = self.client.get(reverse("account:view", kwargs={"uid": self.host.id}))
        self.assertEqual(response.status_code, 200)
