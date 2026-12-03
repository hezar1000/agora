"""The top of a student's record page: who it belongs to, photo included."""

import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.test import Client, TestCase, override_settings

from peer_account.models import Profile
from peer_course.models import Course, CourseMember

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class MemberRecordHeaderTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.course = Course.objects.create(displayname="Record", browsable=False, archived=False)
        self.student_user = User.objects.create_user(
            "s1234567", first_name="Alexandra", last_name="Wong", email="alex@example.edu",
        )
        self.student = CourseMember.objects.create(course=self.course, user=self.student_user, role="student")
        self.url = f"/course/{self.course.id}/{self.student_user.id}/"
        self.photo_url = f"/account/{self.student_user.id}/protected_photo/"

    def _staff(self, role):
        user = User.objects.create_user(f"{role}-staff")
        CourseMember.objects.create(course=self.course, user=user, role=role)
        client = Client()
        client.force_login(user)
        session = client.session
        session["course_id"] = self.course.id
        session.save()
        return client

    def _give_photo(self):
        profile, _ = Profile.objects.get_or_create(user=self.student_user)
        profile.photo.save("face.png", ContentFile(b"not-really-a-png"), save=True)

    def test_the_course_header_then_the_name_user_id_and_email(self):
        page = self._staff("instructor").get(self.url).content.decode()

        self.assertIn('<div id="agora-header-with-btn">', page)
        self.assertIn("<h2>Record</h2>", page)
        self.assertIn('class="student-card__name">Alexandra Wong<', page)
        self.assertIn("<dt>User ID</dt>", page)
        self.assertIn("s1234567", page)
        self.assertIn("mailto:alex@example.edu", page)

    def test_an_instructor_sees_the_photo(self):
        self._give_photo()
        client = self._staff("instructor")

        self.assertIn(f'src="{self.photo_url}"', client.get(self.url).content.decode())
        self.assertEqual(client.get(self.photo_url).status_code, 200)

    def test_a_ta_gets_initials_not_a_photo_they_cannot_load(self):
        self._give_photo()
        page = self._staff("ta").get(self.url).content.decode()

        self.assertNotIn(self.photo_url, page)
        self.assertIn(">AW<", page)

    def test_no_photo_shows_initials(self):
        page = self._staff("instructor").get(self.url).content.decode()

        self.assertNotIn(self.photo_url, page)
        self.assertIn(">AW<", page)

    def test_a_preferred_name_shows_the_registered_one_too(self):
        profile, _ = Profile.objects.get_or_create(user=self.student_user)
        profile.preferred_first_name = "Alex"
        profile.save()

        page = self._staff("instructor").get(self.url).content.decode()

        self.assertIn('class="student-card__name">Alex Wong<', page)
        self.assertIn("Registered as Alexandra Wong", page)


class RecordedHandRaisesTests(TestCase):
    """The record's hand-raise table loads a page at a time, on request."""

    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        from peer_course.models import HandRaise

        self.course = Course.objects.create(displayname="Long term", browsable=False, archived=False)
        user = User.objects.create_user("keen-raiser")
        self.student = CourseMember.objects.create(course=self.course, user=user, role="student")
        self.page_url = f"/course/{self.course.id}/{user.id}/"
        self.rows_url = f"/course/{self.course.id}/{user.id}/hand_raises/"
        start = timezone.now() - timedelta(days=90)
        # 130 raises, several sharing a timestamp, so a page boundary can fall
        # inside a tie.
        HandRaise.objects.bulk_create([
            HandRaise(
                member=self.student, participation_list=1,
                raised_at=start + timedelta(minutes=n // 3),
                resolved_at=start + timedelta(minutes=n // 3, seconds=30),
                resolution=HandRaise.Resolution.LOWERED,
            )
            for n in range(130)
        ])
        self.client = Client()
        instructor = User.objects.create_user("record-teacher")
        CourseMember.objects.create(course=self.course, user=instructor, role="instructor")
        self.client.force_login(instructor)

    def test_the_page_itself_carries_no_rows(self):
        page = self.client.get(self.page_url).content.decode()

        self.assertIn("&middot; 130", page)
        self.assertNotIn("Lowered by the student", page)

    def test_paging_reaches_every_raise_once(self):
        from peer_course.views import CourseViews

        seen, cursor, pages = 0, "", 0
        while True:
            response = self.client.get(self.rows_url, {"before": cursor} if cursor else {})
            self.assertEqual(response.status_code, 200)
            data = response.json()
            rows = data["html"].count("<tr>")
            self.assertLessEqual(rows, CourseViews.HAND_RAISE_PAGE)
            seen += rows
            pages += 1
            cursor = data["next"]
            if not cursor:
                break

        self.assertEqual(seen, 130)
        self.assertEqual(pages, 3)

    def test_a_record_from_before_the_log_falls_back_to_participations(self):
        from peer_course.models import CourseParticipation, HandRaise

        HandRaise.objects.all().delete()
        CourseParticipation.objects.create(
            participant=self.student, participation_list=2,
            participation_points_gained=1, spoke_upon_participation=True,
        )

        data = self.client.get(self.rows_url).json()

        self.assertIn("Chosen to speak", data["html"])
        self.assertEqual(data["next"], "")

    def test_a_bad_cursor_is_refused(self):
        self.assertEqual(self.client.get(self.rows_url, {"before": "yesterday"}).status_code, 400)

    def test_another_student_cannot_read_the_rows(self):
        other = User.objects.create_user("nosy")
        CourseMember.objects.create(course=self.course, user=other, role="student")
        client = Client()
        client.force_login(other)

        self.assertIn(client.get(self.rows_url).status_code, (403, 404))
