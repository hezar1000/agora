"""Which day it is, for a course, is the course's day, not the server's.

The server runs in UTC by default and a course in its own zone, so the two
dates differ for hours every day: in Vancouver from 16:00 (17:00 in summer)
until midnight. Pages that took "today" from the server's clock dropped
tonight's lecture from the course home in those hours.
"""

from datetime import datetime, time
from unittest import mock

import pytz
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from peer_course import attendance_views
from peer_course.course_home import next_session
from peer_course.models import Course, CourseMember, CourseSession, HandRaise


def at(zone, *when):
    return pytz.timezone(zone).localize(datetime(*when))


@override_settings(TIME_ZONE="UTC")
class CourseDayTests(TestCase):
    def course(self, zone):
        return Course.objects.create(
            displayname=f"Course in {zone}", browsable=True, archived=False,
            course_timezone=zone,
        )

    def session(self, course, day, start, end, **extra):
        return CourseSession.objects.create(
            course=course, is_template=False, session_date=day,
            start_time_pst=time(*start), end_time_pst=time(*end), **extra,
        )

    def test_an_evening_lecture_is_next_after_the_servers_midnight(self):
        course = self.course("America/Vancouver")
        today = datetime(2026, 12, 16).date()
        self.session(course, today, (9, 0), (10, 20), ended=True)
        tonight = self.session(course, today, (18, 0), (19, 20))
        self.session(course, datetime(2026, 12, 17).date(), (9, 0), (10, 20))

        # 17:00 in Vancouver is already 01:00 on the 17th in UTC.
        session, live = next_session(course, at=at("America/Vancouver", 2026, 12, 16, 17, 0))

        self.assertEqual(session, tonight)
        self.assertFalse(live)

    def test_todays_lecture_is_listed_before_the_servers_midnight(self):
        # The other way round: 08:00 in Tokyo is still 23:00 yesterday in UTC.
        course = self.course("Asia/Tokyo")
        held = self.session(course, datetime(2026, 12, 17).date(), (7, 0), (7, 50))
        student = CourseMember.objects.create(
            course=course, user=User.objects.create_user("tokyo-student"), role="student",
        )
        HandRaise.objects.create(member=student, session=held, participation_list=1)

        with mock.patch(
            "django.utils.timezone.now",
            return_value=at("Asia/Tokyo", 2026, 12, 17, 8, 0),
        ):
            past = list(attendance_views._past_sessions(course))

        self.assertEqual(past, [held])
