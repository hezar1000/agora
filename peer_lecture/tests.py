import json
from datetime import timedelta

import pytz

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from peer_course.models import Course, CourseMember, CourseParticipation, CourseSession

from .models import Lecture, Message, Poll, PollResult, sanitize_poll_html
from .routing import websocket_urlpatterns


IN_MEMORY_CHANNELS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
}


def make_course(name):
    return Course.objects.create(
        displayname=name,
        browsable=True,
        archived=False,
    )


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class LiveHttpSecurityTests(TestCase):
    def setUp(self):
        self.instructor = User.objects.create_user("instructor", password="pw")
        self.ta = User.objects.create_user("ta", password="pw")
        self.student = User.objects.create_user(
            "student", password="pw", first_name="Student", last_name="One"
        )
        self.other_student = User.objects.create_user(
            "other", password="pw", first_name="Student", last_name="Two"
        )
        self.outsider = User.objects.create_user("outsider", password="pw")
        self.course = make_course("Course One")
        self.other_course = make_course("Course Two")
        for user, role in (
            (self.instructor, "instructor"),
            (self.ta, "ta"),
            (self.student, "student"),
            (self.other_student, "student"),
        ):
            CourseMember.objects.create(course=self.course, user=user, role=role)
        CourseMember.objects.create(
            course=self.other_course,
            user=self.outsider,
            role="instructor",
        )
        self.lecture = Lecture.objects.create(course=self.course)
        self.other_lecture = Lecture.objects.create(course=self.other_course)
        self.template = Poll.objects.create(
            course=self.course,
            title="Visible poll",
            answer=["A"],
            answer_options=json.dumps(["A", "B"]),
            dont_save_answer=False,
            poll_type="iclicker",
            is_visible_to_students=True,
        )
        self.running_poll = Poll.objects.create(
            course=self.course,
            lecture=self.lecture,
            duplicate_of=self.template,
            title=self.template.title,
            answer=self.template.answer,
            answer_options=self.template.answer_options,
            dont_save_answer=False,
            poll_type="iclicker",
            start_time=timezone.now(),
        )
        self.other_poll = Poll.objects.create(
            course=self.other_course,
            lecture=self.other_lecture,
            title="Other course",
            answer=["X"],
            answer_options=json.dumps(["X", "Y"]),
            dont_save_answer=False,
            poll_type="iclicker",
            start_time=timezone.now(),
        )

    def select_course(self, user, course=None):
        self.client.force_login(user)
        session = self.client.session
        session["course_id"] = (course or self.course).pk
        session.save()

    def test_poll_results_require_login_membership_and_course_scope(self):
        url = reverse("home:get_poll_results_json", args=[self.running_poll.pk])
        self.assertEqual(self.client.get(url).status_code, 302)

        self.select_course(self.outsider, self.course)
        self.assertEqual(self.client.get(url).status_code, 403)

        self.select_course(self.instructor)
        other_url = reverse("home:get_poll_results_json", args=[self.other_poll.pk])
        self.assertEqual(self.client.get(other_url).status_code, 404)

    def test_text_results_never_disclose_other_students_to_a_student(self):
        self.running_poll.poll_type = "text"
        self.running_poll.answer_options = json.dumps([])
        self.running_poll.end_time = timezone.now()
        self.running_poll.save()
        PollResult.objects.create(
            poll=self.running_poll,
            auth_user=self.student,
            answer=["my response"],
        )
        PollResult.objects.create(
            poll=self.running_poll,
            auth_user=self.other_student,
            answer=["private response"],
        )

        self.select_course(self.student)
        response = self.client.get(
            reverse("home:get_poll_results_json", args=[self.running_poll.pk])
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual([row["answer"] for row in payload["responses"]], ["my response"])

        self.template.is_visible_to_students = False
        self.template.save(update_fields=["is_visible_to_students"])
        self.assertEqual(
            self.client.get(
                reverse("home:get_poll_results_json", args=[self.running_poll.pk])
            ).status_code,
            403,
        )

    def test_poll_backup_is_instructor_only(self):
        url = reverse("home:download_all_polls_json")
        self.select_course(self.student)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.select_course(self.instructor)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["polls"][0]["title"], self.template.title)

    def test_student_can_only_answer_current_selected_course_poll(self):
        self.select_course(self.student)
        url = reverse("home:polling_student")
        self.assertEqual(
            self.client.get(
                reverse("home:get_poll_results_json", args=[self.running_poll.pk])
            ).status_code,
            403,
        )
        response = self.client.post(
            url,
            {"poll_id": self.running_poll.pk, "poll-answer": "not-an-option"},
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            url,
            {"poll_id": self.running_poll.pk, "poll-answer": "A"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            PollResult.objects.get(poll=self.running_poll, auth_user=self.student).answer,
            ["A"],
        )
        self.client.post(
            url,
            {"poll_id": self.running_poll.pk, "poll-answer": "B"},
        )
        self.assertEqual(
            PollResult.objects.filter(poll=self.running_poll, auth_user=self.student).count(),
            1,
        )
        self.assertEqual(
            PollResult.objects.get(poll=self.running_poll, auth_user=self.student).answer,
            ["B"],
        )

        response = self.client.post(
            url,
            {"poll_id": self.other_poll.pk, "poll-answer": "X"},
        )
        self.assertEqual(response.status_code, 404)

    def test_message_board_rejects_disabled_and_cross_course_operations(self):
        self.lecture.enable_messages = False
        self.lecture.save(update_fields=["enable_messages"])
        self.select_course(self.student)
        response = self.client.post(
            reverse("home:message_student"),
            {"message": "hello"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Message.objects.exists())

        other_message = Message.objects.create(
            lecture=self.other_lecture,
            auth_user=self.outsider,
            message="other course",
        )
        self.select_course(self.instructor)
        response = self.client.post(
            reverse("home:message_instructor"),
            {"broadcast-message": other_message.pk},
        )
        self.assertEqual(response.status_code, 404)
        other_message.refresh_from_db()
        self.assertFalse(other_message.broadcast)

    def test_blocked_list_exposes_only_display_fields(self):
        self.lecture.blocked_students.add(self.student)
        self.select_course(self.instructor)
        response = self.client.get(
            reverse("home:message_instructor"),
            {"get-blocked-list": "true"},
        )
        self.assertEqual(response.status_code, 200)
        row = response.json()["blocked_students"][0]
        self.assertEqual(set(row), {"id", "first_name", "last_name"})

    def test_incremental_message_delivery_uses_exact_scoped_primary_key(self):
        first = Message.objects.create(
            lecture=self.lecture,
            auth_user=self.student,
            message="deliver this exact row",
        )
        Message.objects.create(
            lecture=self.lecture,
            auth_user=self.other_student,
            message="newer row must not be substituted",
        )
        other_message = Message.objects.create(
            lecture=self.other_lecture,
            auth_user=self.outsider,
            message="other course",
        )
        self.select_course(self.instructor)
        url = reverse("home:message_instructor")

        response = self.client.get(
            url,
            {"get-messages": "true", "message-id": first.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["message_id"], first.pk)
        self.assertIn("deliver this exact row", response.json()["html_content"])
        self.assertNotIn("newer row must not be substituted", response.json()["html_content"])
        self.assertEqual(
            self.client.get(
                url,
                {"get-messages": "true", "message-id": other_message.pk},
            ).status_code,
            404,
        )

    def test_delete_archives_template_and_preserves_history(self):
        self.running_poll.end_time = timezone.now()
        self.running_poll.save(update_fields=["end_time"])
        self.select_course(self.instructor)
        response = self.client.post(
            reverse("home:polling_instructor"),
            {"delete-poll": "true", "saved-poll-id": self.template.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.template.refresh_from_db()
        self.assertTrue(self.template.archived)
        self.assertTrue(Poll.objects.filter(pk=self.running_poll.pk).exists())

    def test_move_hands_is_list_only_and_idempotent(self):
        self.running_poll.end_time = timezone.now()
        self.running_poll.save(update_fields=["end_time"])
        self.select_course(self.instructor)
        url = reverse("home:polling_instructor")
        response = self.client.post(url, {"move-hands": self.running_poll.pk})
        self.assertEqual(response.status_code, 400)

        list_template = Poll.objects.create(
            course=self.course,
            title="Lists",
            answer=[],
            answer_options=json.dumps(["Green", "Blue", "Red", "Yellow"]),
            dont_save_answer=False,
            poll_type="list",
        )
        list_poll = Poll.objects.create(
            course=self.course,
            lecture=self.lecture,
            duplicate_of=list_template,
            title="Lists",
            answer=[],
            answer_options=list_template.answer_options,
            dont_save_answer=False,
            poll_type="list",
            start_time=timezone.now() - timedelta(minutes=2),
            end_time=timezone.now() - timedelta(minutes=1),
        )
        PollResult.objects.create(
            poll=list_poll,
            auth_user=self.student,
            answer=["Blue"],
        )
        # In the course's zone, which is the one sessions are read in; the
        # server's can be a day apart.
        local_now = timezone.localtime(timezone.now(), pytz.timezone(self.course.course_timezone))
        CourseSession.objects.create(
            course=self.course,
            # The window is dated from its start, not from now. Taking the
            # date from `now` while taking the start time from an hour earlier
            # wraps past midnight between 00:00 and 01:00 -- the session then
            # claimed to start at 23:0x tonight, was not active, and these
            # tests failed for the first hour of every day.
            session_date=(local_now - timedelta(hours=1)).date(),
            start_time_pst=(local_now - timedelta(hours=1)).time(),
            end_time_pst=(local_now + timedelta(hours=1)).time(),
        )

        first = self.client.post(url, {"move-hands": list_poll.pk})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["moved_count"], 1)
        second = self.client.post(url, {"move-hands": list_poll.pk})
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.json()["already_moved"])
        self.assertEqual(CourseParticipation.objects.filter(session__course=self.course).count(), 1)
        membership = CourseMember.objects.get(course=self.course, user=self.student)
        self.assertTrue(membership.hand_up_list_2)
        self.assertFalse(membership.hand_up)

    def test_lecture_lifecycle_requires_post(self):
        self.lecture.end_time = timezone.now()
        self.lecture.save(update_fields=["end_time"])
        self.select_course(self.instructor)
        url = reverse("home:polling_instructor")
        get_response = self.client.get(url, {"toggle-lecture": "start"})
        self.assertEqual(get_response.status_code, 200)
        self.assertFalse(Lecture.objects.filter(course=self.course, end_time__isnull=True).exists())
        post_response = self.client.post(url, {"toggle-lecture": "start"})
        self.assertEqual(post_response.status_code, 200)
        self.assertTrue(post_response.json()["begin"])
        self.assertEqual(
            Lecture.objects.filter(course=self.course, end_time__isnull=True).count(),
            1,
        )


class PollSanitizerTests(TestCase):
    def test_poll_html_removes_executable_content_and_keeps_formatting(self):
        dirty = (
            '<p onclick="alert(1)"><strong>Question</strong>'
            '<script>alert(2)</script>'
            '<a href="javascript:alert(3)" target="_blank">link</a>'
            '<img src="data:image/svg+xml;base64,PHN2Zz4=" onerror="alert(4)"></p>'
        )
        cleaned = sanitize_poll_html(dirty)
        self.assertIn("<strong>Question</strong>", cleaned)
        self.assertNotIn("script", cleaned.lower())
        self.assertNotIn("onclick", cleaned.lower())
        self.assertNotIn("javascript:", cleaned.lower())
        self.assertNotIn("svg+xml", cleaned.lower())

    def test_poll_html_with_katex_formula_does_not_crash(self):
        # Quill stores formulas as a ql-formula span wrapping KaTeX output,
        # which includes a <math> block. <math> is dropped with its content,
        # so its children must be skipped rather than unwrapped afterwards.
        formula = (
            '<p>Pick <span class="ql-formula" data-value="k&gt;1">'
            '<span contenteditable="false"><span class="katex">'
            '<span class="katex-mathml"><math xmlns="http://www.w3.org/1998/Math/MathML">'
            '<semantics><mrow><mi>k</mi><mo>&gt;</mo><mn>1</mn></mrow>'
            '<annotation encoding="application/x-tex">k&gt;1</annotation>'
            '</semantics></math></span>'
            '<span class="katex-html" aria-hidden="true"><span class="mord">k</span></span>'
            '</span></span></span></p>'
        )
        cleaned = sanitize_poll_html(formula)
        self.assertIn('class="ql-formula"', cleaned)
        self.assertIn('data-value="k&gt;1"', cleaned)
        self.assertNotIn("<math", cleaned)
        self.assertNotIn("aria-hidden", cleaned)

    def test_a_formula_keeps_its_source_not_a_mangled_drawing(self):
        # KaTeX's drawing, stripped of its classes, read "x2" for x^2. The
        # source replaces it, for KaTeX to redraw where the poll is shown.
        formula = (
            '<p>Solve <span class="ql-formula" data-value="x^2+1=0">'
            '<span contenteditable="false"><span class="katex">'
            '<span class="katex-html" aria-hidden="true"><span class="mord">x</span>'
            '<span class="msupsub">2</span></span></span></span></span> now.</p>'
        )
        cleaned = sanitize_poll_html(formula)
        self.assertEqual(
            cleaned,
            '<p>Solve <span class="ql-formula" data-value="x^2+1=0">x^2+1=0</span> now.</p>',
        )
        self.assertEqual(sanitize_poll_html(cleaned), cleaned)

    def test_formula_source_is_text_never_markup(self):
        cleaned = sanitize_poll_html(
            '<span class="ql-formula" data-value="&lt;img src=x onerror=alert(1)&gt;"></span>'
        )
        self.assertNotIn("<img", cleaned)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;</span>", cleaned)

    def test_the_student_poll_page_can_draw_formulas(self):
        from pathlib import Path

        templates = Path(__file__).resolve().parent / "templates"
        # Without a doctype the page is in quirks mode, where KaTeX refuses to run.
        self.assertTrue(
            (templates / "student-poll.html").read_text().startswith("<!DOCTYPE html>")
        )
        self.assertIn(
            "peer_lecture/poll-formulas.js", (templates / "base-lecture.html").read_text()
        )

    def test_lecture_create_returns_the_existing_open_lecture(self):
        course = make_course("Lifecycle Course")
        first = Lecture.create(course.pk)
        second = Lecture.create(course.pk)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(
            Lecture.objects.filter(course=course, end_time__isnull=True).count(),
            1,
        )

    def test_database_rejects_a_second_open_lecture_for_the_course(self):
        course = make_course("Unique Lifecycle Course")
        Lecture.objects.create(course=course)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Lecture.objects.create(course=course)

        self.assertEqual(
            Lecture.objects.filter(course=course, end_time__isnull=True).count(),
            1,
        )


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class LiveWebsocketSecurityTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.member = User.objects.create_user("member", password="pw")
        self.second_member = User.objects.create_user("second-member", password="pw")
        self.outsider = User.objects.create_user("outsider", password="pw")
        self.course = make_course("Socket Course")
        CourseMember.objects.create(
            course=self.course,
            user=self.member,
            role="student",
        )
        CourseMember.objects.create(
            course=self.course,
            user=self.second_member,
            role="student",
        )

    def application_for(self, user):
        router = URLRouter(websocket_urlpatterns)

        async def application(scope, receive, send):
            scope["user"] = user
            await router(scope, receive, send)

        return application

    def test_socket_requires_same_origin_authenticated_course_membership(self):
        async def scenario():
            headers = [(b"host", b"testserver"), (b"origin", b"http://testserver")]
            member_socket = WebsocketCommunicator(
                self.application_for(self.member),
                f"/ws/{self.course.pk}/?auth_id={self.outsider.pk}",
                headers=headers,
            )
            connected, _detail = await member_socket.connect()
            self.assertTrue(connected)
            await member_socket.disconnect()

            outsider_socket = WebsocketCommunicator(
                self.application_for(self.outsider),
                f"/ws/{self.course.pk}/",
                headers=headers,
            )
            connected, _detail = await outsider_socket.connect()
            self.assertFalse(connected)

            cross_origin_socket = WebsocketCommunicator(
                self.application_for(self.member),
                f"/ws/{self.course.pk}/",
                headers=[(b"host", b"testserver"), (b"origin", b"https://evil.example")],
            )
            connected, _detail = await cross_origin_socket.connect()
            self.assertFalse(connected)

        async_to_sync(scenario)()

    def test_sender_user_id_suppresses_only_the_originating_socket(self):
        async def scenario():
            headers = [(b"host", b"testserver"), (b"origin", b"http://testserver")]
            sender = WebsocketCommunicator(
                self.application_for(self.member),
                f"/ws/{self.course.pk}/",
                headers=headers,
            )
            recipient = WebsocketCommunicator(
                self.application_for(self.second_member),
                f"/ws/{self.course.pk}/",
                headers=headers,
            )
            self.assertTrue((await sender.connect())[0])
            self.assertTrue((await recipient.connect())[0])

            await get_channel_layer().group_send(
                f"course_{self.course.pk}",
                {
                    "type": "send_message",
                    "key": "count-hands-up",
                    "send_auth_id": self.member.pk,
                },
            )
            self.assertTrue(await sender.receive_nothing(timeout=0.1))
            self.assertEqual(
                await recipient.receive_json_from(timeout=1),
                {"key": "count-hands-up", "value": None},
            )
            await sender.disconnect()
            await recipient.disconnect()

        async_to_sync(scenario)()

    @override_settings(WEBSOCKET_MEMBERSHIP_REVALIDATION_SECONDS=0)
    def test_deactivated_member_is_revoked_before_next_event(self):
        async def scenario():
            headers = [(b"host", b"testserver"), (b"origin", b"http://testserver")]
            socket = WebsocketCommunicator(
                self.application_for(self.member),
                f"/ws/{self.course.pk}/",
                headers=headers,
            )
            self.assertTrue((await socket.connect())[0])
            await database_sync_to_async(CourseMember.objects.filter(
                course=self.course,
                user=self.member,
            ).update)(active=False)
            await get_channel_layer().group_send(
                f"course_{self.course.pk}",
                {
                    "type": "send_message",
                    "key": "count-hands-up",
                    "send_auth_id": self.second_member.pk,
                },
            )
            output = await socket.receive_output(timeout=1)
            self.assertEqual(output["type"], "websocket.close")
            self.assertEqual(output["code"], 4403)

        async_to_sync(scenario)()


    def test_staff_only_events_reach_staff_pages_and_no_student_page(self):
        instructor = User.objects.create_user("socket-instructor", password="pw")
        ta = User.objects.create_user("socket-ta", password="pw")
        superuser = User.objects.create_superuser("socket-admin", password="pw")
        CourseMember.objects.create(course=self.course, user=instructor, role="instructor")
        CourseMember.objects.create(course=self.course, user=ta, role="ta")

        async def scenario():
            headers = [(b"host", b"testserver"), (b"origin", b"http://testserver")]
            sockets = {}
            for name, user in (
                ("student", self.member),
                ("instructor", instructor),
                ("ta", ta),
                ("superuser", superuser),
            ):
                sockets[name] = WebsocketCommunicator(
                    self.application_for(user),
                    f"/ws/{self.course.pk}/",
                    headers=headers,
                )
                self.assertTrue((await sockets[name].connect())[0])

            await get_channel_layer().group_send(
                f"course_{self.course.pk}_staff",
                {
                    "type": "send_message",
                    "key": "update-hand-status",
                    "send_auth_id": self.second_member.pk,
                },
            )
            self.assertTrue(await sockets["student"].receive_nothing(timeout=0.1))
            for name in ("instructor", "ta", "superuser"):
                self.assertEqual(
                    await sockets[name].receive_json_from(timeout=1),
                    {"key": "update-hand-status", "value": None},
                    name,
                )

            # Course-wide events still reach everyone.
            await get_channel_layer().group_send(
                f"course_{self.course.pk}",
                {
                    "type": "send_message",
                    "key": "start-poll",
                    "value": 7,
                    "send_auth_id": self.second_member.pk,
                },
            )
            for name, socket in sockets.items():
                self.assertEqual(
                    await socket.receive_json_from(timeout=1),
                    {"key": "start-poll", "value": 7},
                    name,
                )

            # A closed staff socket leaves the staff group too.
            staff = get_channel_layer().groups[f"course_{self.course.pk}_staff"]
            self.assertEqual(len(staff), 3)
            await sockets["instructor"].disconnect()
            self.assertEqual(len(staff), 2)
            for name in ("student", "ta", "superuser"):
                await sockets[name].disconnect()

        async_to_sync(scenario)()


class StudentPollSubmitTests(SimpleTestCase):
    """A choice is recorded when the student presses Submit, not on each click.

    Picking an option used to post it at once, so every click on the way to a
    decision reached the instructor's chart as a vote. Text polls always had
    their own Submit button; the choice polls (iClicker, Likert, numerical,
    participation list) now share one.
    """

    def setUp(self):
        from pathlib import Path

        self.source = (
            Path(__file__).resolve().parent / "templates" / "view-poll-student.html"
        ).read_text()
        start = self.source.index("// Handle other poll types")
        self.choice_script = self.source[start:]

    def test_choosing_an_option_does_not_post(self):
        change = self.choice_script.index("radioContainer.addEventListener('change'")
        handler = self.choice_script[change:self.choice_script.index("});", change)]
        self.assertNotIn("fetch(", handler)

    def test_the_answer_is_posted_from_the_submit_button(self):
        click = self.choice_script.index("submitButton.addEventListener('click'")
        handler = self.choice_script[click:]
        self.assertLess(handler.index("fetch('', {"), handler.index("// A page reloaded"))
        self.assertIn("id = 'poll-submit'", self.choice_script)

    def test_no_handler_posts_on_a_label_click(self):
        self.assertNotIn("event.target.tagName !== 'LABEL'", self.choice_script)


class PollFixtures(TestCase):
    """A course with an instructor, a TA, a student and one saved poll."""

    def setUp(self):
        self.instructor = User.objects.create_user("inst", password="pw")
        self.ta = User.objects.create_user("ta", password="pw")
        self.student = User.objects.create_user(
            "stud", password="pw", first_name="Stu", last_name="Dent"
        )
        self.course = make_course("Polls")
        for user, role in (
            (self.instructor, "instructor"),
            (self.ta, "ta"),
            (self.student, "student"),
        ):
            CourseMember.objects.create(course=self.course, user=user, role=role)
        self.lecture = Lecture.objects.create(course=self.course)
        self.template = Poll.objects.create(
            course=self.course,
            title="Template",
            answer=["A"],
            answer_options=json.dumps(["A", "B"]),
            dont_save_answer=False,
            poll_type="iclicker",
        )

    def select_course(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["course_id"] = self.course.pk
        session.save()

    def run_poll(self, **fields):
        values = dict(
            course=self.course,
            lecture=self.lecture,
            duplicate_of=self.template,
            title="Running",
            answer=["A"],
            answer_options=json.dumps(["A", "B"]),
            dont_save_answer=False,
            poll_type="iclicker",
            start_time=timezone.now(),
        )
        values.update(fields)
        return Poll.objects.create(**values)


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class PollWorkflowFixTests(PollFixtures):
    """The first round of fixes from the polling review."""

    # 1 -------------------------------------------------------------------
    def test_the_polls_page_shows_a_running_poll_to_students(self):
        poll = self.run_poll(title="Is this showing?")
        self.select_course(self.student)
        response = self.client.get(reverse("home:polling_student"))
        self.assertContains(response, "Is this showing?")

    def test_results_view_still_does_not_show_the_live_poll(self):
        self.run_poll(title="Is this showing?")
        self.select_course(self.student)
        response = self.client.get(reverse("home:polling_student") + "?stop-poll=true")
        self.assertNotContains(response, "Is this showing?")

    # 2 -------------------------------------------------------------------
    def test_last_poll_is_the_last_stopped_one_never_a_running_one(self):
        earlier = self.run_poll(title="Earlier", end_time=timezone.now())
        self.run_poll(title="Running")
        self.assertEqual(Poll.lastPoll(self.lecture.pk), earlier)

    def test_stop_poll_closes_the_poll_before_telling_students(self):
        poll = self.run_poll()
        self.select_course(self.instructor)
        seen = []
        from peer_lecture import views

        original = views._broadcast

        def spy(course_id, sender, key, value=None):
            if key == "stop-poll":
                seen.append(Poll.objects.get(pk=value).end_time)
            return original(course_id, sender, key, value)

        views._broadcast = spy
        try:
            self.client.post(reverse("home:polling_instructor"), {"stop-poll": ""})
        finally:
            views._broadcast = original
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])

    # 3 -------------------------------------------------------------------
    def test_stopping_a_participation_only_poll_says_how_many_responded(self):
        poll = self.run_poll(dont_save_answer=True)
        PollResult.objects.create(poll=poll, auth_user=self.student, answer=[])
        self.select_course(self.instructor)
        response = self.client.post(reverse("home:polling_instructor"), {"stop-poll": ""})
        self.assertContains(response, "Poll stopped.")
        self.assertContains(response, "1 student responded")
        self.assertContains(response, "saved participation only")

    def test_a_second_stop_click_still_shows_the_results(self):
        self.run_poll(end_time=timezone.now())
        self.select_course(self.instructor)
        response = self.client.post(reverse("home:polling_instructor"), {"stop-poll": ""})
        self.assertContains(response, "Poll stopped.")
        self.assertContains(response, "Poll Results")

    # 4 -------------------------------------------------------------------
    def test_word_limits_survive_a_download_and_upload(self):
        self.template.poll_type = "text"
        self.template.answer_options = json.dumps([])
        self.template.min_word_count = 5
        self.template.max_word_count = 120
        self.template.save()
        self.select_course(self.instructor)
        exported = self.client.get(reverse("home:download_all_polls_json")).json()
        self.assertEqual(exported["polls"][0]["min_word_count"], 5)
        self.assertEqual(exported["polls"][0]["max_word_count"], 120)

        from django.core.files.uploadedfile import SimpleUploadedFile
        upload = SimpleUploadedFile(
            "polls.json", json.dumps(exported).encode(), content_type="application/json"
        )
        response = self.client.post(reverse("home:upload_all_polls_json"), {"polls_file": upload})
        self.assertEqual(response.status_code, 200, response.content)
        imported = Poll.objects.exclude(pk=self.template.pk).get(duplicate_of__isnull=True)
        self.assertEqual((imported.min_word_count, imported.max_word_count), (5, 120))

    def test_an_old_export_without_word_limits_imports_with_the_defaults(self):
        self.select_course(self.instructor)
        from django.core.files.uploadedfile import SimpleUploadedFile
        payload = {"polls": [{"title": "Old", "poll_type": "text", "answer_options": "[]"}]}
        upload = SimpleUploadedFile("polls.json", json.dumps(payload).encode())
        self.client.post(reverse("home:upload_all_polls_json"), {"polls_file": upload})
        imported = Poll.objects.get(title="Old")
        self.assertEqual((imported.min_word_count, imported.max_word_count), (1, 50))

    # 5 -------------------------------------------------------------------
    def test_duplicate_saves_nothing_until_the_copy_is_saved(self):
        self.select_course(self.instructor)
        before = Poll.objects.count()
        response = self.client.post(
            reverse("home:polling_instructor"),
            {"clone-poll": "", "saved-poll-id": self.template.pk},
        )
        self.assertEqual(Poll.objects.count(), before)
        self.assertContains(response, "Template (copy)")
        self.assertContains(response, 'name="saved-poll-id" type="hidden" value=""')

    # 6 -------------------------------------------------------------------
    def test_a_ta_sees_who_wrote_each_text_response(self):
        poll = self.run_poll(
            poll_type="text", answer_options=json.dumps([]), end_time=timezone.now()
        )
        PollResult.objects.create(poll=poll, auth_user=self.student, answer=["hello"])
        self.select_course(self.ta)
        response = self.client.get(reverse("home:polling_instructor") + "?stop-poll=true")
        self.assertContains(response, 'class="poll-name-col">Student</th>')
        self.assertContains(response, "Stu Dent")
        self.assertNotContains(response, "Your Response")
        # The export behind Download Results is instructor-only.
        self.assertNotContains(response, 'id="download-results"')


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class LivePollProjectorTests(PollFixtures):
    """The second round: a live poll is safe to project, and updates at once."""

    def live_results(self, poll):
        return self.client.get(
            reverse("home:polling_instructor"), {"update-results": poll.pk}
        ).json()

    # 7 -------------------------------------------------------------------
    def test_live_results_hold_back_the_correct_answer(self):
        poll = self.run_poll()
        PollResult.objects.create(poll=poll, auth_user=self.student, answer=["A"])
        self.select_course(self.instructor)
        data = self.live_results(poll)
        self.assertEqual(data["counts"]["results"], {"A": 1, "B": 0})
        self.assertEqual(data["counts"]["answer"], [])

    def test_the_correct_answer_appears_once_the_poll_stops(self):
        poll = self.run_poll(end_time=timezone.now())
        self.select_course(self.instructor)
        self.assertEqual(self.live_results(poll)["counts"]["answer"], ["A"])

    # 8 -------------------------------------------------------------------
    def test_text_response_names_start_hidden_with_a_toggle(self):
        poll = self.run_poll(
            poll_type="text", answer_options=json.dumps([]), end_time=timezone.now()
        )
        PollResult.objects.create(poll=poll, auth_user=self.student, answer=["hi"])
        self.select_course(self.instructor)
        response = self.client.get(reverse("home:polling_instructor") + "?stop-poll=true")
        self.assertContains(response, 'id="text-poll-results" class="names-hidden"')
        self.assertContains(response, 'class="poll-name-col">Stu Dent<')
        self.assertContains(response, "poll-names-toggle")

    def test_students_get_no_names_toggle(self):
        poll = self.run_poll(
            poll_type="text", answer_options=json.dumps([]), end_time=timezone.now()
        )
        PollResult.objects.create(poll=poll, auth_user=self.student, answer=["hi"])
        self.select_course(self.student)
        response = self.client.get(reverse("home:polling_student") + "?stop-poll=true")
        self.assertNotContains(response, 'btn-sm poll-names-toggle"')

    # 9 -------------------------------------------------------------------
    def test_an_answer_tells_only_the_staff_pages(self):
        from unittest.mock import patch

        poll = self.run_poll()
        self.select_course(self.student)
        sent = []

        class Layer:
            async def group_send(self, group, event):
                sent.append((group, event["key"]))

        with patch("peer_lecture.views.get_channel_layer", return_value=Layer()):
            response = self.client.post(
                reverse("home:polling_student"),
                {"poll_id": poll.pk, "poll-answer": "A"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(sent, [(f"course_{self.course.pk}_staff", "poll-updated")])

    def test_a_running_poll_page_refreshes_on_each_answer(self):
        self.run_poll()
        self.select_course(self.instructor)
        page = self.client.get(reverse("home:polling_instructor")).content.decode()
        self.assertIn("window.refreshPollResults = function", page)
        self.assertIn("return $.ajax({", page)  # so a refresh knows when it is done

        from pathlib import Path
        polls_page = (
            Path(__file__).resolve().parent.parent
            / "peer_course" / "templates" / "polls.html"
        ).read_text()
        self.assertIn("case 'poll-updated':", polls_page)
        self.assertIn("poll_board.refreshPollResults()", polls_page)


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class PollPolishTests(PollFixtures):
    """The third round: confirmations, labels, saving, fewer queries."""

    # 10 ------------------------------------------------------------------
    def test_deleting_a_saved_poll_asks_first(self):
        self.select_course(self.instructor)
        response = self.client.post(reverse("home:polling_instructor"), {"view-saved-polls": ""})
        self.assertContains(response, 'name="delete-poll"\n                            data-confirm=')
        from pathlib import Path
        script = (
            Path(__file__).resolve().parent.parent
            / "peer_home" / "static" / "js" / "agora-confirm.js"
        ).read_text()
        # The pressed button's name must survive the confirmation.
        self.assertIn("form.requestSubmit(submitter)", script)

    # 11 ------------------------------------------------------------------
    def test_a_new_poll_has_no_shared_default_title(self):
        self.select_course(self.instructor)
        response = self.client.post(reverse("home:polling_instructor"), {"view-create-poll": ""})
        self.assertNotContains(response, "quickpoll - default title")
        self.assertContains(response, 'name="poll-title" value="" data-default-title')
        self.assertContains(response, 'for="poll-mode-iclicker">Multiple choice</label>')

    # 12 ------------------------------------------------------------------
    def test_saving_a_poll_lands_on_the_saved_list(self):
        self.select_course(self.instructor)
        response = self.client.post(reverse("home:polling_instructor"), {
            "save-poll": "", "poll-title": "Fresh", "pollMode": "iclicker",
            "answer-option": ["A", "B"], "options-anonymity": "false",
        })
        self.assertContains(response, "<strong>Saved.</strong> “Fresh” is in your saved polls.")
        self.assertContains(response, 'id="view-saved-polls"')

    # 13 ------------------------------------------------------------------
    def test_visibility_button_says_who_it_is_for(self):
        self.select_course(self.instructor)
        response = self.client.post(reverse("home:polling_instructor"), {"view-saved-polls": ""})
        self.assertContains(response, "Hide from students")
        self.assertNotContains(response, "Multiple choice")  # the editor is not on this page

    def test_moving_hands_opens_the_lists_students_chose(self):
        poll = self.run_poll(
            poll_type="list",
            answer_options=json.dumps(["Green", "Blue", "Red", "Yellow"]),
            end_time=timezone.now(),
        )
        PollResult.objects.create(poll=poll, auth_user=self.student, answer=["Red"])
        CourseSession.objects.create(
            course=self.course,
            session_date=timezone.localdate(),
            start_time_pst=(timezone.localtime() - timedelta(minutes=5)).time(),
            end_time_pst=(timezone.localtime() + timedelta(hours=1)).time(),
        )
        self.course.manual_override = True
        self.course.save(update_fields=["manual_override"])
        self.select_course(self.instructor)
        response = self.client.post(reverse("home:polling_instructor"), {"move-hands": poll.pk})
        self.assertEqual(response.json().get("status"), "success", response.content)
        teacher = CourseMember.objects.get(course=self.course, user=self.instructor)
        # Red received a hand, so Red opens; the others stay as they were.
        self.assertTrue(teacher.hand_up_list_3)
        self.assertFalse(any([teacher.hand_up, teacher.hand_up_list_2, teacher.hand_up_list_4]))
        student = CourseMember.objects.get(course=self.course, user=self.student)
        self.assertTrue(student.hand_up_list_3)

    # 14 ------------------------------------------------------------------
    def test_the_poll_editor_does_not_reload_shared_libraries(self):
        self.select_course(self.instructor)
        page = self.client.post(
            reverse("home:polling_instructor"), {"view-create-poll": ""}
        ).content.decode()
        self.assertEqual(page.count("jquery.min.js"), 1)
        self.assertEqual(page.count("bootstrap.bundle.min.js"), 1)
        self.assertEqual(page.count("quilljs.com_1.3.6_quill.js"), 1)
        self.assertEqual(page.count("<body>"), 0)

    # 15 ------------------------------------------------------------------
    def test_saved_polls_know_when_each_last_ran_in_one_query(self):
        later = timezone.now()
        self.run_poll(start_time=later - timedelta(days=2), end_time=later - timedelta(days=2))
        self.run_poll(start_time=later, end_time=later)
        for i in range(3):
            Poll.objects.create(course=self.course, title=f"Extra {i}",
                                answer_options="[]", dont_save_answer=False)
        with self.assertNumQueries(1):
            polls = Poll.getSavedPolls(self.course.pk)
        template = next(p for p in polls if p.pk == self.template.pk)
        self.assertEqual(template.most_recent_start_time, later)

    def test_text_results_fetch_authors_with_the_answers(self):
        poll = self.run_poll(poll_type="text", answer_options="[]", end_time=timezone.now())
        for i in range(4):
            user = User.objects.create_user(f"s{i}", password="pw")
            PollResult.objects.create(poll=poll, auth_user=user, answer=[f"a{i}"])
        with self.assertNumQueries(2):
            Poll.getResults(poll.pk)

    # 16 ------------------------------------------------------------------
    def test_an_answer_gets_a_short_json_reply(self):
        poll = self.run_poll()
        self.select_course(self.student)
        response = self.client.post(
            reverse("home:polling_student"), {"poll_id": poll.pk, "poll-answer": "A"}
        )
        self.assertEqual(response.json(), {"status": "ok", "answered": True})

    # 17 ------------------------------------------------------------------
    def test_every_live_results_route_holds_back_the_answer(self):
        poll = self.run_poll()
        self.select_course(self.instructor)
        for url in (
            reverse("home:get_poll_results_json", args=[poll.pk]),
            reverse("home:get_poll_results_with_count_json", args=[poll.pk]),
        ):
            with self.subTest(url=url):
                data = self.client.get(url).json()
                counts = data.get("counts", data)
                self.assertEqual(counts["answer"], [])

    def test_moving_hands_from_the_polls_page_goes_to_the_lecture_screen(self):
        poll = self.run_poll(
            poll_type="list",
            answer_options=json.dumps(["Green", "Blue", "Red", "Yellow"]),
            end_time=timezone.now(),
        )
        self.select_course(self.instructor)
        page = self.client.get(reverse("home:polling_instructor") + "?stop-poll=true")
        self.assertContains(
            page, f'window.top.location.href = "{reverse("peer_home:agora_dash")}";'
        )


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class ParticipationPollListTests(PollFixtures):
    """A participation poll offers the lists the course uses, and keeps them.

    A course may use two lists one week and four the next. A new poll offers
    what is shown now; a saved poll keeps its own lists, and is refused (with
    the reason) where it would need a list the course has hidden.
    """

    def hide(self, *colours):
        config = json.loads(self.course.color_config or "{}")
        for colour in ("green", "blue", "red", "yellow"):
            config[f"hidden_{colour}"] = colour in colours
        self.course.color_config = json.dumps(config)
        self.course.save(update_fields=["color_config"])

    def saved_list_poll(self, colours, title="Pick a list"):
        return Poll.objects.create(
            course=self.course, title=title, answer=[],
            answer_options=json.dumps([c.title() for c in colours]),
            dont_save_answer=False, poll_type="list", list_colors=list(colours),
        )

    def instructor_post(self, data):
        self.select_course(self.instructor)
        return self.client.post(reverse("home:polling_instructor"), data)

    def test_a_new_poll_offers_only_the_lists_shown(self):
        self.hide("red", "yellow")
        page = self.instructor_post({"view-create-poll": ""}).content.decode()
        self.assertIn('name="list-color" value="green"', page)
        self.assertIn('name="list-color" value="blue"', page)
        self.assertNotIn('name="list-color" value="red"', page)
        self.assertNotIn('name="list-color" value="yellow"', page)

    def test_a_two_list_poll_saves_its_two_lists(self):
        self.instructor_post({
            "save-poll": "", "poll-title": "Two lists", "pollMode": "list",
            "list-option": ["Answer", "Ask"], "list-color": ["green", "blue"],
        })
        poll = Poll.objects.get(title="Two lists")
        self.assertEqual(poll.list_colors, ["green", "blue"])
        self.assertEqual(json.loads(poll.answer_options), ["Answer", "Ask"])

    def test_a_poll_using_a_hidden_list_does_not_start(self):
        poll = self.saved_list_poll(["green", "blue", "red"])
        self.hide("red")
        response = self.instructor_post({
            "start-poll": "", "saved-poll-id": poll.pk, "id": self.lecture.pk,
        })
        self.assertContains(response, "uses the Red list, which this course isn&#x27;t showing now, so it can&#x27;t be started")
        self.assertFalse(Poll.objects.filter(duplicate_of=poll).exists())

    def test_a_poll_whose_lists_are_shown_starts_with_them(self):
        poll = self.saved_list_poll(["green", "blue"])
        self.hide("red", "yellow")
        self.instructor_post({"start-poll": "", "saved-poll-id": poll.pk, "id": self.lecture.pk})
        running = Poll.objects.get(duplicate_of=poll)
        self.assertEqual(running.list_colors, ["green", "blue"])

    def test_an_old_four_list_poll_counts_as_using_all_four(self):
        old = Poll.objects.create(
            course=self.course, title="Old", answer=[],
            answer_options=json.dumps(["Green", "Blue", "Red", "Yellow"]),
            dont_save_answer=False, poll_type="list",
        )
        self.assertEqual(old.list_colours_used(), ["green", "blue", "red", "yellow"])
        self.hide("yellow")
        self.assertEqual(old.hidden_lists_used(self.course), ["yellow"])

    def test_duplicating_a_poll_that_uses_a_hidden_list_is_refused(self):
        poll = self.saved_list_poll(["green", "blue", "red", "yellow"])
        self.hide("red", "yellow")
        response = self.instructor_post({"clone-poll": "", "saved-poll-id": poll.pk})
        self.assertContains(response, "uses the Red and Yellow lists")
        self.assertContains(response, "can&#x27;t be duplicated. Create a new participation poll instead")
        self.assertNotContains(response, "(copy)")

    def test_duplicating_keeps_the_polls_own_lists(self):
        poll = self.saved_list_poll(["green", "blue"])
        page = self.instructor_post({"clone-poll": "", "saved-poll-id": poll.pk}).content.decode()
        self.assertIn('name="list-color" value="green"', page)
        self.assertIn('name="list-color" value="blue"', page)
        self.assertNotIn('name="list-color" value="red"', page)

    def test_a_list_a_running_poll_offers_cannot_be_hidden(self):
        self.run_poll(poll_type="list", answer_options=json.dumps(["Green", "Blue"]),
                      list_colors=["green", "blue"])
        self.select_course(self.instructor)
        url = reverse("course:hide_list", kwargs={"cid": self.course.pk})
        refused = self.client.post(url, {"color": "blue", "hidden": "true"})
        self.assertEqual(refused.status_code, 409)
        self.assertIn("can't be hidden while the running poll", refused.json()["error"])
        self.course.refresh_from_db()
        self.assertNotIn("blue", [c for c in ("green", "blue", "red", "yellow")
                                  if c not in self.course.shown_list_colours()])
        # A list the poll does not offer can still be hidden.
        self.assertEqual(self.client.post(url, {"color": "red", "hidden": "true"}).status_code, 200)

    def test_moving_hands_never_brings_back_a_hidden_list(self):
        poll = self.run_poll(poll_type="list", answer_options=json.dumps(["Green", "Blue"]),
                             list_colors=["green", "blue"], end_time=timezone.now())
        PollResult.objects.create(poll=poll, auth_user=self.student, answer=["Green"])
        CourseSession.objects.create(
            course=self.course, session_date=timezone.localdate(),
            start_time_pst=(timezone.localtime() - timedelta(minutes=5)).time(),
            end_time_pst=(timezone.localtime() + timedelta(hours=1)).time(),
        )
        self.course.manual_override = True
        self.course.save(update_fields=["manual_override"])
        self.hide("red", "yellow")
        response = self.instructor_post({"move-hands": poll.pk})
        self.assertEqual(response.json().get("status"), "success", response.content)
        self.course.refresh_from_db()
        self.assertEqual(self.course.shown_list_colours(), ["green", "blue"])

    def test_moving_hands_into_a_list_hidden_since_is_refused(self):
        poll = self.run_poll(poll_type="list", answer_options=json.dumps(["Green", "Blue"]),
                             list_colors=["green", "blue"], end_time=timezone.now())
        PollResult.objects.create(poll=poll, auth_user=self.student, answer=["Blue"])
        CourseSession.objects.create(
            course=self.course, session_date=timezone.localdate(),
            start_time_pst=(timezone.localtime() - timedelta(minutes=5)).time(),
            end_time_pst=(timezone.localtime() + timedelta(hours=1)).time(),
        )
        self.course.manual_override = True
        self.course.save(update_fields=["manual_override"])
        self.hide("blue")
        response = self.instructor_post({"move-hands": poll.pk})
        self.assertEqual(response.status_code, 409)
        self.assertIn("Blue is hidden now", response.json()["message"])
        student = CourseMember.objects.get(course=self.course, user=self.student)
        self.assertFalse(student.hand_up_list_2)


class PollChartDataTests(PollFixtures):
    """What the results chart (poll-chart.js) is drawn from."""

    def test_results_count_respondents_once_however_many_options_they_pick(self):
        poll = self.run_poll(answer_options=json.dumps(["A", "B", "C"]), enforce_one_answer=False)
        PollResult.objects.create(poll=poll, auth_user=self.student, answer=["A", "B"])
        PollResult.objects.create(poll=poll, auth_user=self.ta, answer=["B"])
        results = Poll.getResults(poll.pk)
        self.assertEqual(results["results"], {"A": 1, "B": 2, "C": 0})
        # A share is of the students who answered: B is 2 of 2, not 2 of 3.
        self.assertEqual(results["respondents"], 2)

    def test_a_participation_polls_results_name_its_lists(self):
        poll = self.run_poll(
            poll_type="list", answer_options=json.dumps(["Answer", "Ask"]),
            list_colors=["green", "blue"],
        )
        self.assertEqual(Poll.getResults(poll.pk)["list_colors"], ["green", "blue"])

    def test_every_results_chart_is_the_shared_one(self):
        from pathlib import Path

        templates = Path(__file__).resolve().parent / "templates"
        for name in ("view-results.html", "view-saved-polls.html"):
            page = (templates / name).read_text()
            self.assertIn("window.PollChart.render(", page, name)
            self.assertNotIn("new Chart(", page, name)


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class AnonymousPollTests(PollFixtures):
    """Anonymous answers: who took part is kept, what they chose is only counted."""

    def students(self, n):
        users = []
        for i in range(n):
            user = User.objects.create_user(f"anon-{i}", password="pw", first_name=f"A{i}")
            CourseMember.objects.create(course=self.course, user=user, role="student")
            users.append(user)
        return users

    def anonymous_poll(self, **fields):
        values = dict(dont_save_answer=True, anonymous_tally={},
                      answer_options=json.dumps(["A", "B", "C"]))
        values.update(fields)
        return self.run_poll(**values)

    def answer(self, user, poll, value):
        self.select_course(user)
        return self.client.post(reverse("home:polling_student"),
                                {"poll_id": poll.pk, "poll-answer": value})

    def test_an_answer_is_counted_and_never_stored_against_the_student(self):
        poll = self.anonymous_poll()
        response = self.answer(self.student, poll, "B")
        self.assertEqual(response.status_code, 200, response.content)
        result = PollResult.objects.get(poll=poll, auth_user=self.student)
        self.assertEqual(result.answer, [])      # took part, nothing else
        self.assertIsNone(result.time)           # not even when
        poll.refresh_from_db()
        self.assertEqual(poll.anonymous_tally, {"B": 1})

    def test_an_anonymous_answer_cannot_be_changed_or_withdrawn(self):
        poll = self.anonymous_poll()
        self.answer(self.student, poll, "B")
        again = self.answer(self.student, poll, "C")
        self.assertEqual(again.status_code, 409)
        self.select_course(self.student)
        withdraw = self.client.post(reverse("home:polling_student"), {"poll_id": poll.pk})
        self.assertEqual(withdraw.status_code, 400)
        poll.refresh_from_db()
        self.assertEqual(poll.anonymous_tally, {"B": 1})

    def test_results_are_withheld_until_three_have_answered(self):
        poll = self.anonymous_poll()
        a, b, c = self.students(3)
        self.answer(a, poll, "A")
        self.answer(b, poll, "B")
        withheld = Poll.getResults(poll.pk)
        self.assertTrue(withheld["withheld"])
        self.assertEqual(withheld["results"], {})
        self.answer(c, poll, "B")
        shown = Poll.getResults(poll.pk)
        self.assertFalse(shown["withheld"])
        self.assertEqual(shown["results"], {"A": 1, "B": 2, "C": 0})
        self.assertEqual(shown["respondents"], 3)

    def test_written_answers_have_no_names_and_students_do_not_see_them(self):
        from .models import AnonymousTextAnswer

        poll = self.anonymous_poll(poll_type="text", answer_options="[]")
        for user, text in zip(self.students(3), ["one idea", "two ideas", "three ideas"]):
            self.assertEqual(self.answer(user, poll, text).status_code, 200)
        self.assertEqual(AnonymousTextAnswer.objects.filter(poll=poll).count(), 3)
        staff_view = Poll.getResults(poll.pk)
        self.assertEqual(sorted(r["answer"] for r in staff_view["responses"]),
                         ["one idea", "three ideas", "two ideas"])
        self.assertTrue(all(set(r) == {"answer"} for r in staff_view["responses"]))
        self.assertEqual(Poll.getResults(poll.pk, user=self.student)["responses"], [])

    def test_starting_an_anonymous_poll_counts_from_nothing(self):
        self.template.dont_save_answer = True
        self.template.save(update_fields=["dont_save_answer"])
        self.select_course(self.instructor)
        self.client.post(reverse("home:polling_instructor"),
                         {"start-poll": "", "saved-poll-id": self.template.pk, "id": self.lecture.pk})
        running = Poll.objects.get(duplicate_of=self.template)
        self.assertEqual(running.anonymous_tally, {})

    def test_a_participation_poll_always_keeps_answers(self):
        self.select_course(self.instructor)
        self.client.post(reverse("home:polling_instructor"), {
            "save-poll": "", "poll-title": "Lists", "pollMode": "list",
            "options-anonymity": "true",
            "list-option": ["Green", "Blue"], "list-color": ["green", "blue"],
        })
        self.assertFalse(Poll.objects.get(title="Lists").dont_save_answer)

    def test_an_old_participation_only_poll_still_shows_no_results(self):
        poll = self.run_poll(dont_save_answer=True, anonymous_tally=None)
        self.assertIsNone(Poll.getResults(poll.pk))

    def test_the_export_lists_who_took_part_but_not_what_or_when(self):
        import csv
        import io

        poll = self.anonymous_poll()
        self.assertEqual(self.answer(self.student, poll, "B").status_code, 200)
        poll.end_time = timezone.now()
        poll.save(update_fields=["end_time"])
        self.select_course(self.instructor)
        response = self.client.get(
            f"/course/{self.course.pk}/export_poll_participation_data/?poll_id={poll.pk}"
        )
        rows = list(csv.DictReader(io.StringIO(response.content.decode())))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Student Answer"], "")
        self.assertEqual(rows[0]["Time Answered"], "")


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNELS)
class AnonymousPollStorageTests(TransactionTestCase):
    """How an anonymous answer reaches the database: never beside its student."""

    def setUp(self):
        self.student = User.objects.create_user("anon-store", password="pw")
        self.course = make_course("Anonymous storage")
        CourseMember.objects.create(course=self.course, user=self.student, role="student")
        self.lecture = Lecture.objects.create(course=self.course)
        self.poll = Poll.objects.create(
            course=self.course, lecture=self.lecture, title="Anon", answer=[],
            answer_options=json.dumps(["A", "B"]), dont_save_answer=True,
            anonymous_tally={}, poll_type="iclicker", start_time=timezone.now(),
        )
        self.client.force_login(self.student)
        session = self.client.session
        session["course_id"] = self.course.pk
        session.save()

    def test_taking_part_and_the_vote_are_separate_commits(self):
        # If both were one transaction, the database's change log would hold
        # one record joining the student to the answer. Make the vote's own
        # transaction fail: taking part must already be committed.
        from unittest.mock import patch

        real_save = Poll.save

        def failing_save(poll, *args, **kwargs):
            if kwargs.get("update_fields") == ["anonymous_tally"]:
                raise RuntimeError("vote step failed")
            return real_save(poll, *args, **kwargs)

        with patch.object(Poll, "save", failing_save):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse("home:polling_student"),
                                 {"poll_id": self.poll.pk, "poll-answer": "B"})
        self.assertTrue(PollResult.objects.filter(poll=self.poll, auth_user=self.student).exists())
        self.poll.refresh_from_db()
        self.assertEqual(self.poll.anonymous_tally, {})

    def test_error_reports_leave_out_the_answer(self):
        from unittest.mock import patch

        seen = {}

        def capture(request, *args, **kwargs):
            seen["sensitive"] = getattr(request, "sensitive_post_parameters", None)
            raise RuntimeError("stop here")

        with patch("peer_lecture.views._selected_course", side_effect=capture):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse("home:polling_student"),
                                 {"poll_id": self.poll.pk, "poll-answer": "B"})
        self.assertEqual(list(seen["sensitive"]), ["poll-answer"])


def _png_bytes(width=40, height=20):
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (20, 90, 200)).save(buffer, "PNG")
    return buffer.getvalue()


class PollScreenshotTests(PollFixtures):
    """A screenshot the instructor captures goes with the poll to students."""

    def setUp(self):
        import shutil
        import tempfile

        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)

    def upload(self, name="shot.png", content=None):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return SimpleUploadedFile(name, content or _png_bytes(), content_type="image/png")

    def save_poll(self, **extra):
        self.select_course(self.instructor)
        data = {"save-poll": "", "poll-title": "With a picture", "pollMode": "iclicker",
                "answer-option": ["A", "B"]}
        data.update(extra)
        return self.client.post(reverse("home:polling_instructor"), data)

    def test_a_saved_poll_keeps_its_screenshot(self):
        self.save_poll(**{"poll-screenshot": self.upload()})
        poll = Poll.objects.get(title="With a picture")
        self.assertTrue(poll.screenshot)
        self.assertTrue(poll.screenshot.name.startswith("poll_screenshots/"))

    def test_a_file_that_is_not_an_image_is_refused(self):
        response = self.save_poll(**{"poll-screenshot": self.upload(content=b"not an image")})
        self.assertEqual(response.status_code, 400)
        self.assertIn("not a valid image", response.json()["error"])

    def test_removing_clears_it(self):
        self.save_poll(**{"poll-screenshot": self.upload()})
        poll = Poll.objects.get(title="With a picture")
        self.save_poll(**{"saved-poll-id": poll.pk, "remove-screenshot": "1"})
        poll.refresh_from_db()
        self.assertFalse(poll.screenshot)

    def test_a_duplicate_shares_the_screenshot(self):
        self.save_poll(**{"poll-screenshot": self.upload()})
        source = Poll.objects.get(title="With a picture")
        self.save_poll(**{"poll-title": "Copy", "screenshot-from": source.pk})
        self.assertEqual(Poll.objects.get(title="Copy").screenshot.name, source.screenshot.name)

    def test_starting_a_new_poll_takes_the_screenshot_to_students(self):
        self.select_course(self.instructor)
        self.client.post(reverse("home:polling_instructor"), {
            "start-poll": "", "poll-title": "Live picture", "pollMode": "iclicker",
            "answer-option": ["A", "B"], "id": self.lecture.pk,
            "poll-screenshot": self.upload(),
        })
        running = Poll.objects.get(title="Live picture", lecture=self.lecture)
        self.assertTrue(running.screenshot)
        self.assertEqual(running.screenshot.name, running.duplicate_of.screenshot.name)
        self.select_course(self.student)
        page = self.client.get(reverse("home:polling_student") + "?start-poll=true").content.decode()
        url = reverse("home:poll_screenshot", kwargs={"poll_id": running.pk})
        # The screenshot is the question, above the choices; no written text.
        self.assertIn(url, page)
        self.assertNotIn('id="poll-html"', page)
        self.assertLess(page.index(url), page.index('class="radio-container'))
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_a_screenshot_replaces_the_written_question(self):
        self.save_poll(**{"poll-screenshot": self.upload(), "poll-data": "<p>Old words</p>"})
        poll = Poll.objects.get(title="With a picture")
        self.assertTrue(poll.screenshot)
        self.assertIsNone(poll.poll_data)

    def test_only_the_course_may_load_it(self):
        self.save_poll(**{"poll-screenshot": self.upload()})
        saved = Poll.objects.get(title="With a picture")
        url = reverse("home:poll_screenshot", kwargs={"poll_id": saved.pk})
        self.select_course(self.instructor)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("private", response["Cache-Control"])
        # A student cannot read a saved poll's screenshot before it runs.
        self.select_course(self.student)
        self.assertEqual(self.client.get(url).status_code, 403)
        # Nor can someone outside the course.
        outsider = User.objects.create_user("outsider-shot", password="pw")
        self.client.force_login(outsider)
        session = self.client.session
        session["course_id"] = self.course.pk
        session.save()
        self.assertEqual(self.client.get(url).status_code, 403)


class PastResultScreenshotTests(PollScreenshotTests):
    """A student's past results show a screenshot poll's screenshot.

    The list shows the saved poll, but its runs are copies that carry the
    times, so the saved poll never ends and its screenshot was refused.
    """

    def saved_and_url(self):
        self.save_poll(**{"poll-screenshot": self.upload()})
        saved = Poll.objects.get(title="With a picture", duplicate_of__isnull=True)
        return saved, reverse("home:poll_screenshot", kwargs={"poll_id": saved.pk})

    def run_once(self, saved):
        Poll.objects.create(
            course=self.course, lecture=self.lecture, title=saved.title, answer=[],
            answer_options=saved.answer_options, dont_save_answer=False, duplicate_of=saved,
            start_time=timezone.now() - timedelta(minutes=5), end_time=timezone.now(),
        )

    def student_gets(self, url):
        self.select_course(self.student)
        return self.client.get(url).status_code

    def test_after_it_has_run(self):
        saved, url = self.saved_and_url()
        self.run_once(saved)
        self.assertEqual(self.student_gets(url), 200)

    def test_not_before_it_has_run(self):
        _, url = self.saved_and_url()
        self.assertEqual(self.student_gets(url), 403)

    def test_not_when_hidden_from_students_or_deleted(self):
        saved, url = self.saved_and_url()
        self.run_once(saved)
        for field in ("is_visible_to_students", "archived"):
            with self.subTest(field=field):
                Poll.objects.filter(pk=saved.pk).update(
                    is_visible_to_students=field != "is_visible_to_students",
                    archived=field == "archived",
                )
                self.assertEqual(self.student_gets(url), 403)


# Only the past-results tests: the inherited ones run under
# PollScreenshotTests already.
for _name in [n for n in dir(PollScreenshotTests) if n.startswith("test_")]:
    if _name not in PastResultScreenshotTests.__dict__:
        setattr(PastResultScreenshotTests, _name, None)


class PollsPageOpensOnSavedPollsTests(PollFixtures):
    """The Polls page opens on the saved polls, not a "Start a New Poll" page."""

    def test_opening_the_page_lists_the_saved_polls(self):
        self.select_course(self.instructor)
        page = self.client.get(reverse("home:polling_instructor")).content.decode()
        self.assertIn(self.template.title, page)
        self.assertNotIn('name="enable-polling"', page)
        self.assertNotIn("<h3>Polling</h3>", page)

    def test_a_course_with_no_saved_polls_opens_the_editor(self):
        self.template.archived = True
        self.template.save(update_fields=["archived"])
        self.select_course(self.instructor)
        page = self.client.get(reverse("home:polling_instructor")).content.decode()
        self.assertIn('id="poll-editor"', page)

    def test_a_running_poll_shows_itself(self):
        self.run_poll()
        self.select_course(self.instructor)
        page = self.client.get(reverse("home:polling_instructor")).content.decode()
        # The running poll's row: its submission count and Stop ("Poll
        # running" itself is the page header's chip).
        self.assertIn('id="submission-counter"', page)
        self.assertIn('name="stop-poll"', page)
        self.assertNotIn('name="view-saved-polls"', page)


class SavedPollStartWithoutALectureTests(PollFixtures):
    """Start stays on each saved poll, greyed out until a lecture is running."""

    def page(self):
        self.select_course(self.instructor)
        return self.client.get(reverse("home:polling_instructor")).content.decode()

    def test_with_a_lecture_running_start_starts_the_poll(self):
        page = self.page()
        self.assertIn('name="start-poll"', page)
        self.assertNotIn("Start the lecture first", page)

    def test_without_a_lecture_start_is_shown_disabled_with_the_reason(self):
        self.lecture.end_time = timezone.now()
        self.lecture.save(update_fields=["end_time"])
        page = self.page()
        self.assertNotIn('name="start-poll"', page)
        self.assertRegex(
            page,
            r'<span class="poll-start-waiting"[^>]*title="Start the lecture first"[^>]*>\s*'
            r'<button type="button" class="btn" disabled',
        )

    def test_the_instructor_list_asks_to_be_reloaded_when_the_lecture_changes(self):
        self.assertIn("window.showingSavedPolls = true;", self.page())

    def test_the_student_list_is_not_reloaded(self):
        self.select_course(self.student)
        page = self.client.post(
            reverse("home:polling_student"), {"view-saved-polls": ""}
        ).content.decode()
        self.assertIn('id="view-saved-polls"', page)
        self.assertIn("window.showingSavedPolls = false;", page)


class SavedPollsMostRecentFirstTests(TestCase):
    """Saved polls, and students' past results, list the most recent first: a
    poll never run yet (newest made first), then by when each last ran."""

    def setUp(self):
        self.course = Course.objects.create(
            displayname="Recent", browsable=False, archived=False, auto_start=False,
            course_timezone="UTC",
        )
        self.lecture = Lecture.objects.create(course=self.course)

    def saved(self, title):
        return Poll.objects.create(
            course=self.course, title=title, answer=[], answer_options="[]",
            dont_save_answer=False,
        )

    def ran(self, poll, days_ago):
        Poll.objects.create(
            course=self.course, lecture=self.lecture, title=poll.title, answer=[],
            answer_options="[]", dont_save_answer=False, duplicate_of=poll,
            start_time=timezone.now() - timedelta(days=days_ago),
            end_time=timezone.now() - timedelta(days=days_ago),
        )

    def test_the_order(self):
        old = self.saved("A ran last week")
        recent = self.saved("Z ran yesterday")
        never_old = self.saved("M never run, older")
        never_new = self.saved("B never run, newest")
        self.ran(old, 7)
        self.ran(recent, 1)
        expected = [never_new.title, never_old.title, recent.title, old.title]
        for is_student in (False, True):
            with self.subTest(is_student=is_student):
                titles = [p.title for p in Poll.getSavedPolls(self.course.pk, is_student=is_student)]
                self.assertEqual(titles, expected)
