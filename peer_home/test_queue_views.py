"""The per-list open, raise, lower, clear and close views, for all four lists.

Green, Blue, Red and Yellow once had a hand-copied view each for every action.
They now share one implementation; these tests pin the behaviour each URL had,
so a list cannot drift from the others again.
"""

from datetime import timedelta

import pytz
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from peer_course import hand_events
from peer_course.models import Course, CourseMember, CourseSession, HandRaise
from peer_lecture.models import Lecture

IN_MEMORY_CHANNELS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
SUFFIX = {1: "", 2: "_blue", 3: "_red", 4: "_yellow"}
NAME = {1: "Green", 2: "Blue", 3: "Red", 4: "Yellow"}
FIELDS = hand_events.HAND_FIELDS


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class QueueViewTests(TestCase):
    password = "queue-views-pass"

    def setUp(self):
        self.course = Course.objects.create(
            displayname="Queue views", browsable=True, archived=False,
            included_lists=["1", "2", "3", "4"],
        )
        self.instructors = [
            CourseMember.objects.create(
                course=self.course, role="instructor",
                user=User.objects.create_user(f"qv-instructor-{n}", password=self.password),
            )
            for n in range(2)
        ]
        self.student = CourseMember.objects.create(
            course=self.course, role="student",
            user=User.objects.create_user("qv-student", password=self.password),
        )
        tz = pytz.timezone(self.course.course_timezone)
        start = timezone.localtime(timezone.now(), tz) - timedelta(hours=1)
        CourseSession.objects.create(
            course=self.course, is_template=False,
            session_date=start.date(), start_time_pst=start.time(),
            end_time_pst=(start + timedelta(hours=2)).time(),
        )
        Lecture.create(self.course.id)

    def post_as(self, member, url):
        self.client.logout()
        self.client.login(username=member.user.username, password=self.password)
        session = self.client.session
        session["course_id"] = self.course.id
        session.save()
        response = self.client.post(url)
        self.assertEqual(response.status_code, 200, url)
        return response

    def flags(self, member):
        member.refresh_from_db()
        return {lid: getattr(member, field) for lid, field in FIELDS.items()}

    def test_each_list_opens_for_every_instructor_and_takes_a_hand(self):
        for lid in FIELDS:
            with self.subTest(list=NAME[lid]):
                self.post_as(self.instructors[0], f"/enable{SUFFIX[lid]}/")
                for instructor in self.instructors:
                    self.assertTrue(self.flags(instructor)[lid])

                response = self.post_as(self.student, f"/enable{SUFFIX[lid]}/")
                self.assertEqual(
                    response.json()["hand"], f"Your hand is up in the {NAME[lid]} list. "
                )
                self.assertTrue(self.flags(self.student)[lid])
                self.assertTrue(
                    HandRaise.objects.filter(
                        member=self.student, participation_list=lid, resolved_at__isnull=True
                    ).exists()
                )

    def test_a_closed_list_refuses_the_hand(self):
        for lid in FIELDS:
            with self.subTest(list=NAME[lid]):
                response = self.post_as(self.student, f"/enable{SUFFIX[lid]}/")
                self.assertEqual(
                    response.json()["hand"],
                    f"The {NAME[lid]} list is disabled by the instructor for now.",
                )
                self.assertFalse(self.flags(self.student)[lid])

    def test_raising_in_another_list_moves_the_hand(self):
        self.post_as(self.instructors[0], "/enable_all/")
        self.post_as(self.student, "/enable_blue/")
        self.post_as(self.student, "/enable_red/")
        self.assertEqual(self.flags(self.student), {1: False, 2: False, 3: True, 4: False})
        moved = HandRaise.objects.get(member=self.student, participation_list=2)
        self.assertEqual(moved.resolution, HandRaise.Resolution.MOVED)

    def test_a_click_on_a_closed_list_keeps_the_hand_where_it_is(self):
        self.post_as(self.instructors[0], "/enable_blue/")
        self.post_as(self.student, "/enable_blue/")
        response = self.post_as(self.student, "/enable_red/")
        self.assertFalse(response.json()["raised"])
        self.assertEqual(self.flags(self.student), {1: False, 2: True, 3: False, 4: False})

    def test_a_student_lowers_only_their_own_hand_in_one_list(self):
        self.course.allow_multiple_queues = True
        self.course.save()
        self.post_as(self.instructors[0], "/enable_all/")
        for lid in FIELDS:
            self.post_as(self.student, f"/enable{SUFFIX[lid]}/")

        self.post_as(self.student, "/disable_red/")

        self.assertEqual(self.flags(self.student), {1: True, 2: True, 3: False, 4: True})
        self.assertEqual(self.flags(self.instructors[0]), {1: True, 2: True, 3: True, 4: True})

    def test_closing_a_list_lowers_its_hands_and_leaves_the_others(self):
        self.course.allow_multiple_queues = True
        self.course.save()
        for lid in FIELDS:
            with self.subTest(list=NAME[lid]):
                self.post_as(self.instructors[0], "/enable_all/")
                for raised in FIELDS:
                    self.post_as(self.student, f"/enable{SUFFIX[raised]}/")

                self.post_as(self.instructors[1], f"/disable{SUFFIX[lid]}/")

                expected = {other: other != lid for other in FIELDS}
                self.assertEqual(self.flags(self.student), expected)
                for instructor in self.instructors:
                    self.assertEqual(self.flags(instructor), expected)
                lowered = HandRaise.objects.filter(
                    member=self.student, participation_list=lid
                ).latest("raised_at")
                self.assertEqual(lowered.resolution, HandRaise.Resolution.CLEARED)

    def test_clearing_a_list_lowers_its_hands_and_keeps_it_open(self):
        self.course.allow_multiple_queues = True
        self.course.save()
        for lid in FIELDS:
            with self.subTest(list=NAME[lid]):
                self.post_as(self.instructors[0], "/enable_all/")
                for raised in FIELDS:
                    self.post_as(self.student, f"/enable{SUFFIX[raised]}/")

                self.post_as(self.instructors[0], f"/clear_all{SUFFIX[lid]}/")

                self.assertEqual(
                    self.flags(self.student), {other: other != lid for other in FIELDS}
                )
                self.assertTrue(all(self.flags(self.instructors[0]).values()))

    def test_the_all_lists_actions_cover_every_list(self):
        self.course.allow_multiple_queues = True
        self.course.save()
        self.post_as(self.instructors[0], "/enable_all/")
        for instructor in self.instructors:
            self.assertTrue(all(self.flags(instructor).values()))
        for lid in FIELDS:
            self.post_as(self.student, f"/enable{SUFFIX[lid]}/")

        self.post_as(self.instructors[0], "/clear_all_lists/")
        self.assertFalse(any(self.flags(self.student).values()))
        self.assertTrue(all(self.flags(self.instructors[1]).values()))

        for lid in FIELDS:
            self.post_as(self.student, f"/enable{SUFFIX[lid]}/")
        self.post_as(self.instructors[0], "/disable_all/")
        self.assertFalse(any(self.flags(self.student).values()))
        for instructor in self.instructors:
            self.assertFalse(any(self.flags(instructor).values()))

    def test_students_may_not_clear_or_open_every_list(self):
        for url in ("/clear_all/", "/clear_all_red/", "/clear_all_lists/", "/enable_all/"):
            with self.subTest(url=url):
                self.client.logout()
                self.client.login(username=self.student.user.username, password=self.password)
                session = self.client.session
                session["course_id"] = self.course.id
                session.save()
                self.assertEqual(self.client.post(url).status_code, 403)

    def test_the_views_accept_only_post(self):
        self.client.login(username=self.student.user.username, password=self.password)
        session = self.client.session
        session["course_id"] = self.course.id
        session.save()
        for action in ("enable", "disable", "clear_all", "random_student"):
            for lid in FIELDS:
                with self.subTest(url=f"/{action}{SUFFIX[lid]}/"):
                    self.assertEqual(self.client.get(f"/{action}{SUFFIX[lid]}/").status_code, 405)


class LectureScreenSignInTests(TestCase):
    def test_signed_out_visitors_are_sent_to_sign_in(self):
        # It used to look the anonymous user up as a course member and fail
        # with a server error instead.
        response = self.client.get("/agora_dash/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/account/login/", response["Location"])
