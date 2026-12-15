"""Take the screenshots shown on the About page's feature pages.

Run: DJANGO_ALLOW_INSECURE_LOCAL_DEFAULTS=1 python tests/about_screenshots.py [OUTPUT_DIR]

Requires the optional `playwright` package and its Chromium
(`python -m playwright install chromium`). Like the microphone browser test,
it builds its own temporary database, invented accounts, an ASGI server and
in-memory Channels, and never touches a deployed service or a real course.

Without OUTPUT_DIR the images are written where the About pages read them,
peer_account/static/peer_account/about/, as WebP, with manifest.json giving
each one's display size. Run it again whenever the pages it photographs
change.

Each feature's screenshots show only that feature: the course has the
classroom microphone and lecture guests switched off, and no poll running,
until the scenes that are about them.
"""

import asyncio
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from datetime import timedelta


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "peer_account" / "static" / "peer_account" / "about"
#: A modest window, photographed at twice its size: small, tight crops that
#: stay sharp on high-density screens. manifest.json records each image's
#: size in CSS pixels (half its pixel size) for the page to display it at.
VIEWPORT = {"width": 1280, "height": 820}
SCALE = 2

#: The menu's tabs, highlighted beside each feature to show where it lives.
LECTURE_TAB = "#app-nav-main a[href='/agora_dash/']"
POLLS_TAB = "#app-nav-main a[href='/polls/']"
COURSE_TAB = "#app-nav-main a[href^='/course/']"


def main():
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="agora-about-screens-") as temporary:
        directory = Path(temporary)
        (directory / "agora_about_settings.py").write_text(
            "from agora.settings import *\n"
            "CHANNEL_LAYERS = {'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}}\n"
            "MFA_ENFORCED = False\n"
            "DEBUG = True\n"
            "GUEST_SESSIONS_ENABLED = True\n"

            "SESSION_COOKIE_SECURE = False\n"
            "CSRF_COOKIE_SECURE = False\n"
            "MEDIA_ROOT = " + repr(str(directory / "media")) + "\n"
            "DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': "
            + repr(str(directory / "about.sqlite3")) + "}}\n"
        )
        (directory / "agora_about_app.py").write_text(
            "from agora.asgi import application as app\n"
            "from django.contrib.staticfiles.handlers import ASGIStaticFilesHandler\n"
            "application = ASGIStaticFilesHandler(app)\n"
        )
        environment = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(ROOT), temporary]),
            "DJANGO_SETTINGS_MODULE": "agora_about_settings",
            "DJANGO_ALLOW_INSECURE_LOCAL_DEFAULTS": "1",
            "DJANGO_DEBUG": "1",
            "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
            "DJANGO_CSRF_TRUSTED_ORIGINS": "http://localhost,http://127.0.0.1",
        }
        environment.pop("DATABASE_URL", None)
        subprocess.run(
            [sys.executable, "manage.py", "migrate", "--noinput"],
            cwd=ROOT, env=environment, stdout=subprocess.DEVNULL, check=True,
        )
        os.environ.pop("DATABASE_URL", None)
        os.environ.update(environment)
        sys.path[:0] = [str(ROOT), temporary]
        import django

        django.setup()
        world = build_world()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        log_path = ROOT / ".cache" / "about-screenshots.log"
        log_path.parent.mkdir(exist_ok=True)
        with log_path.open("w") as log:
            server = subprocess.Popen(
                [sys.executable, "-m", "daphne", "-b", "127.0.0.1", "-p", str(port),
                 "agora_about_app:application"],
                cwd=ROOT, env=environment, stdout=log, stderr=log,
            )
            try:
                for _ in range(100):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                            break
                    except OSError:
                        time.sleep(0.1)
                else:
                    raise RuntimeError(f"Local server did not start; see {log_path}")
                asyncio.run(capture(f"http://127.0.0.1:{port}", world, output))
            finally:
                server.terminate()
                server.wait(timeout=10)


def build_world():
    """An invented course mid-lecture, one with a weekly schedule, and a term
    of history to grade. Returns ids, sign-in cookies and the steps that move
    the live lecture from one scene to the next."""
    from django.conf import settings
    from django.contrib.auth.models import User
    from django.core.management import call_command
    from django.test import Client
    from django.utils import timezone

    from peer_course.base import CourseBase
    from peer_course.models import Course, CourseMember, CourseSession
    from peer_course.sessions import course_timezone
    from peer_home.models import Institution
    from peer_lecture.models import Lecture, Message, Poll, PollResult

    institution = Institution.current()
    institution.name = "Example University"
    institution.email_domain = "example.edu"
    institution.support_email = "agora-help@example.edu"
    institution.default_timezone = "America/Vancouver"
    institution.save()

    teacher = User.objects.create_user("demo-instructor", first_name="Dana", last_name="Lee")
    names = [
        ("Avery", "Chen"), ("Bo", "Nakamura"), ("Cass", "Oyelaran"), ("Devi", "Raman"),
        ("Emre", "Aydin"), ("Fen", "Zhao"), ("Gio", "Ferrara"), ("Hana", "Kobayashi"),
        ("Ines", "Moreau"), ("Jae", "Park"), ("Kira", "Volkov"), ("Luca", "Rossi"),
    ]
    students = [
        User.objects.create_user(f"student-{first.lower()}", first_name=first, last_name=last)
        for first, last in names
    ]

    # --- the live lecture -------------------------------------------------
    course = CourseBase.create(teacher, "PHIL 220: Ethics and Technology", True)
    Course.objects.filter(pk=course.pk).update(
        lecture_guests=False, classroom_microphone=False, manual_override=True,
        manually_started=True,
    )
    course.refresh_from_db()
    instructor_member = CourseMember.objects.create(
        course=course, user=teacher, role="instructor", active=True,
    )
    members = [
        CourseMember.objects.create(course=course, user=user, role="student", active=True)
        for user in students
    ]
    now = timezone.localtime(timezone.now(), course_timezone(course))
    session = CourseSession.objects.create(
        course=course, is_template=False, session_date=now.date(),
        start_time_pst=(now - timedelta(minutes=20)).time().replace(tzinfo=None),
        end_time_pst=(now + timedelta(minutes=60)).time().replace(tzinfo=None),
    )
    lecture = Lecture.objects.create(course=course, session=session)

    for index, text, reply in [
        (4, "Could you go over the trolley problem example again?", "Yes, right after this slide."),
        (8, "Is the reading for Thursday chapter 4 or 5?", None),
        (10, "The link in the slides points to last year's reading.", "Thanks, fixed now."),
    ]:
        Message.objects.create(lecture=lecture, auth_user=students[index], message=text,
                               reply_message=reply)

    template = Poll.objects.create(
        course=course, title="Is it ever right to break a promise?",
        poll_data="<p>Is it ever right to break a promise?</p>",
        answer=[], answer_options=json.dumps(["Never", "Rarely", "Sometimes", "Often"]),
        dont_save_answer=False, poll_type="iclicker", is_visible_to_students=True,
    )
    Poll.objects.create(
        course=course, title="Which reading was most convincing?",
        poll_data="<p>Which reading was most convincing?</p>",
        answer=[], answer_options=json.dumps(["Kant", "Mill", "Aristotle"]),
        dont_save_answer=True, poll_type="iclicker", is_visible_to_students=True,
    )
    Poll.objects.create(
        course=course, title="How confident are you with today's reading?",
        poll_data="<p>How confident are you with today's reading?</p>",
        answer=[], answer_options=json.dumps(["Strongly disagree", "Disagree", "Neutral", "Agree", "Strongly agree"]),
        dont_save_answer=False, poll_type="standard", is_visible_to_students=True,
    )

    # --- a course with a weekly schedule ----------------------------------
    scheduled = CourseBase.create(teacher, "BIOL 110: Cell Biology", True)
    Course.objects.filter(pk=scheduled.pk).update(auto_start=True)
    CourseMember.objects.create(course=scheduled, user=teacher, role="instructor", active=True)
    CourseMember.objects.create(course=scheduled, user=students[0], role="student", active=True)
    # Two weekdays that are not today, so no lecture opens while photographing.
    days = [day for day in ("tue", "thu", "mon", "wed", "fri")
            if day != ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[now.weekday()]][:2]
    first_day = now.date().replace(day=1)
    # The lectures the pattern gives the next few weeks, as the settings page
    # creates them when the pattern is saved.
    weekday_numbers = [("mon", "tue", "wed", "thu", "fri").index(day) for day in days]
    upcoming = now.date() + timedelta(days=1)
    made = 0
    while made < 6:
        if upcoming.weekday() in weekday_numbers:
            CourseSession.objects.create(
                course=scheduled, is_template=False, session_date=upcoming,
                start_time_pst=now.replace(hour=13, minute=0, second=0, microsecond=0).time().replace(tzinfo=None),
                end_time_pst=now.replace(hour=14, minute=20, second=0, microsecond=0).time().replace(tzinfo=None),
            )
            made += 1
        upcoming += timedelta(days=1)
    CourseSession.objects.create(
        course=scheduled, is_template=True, active_days=days,
        start_time_pst=now.replace(hour=13, minute=0, second=0, microsecond=0).time().replace(tzinfo=None),
        end_time_pst=now.replace(hour=14, minute=20, second=0, microsecond=0).time().replace(tzinfo=None),
        session_date=first_day,
        session_end_date=first_day + timedelta(days=62),
    )

    # --- a term of invented participation to grade -------------------------
    call_command("make_participation_demo", instructor=teacher.username, stdout=io.StringIO())
    history, other = Course.objects.filter(displayname__startswith="DEMO ").order_by("id")[:2]
    Course.objects.filter(pk=history.pk).update(displayname="HIST 105: World History")
    Course.objects.filter(pk=other.pk).update(displayname="ECON 210: Microeconomics")
    graded_student = CourseMember.objects.filter(course=history, role="student").order_by("id")[3].user
    User.objects.filter(pk=graded_student.pk).update(is_active=True)

    # Everyone has accepted the terms, so no first-visit prompt covers a page
    # (where Agora records acceptance; otherwise a first name is enough).
    from peer_account.models import Profile

    if any(field.name == "terms_accepted_at" for field in Profile._meta.get_fields()):
        Profile.objects.update(terms_accepted_at=timezone.now())

    # --- scenes ----------------------------------------------------------
    flags = ("hand_up", "hand_up_list_2", "hand_up_list_3", "hand_up_list_4")

    def open_lists(*fields):
        CourseMember.objects.filter(pk=instructor_member.pk).update(
            **{flag: flag in fields for flag in flags}
        )

    def raise_hands():
        raised = [(0, "hand_up"), (3, "hand_up"), (5, "hand_up"), (1, "hand_up_list_2"),
                  (7, "hand_up_list_2"), (2, "hand_up_list_3"), (9, "hand_up_list_4")]
        for offset, (index, flag) in enumerate(raised):
            member = CourseMember.objects.get(pk=members[index].pk)
            setattr(member, flag, True)
            member.time_spoken = timezone.now() - timedelta(seconds=90 - offset * 10)
            member.save()

    def start_poll():
        running = Poll.objects.create(
            course=course, lecture=lecture, duplicate_of=template, title=template.title,
            poll_data=template.poll_data, answer=[], answer_options=template.answer_options,
            dont_save_answer=False, poll_type="iclicker", start_time=timezone.now(),
        )
        for user, answer in zip(students[1:10], ["Sometimes", "Rarely", "Sometimes", "Never",
                                                  "Sometimes", "Often", "Rarely", "Sometimes",
                                                  "Sometimes"]):
            PollResult.objects.create(poll=running, auth_user=user, answer=[answer])

    def stop_poll():
        Poll.objects.filter(lecture=lecture, end_time__isnull=True).update(end_time=timezone.now())

    kinds = {
        "multiple": dict(
            title="Which reading was most convincing?", poll_type="iclicker",
            options=["Kant", "Mill", "Aristotle"],
            answers=["Mill", "Kant", "Mill", "Aristotle", "Mill", "Kant", "Mill"],
        ),
        "likert": dict(
            title="The reading made a convincing case.", poll_type="standard",
            options=["Strongly disagree", "Disagree", "Neutral", "Agree", "Strongly agree"],
            answers=["Agree", "Neutral", "Agree", "Strongly agree", "Disagree", "Agree", "Agree"],
        ),
        "numerical": dict(
            title="How confident are you with today's material? (1 = not at all)",
            poll_type="numerical", options=["1", "2", "3", "4", "5"],
            answers=["4", "3", "4", "5", "2", "4", "3"],
        ),
        "participation": dict(
            title="What would you like to say next?", poll_type="list",
            options=["Green", "Blue", "Red", "Yellow"],
            answers=["Green", "Red", "Blue", "Green", "Yellow", "Red", "Green"],
            list_colors=["green", "blue", "red", "yellow"],
        ),
        "text": dict(
            title="In one sentence: when is breaking a promise justified?", poll_type="text",
            options=[],
            answers=["When keeping it would seriously harm someone.",
                     "Only if everyone affected would agree to it.",
                     "When the promise was made under pressure.",
                     "Almost never; trust matters more than the outcome.",
                     "When circumstances change in a way nobody could foresee."],
        ),
    }

    def run_poll(kind):
        stop_poll()
        spec = kinds[kind]
        running = Poll.objects.create(
            course=course, lecture=lecture, title=spec["title"],
            poll_data=f"<p>{spec['title']}</p>", answer=[],
            answer_options=json.dumps(spec["options"]), dont_save_answer=False,
            poll_type=spec["poll_type"], start_time=timezone.now(),
            list_colors=spec.get("list_colors"), min_word_count=3, max_word_count=30,
        )
        for user, answer in zip(students[1:], spec["answers"]):
            PollResult.objects.create(poll=running, auth_user=user, answer=[answer])

    def microphone_on():
        Course.objects.filter(pk=course.pk).update(classroom_microphone=True)

    def choose_for_microphone():
        from peer_lecture.microphone import select_microphone_student

        select_microphone_student(course.pk, CourseMember.objects.get(pk=members[0].pk), lecture)

    def cookie(user, course_id):
        client = Client()
        client.force_login(user)
        browser_session = client.session
        browser_session["course_id"] = course_id
        browser_session.save()
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    return {
        "course": course.pk,
        "scheduled": scheduled.pk,
        "history": history.pk,
        "graded_student_id": graded_student.pk,
        "avery_member": members[0].pk,
        "cookies": {
            "teacher": cookie(teacher, course.pk),
            "teacher_scheduled": cookie(teacher, scheduled.pk),
            "teacher_history": cookie(teacher, history.pk),
            "student": cookie(students[0], course.pk),
            "student_scheduled": cookie(students[0], scheduled.pk),
            "student_new": cookie(students[6], course.pk),
            "student_replied": cookie(students[4], course.pk),
            "graded_student": cookie(User.objects.get(pk=graded_student.pk), history.pk),
        },
        "scene": {
            "open_lists": open_lists,
            "raise_hands": raise_hands,
            "start_poll": start_poll,
            "stop_poll": stop_poll,
            "run_poll": run_poll,
            "microphone_on": microphone_on,
            "choose_for_microphone": choose_for_microphone,
        },
    }


async def capture(base, world, output):
    from PIL import Image
    from playwright.async_api import async_playwright

    course, history, scheduled = world["course"], world["history"], world["scheduled"]
    scene = world["scene"]
    sizes = {}

    async def run(step, *args):
        # The ORM may not be used on the event loop's thread.
        await asyncio.to_thread(step, *args)

    async with async_playwright() as playwright:
        chromium = await playwright.chromium.launch(headless=True)
        pages = {}

        async def open_page(who, path, variant="light"):
            """``who``'s browser at ``path``; one browser per person and
            variant (light, dark, or a phone), kept between scenes."""
            key = (who, variant)
            if key not in pages:
                options = {"device_scale_factor": SCALE, "color_scheme": "light",
                           "viewport": VIEWPORT}
                if variant == "dark":
                    options["color_scheme"] = "dark"
                if variant == "full":
                    # A typical laptop window, photographed whole.
                    options["viewport"] = {"width": 1440, "height": 900}
                if variant == "phone":
                    options.update(viewport={"width": 390, "height": 760}, is_mobile=True,
                                   has_touch=True)
                context = await chromium.new_context(**options)
                await context.add_cookies([
                    {"name": "sessionid", "value": world["cookies"][who], "url": base},
                ])
                pages[key] = await context.new_page()
            page = pages[key]
            await page.goto(base + path)
            await page.wait_for_timeout(1500)
            # A sticky bar would be photographed over the middle of a crop
            # taken below the window's fold.
            await page.add_style_tag(content=(
                ".app-topbar, .settings-nav, .settings-actions "
                "{ position: static !important; }"
            ))
            return page

        async def page_box(locator):
            return await locator.evaluate("""el => {
                const r = el.getBoundingClientRect();
                return {x: r.left + window.scrollX, y: r.top + window.scrollY,
                        width: r.width, height: r.height};
            }""")

        failures = []

        async def shot(name, page, selector, padding=10, max_height=None):
            """A tight crop around one element, at most ``max_height`` tall.

            A selector that finds nothing is reported at the end, with the
            whole page saved beside it, rather than stopping the run."""
            try:
                await page.locator(selector).first.wait_for(state="visible", timeout=5000)
            except Exception:
                failures.append(name)
                await page.screenshot(path=str(output / f"failed-{name}.png"), full_page=True)
                print("FAILED", name, selector)
                return
            box = await page_box(page.locator(selector).first)
            height = box["height"] + 2 * padding
            if max_height:
                height = min(height, max_height)
            clip = {"x": max(box["x"] - padding, 0), "y": max(box["y"] - padding, 0),
                    "width": box["width"] + 2 * padding, "height": height}
            png = await page.screenshot(clip=clip, full_page=True)
            image = Image.open(io.BytesIO(png)).convert("RGB")
            image.save(output / f"{name}.webp", "WEBP", quality=90, method=6)
            sizes[f"{name}.webp"] = [round(image.width / SCALE), round(image.height / SCALE)]
            print("captured", name, sizes[f"{name}.webp"])

        async def window(name, page):
            png = await page.screenshot()
            image = Image.open(io.BytesIO(png)).convert("RGB")
            image.save(output / f"{name}.webp", "WEBP", quality=90, method=6)
            sizes[f"{name}.webp"] = [round(image.width / SCALE), round(image.height / SCALE)]
            print("captured", name, sizes[f"{name}.webp"])

        async def highlighted(name, page, selectors, scroll_to=None):
            """The whole window, with the parts the feature page explains picked
            out: everything else dimmed, each part outlined."""
            from PIL import ImageDraw

            if scroll_to:
                await page.locator(scroll_to).first.evaluate(
                    "el => el.scrollIntoView({block: 'start'})")
                await page.evaluate("() => window.scrollBy(0, -16)")
                await page.wait_for_timeout(400)
            async def box_of(selector):
                return await page.locator(selector).first.evaluate("""el => {
                    const r = el.getBoundingClientRect();
                    return [r.left, r.top, r.right, r.bottom];
                }""")

            # Each entry is a selector, or a group of them drawn as one box.
            boxes = []
            for entry in selectors:
                group = [entry] if isinstance(entry, str) else list(entry)
                parts = [await box_of(selector) for selector in group]
                boxes.append([min(b[0] for b in parts), min(b[1] for b in parts),
                              max(b[2] for b in parts), max(b[3] for b in parts)])
            png = await page.screenshot()
            image = Image.open(io.BytesIO(png)).convert("RGB")
            dim = Image.blend(image, Image.new("RGB", image.size, (15, 23, 42)), 0.55)
            pad = 8
            rects = []
            for left, top, right, bottom in boxes:
                rect = [max(0, (left - pad) * SCALE), max(0, (top - pad) * SCALE),
                        min(image.width, (right + pad) * SCALE),
                        min(image.height, (bottom + pad) * SCALE)]
                rect = [round(v) for v in rect]
                if rect[2] - rect[0] < 4 or rect[3] - rect[1] < 4:
                    continue  # outside the window
                dim.paste(image.crop(rect), rect[:2])
                rects.append(rect)
            draw = ImageDraw.Draw(dim)
            for rect in rects:
                draw.rounded_rectangle(rect, radius=12 * SCALE, outline=(245, 158, 11),
                                       width=3 * SCALE)
            dim.save(output / f"{name}.webp", "WEBP", quality=88, method=6)
            sizes[f"{name}.webp"] = [round(dim.width / SCALE), round(dim.height / SCALE)]
            print("captured", name, sizes[f"{name}.webp"])

        # ======== A user-friendly interface =======================================
        courses = await open_page("student", "/course/list/")
        await shot("ui-course-list", courses, "main .row", padding=0, max_height=225)
        teacher = await open_page("teacher", f"/course/{course}/")
        await shot("ui-sidebar", teacher, "aside.app-sidebar .offcanvas-body", padding=0, max_height=300)
        await shot("ui-theme-switch", teacher, ".theme-switch", padding=8)
        overview = await open_page("teacher_history", f"/course/{history}/")
        await shot("ui-course-tab", overview, "main", padding=0, max_height=470)
        teacher = await open_page("teacher", "/agora_dash/")
        await shot("ui-lecture-tab", teacher, "main", padding=0, max_height=515)
        polls = await open_page("teacher", "/polls/")
        await shot("ui-polls-tab", polls, "main", padding=0, max_height=215)
        phone = await open_page("student", "/agora_dash/", "phone")
        await window("ui-phone", phone)
        await phone.locator(".app-topbar [data-bs-toggle='offcanvas']").click()
        await phone.wait_for_timeout(800)
        await window("ui-phone-menu", phone)
        dark = await open_page("student", "/agora_dash/", "dark")
        await shot("ui-dark", dark, "main", padding=0, max_height=520)

        # ======== Multi-colour hand lists ========================================
        # The lecture has just started: every list is closed.
        teacher = await open_page("teacher", "/agora_dash/")
        await shot("lists-closed", teacher, "#list-row")
        student = await open_page("student", "/agora_dash/")
        await shot("lists-student-closed", student, "#color-buttons")

        # The instructor opens two of the lists.
        await run(scene["open_lists"], "hand_up", "hand_up_list_2")
        teacher = await open_page("teacher", "/agora_dash/")
        await shot("lists-open", teacher, "#list-row")
        student = await open_page("student", "/agora_dash/")
        await shot("lists-student-open", student, "#color-buttons")

        # All four open, and students raise their hands.
        await run(scene["open_lists"], "hand_up", "hand_up_list_2", "hand_up_list_3", "hand_up_list_4")
        await run(scene["raise_hands"])
        student = await open_page("student", "/agora_dash/")
        await shot("lists-student-raised", student, "#color-buttons")
        # The whole window each side sees mid-lecture, for the layout's overview.
        full = await open_page("teacher", "/agora_dash/", "full")
        await window("ui-full-instructor", full)
        full = await open_page("student", "/agora_dash/", "full")
        await window("ui-full-student", full)
        # Where each feature lives on the instructor's lecture screen.
        full = await open_page("teacher", "/agora_dash/", "full")
        await highlighted("overview-hand-lists", full,
                          [LECTURE_TAB, "#hand-controls", ".lecture-panel--hands",
                           "div.lecture-panel:has(h3:has-text('Already spoken'))"])
        await highlighted("overview-message-board", full,
                          [LECTURE_TAB, ".lecture-panel--messages"])
        teacher = await open_page("teacher", "/agora_dash/")
        await shot("lists-hands-up", teacher, ".lecture-panel--hands", max_height=520)

        # The instructor calls on Avery, whose page is open.
        await teacher.locator(".lecture-panel--hands tr:has-text('Avery Chen') button").first.click()
        await teacher.wait_for_timeout(2000)
        await shot("lists-called", teacher, "#list-row")
        await shot("lists-student-picked", student, "#student-chosen-popup", padding=0)
        await shot("lists-spoken", teacher, "div.lecture-panel:has(h3:has-text('Already spoken'))",
                   max_height=190)

        # ======== Message board ==================================================
        newcomer = await open_page("student_new", "/agora_dash/")
        await newcomer.frame_locator("#message-student").locator("input[type=text], textarea").first.fill(
            "Will today's slides be posted?"
        )
        await shot("messages-student-write", newcomer, ".lecture-panel--messages")
        teacher = await open_page("teacher", "/agora_dash/")
        await shot("messages-instructor", teacher, ".lecture-panel--messages", max_height=560)
        replied = await open_page("student_replied", "/agora_dash/")
        await shot("messages-student-reply", replied, ".lecture-panel--messages", max_height=360)

        # ======== Polls ===========================================================
        polls = await open_page("teacher", "/polls/")
        frame = polls.frame_locator("#polling-instructor")
        await frame.get_by_role("button", name="Create a New Poll").click()
        await polls.wait_for_timeout(2000)
        await shot("polls-create", polls, "#polling-instructor", padding=0, max_height=800)
        await frame.get_by_role("button", name="Saved Polls").click()
        await polls.wait_for_timeout(2000)
        await shot("polls-saved", polls, "#polling-instructor", padding=0, max_height=420)

        await run(scene["start_poll"])
        student = await open_page("student", "/agora_dash/")
        await student.locator("#poll-inline-iframe").content_frame.get_by_text("Sometimes", exact=True).first.click()
        await student.wait_for_timeout(500)
        await shot("polls-student-answer", student, "#poll-inline-container", padding=0)
        # For the sign-in page: a student's lecture page with a poll running,
        # the poll above the hand-raise buttons and the message board, where
        # this student's question has the instructor's reply. Cut off below
        # the buttons.
        replied = await open_page("student_replied", "/agora_dash/")
        await shot("home-student", replied, "main", padding=0, max_height=625)
        polls = await open_page("teacher", "/polls/")
        await shot("polls-results", polls, "#polling-instructor", padding=0, max_height=480)
        # For the sign-in page: the instructor's side of the same poll.
        await shot("home-instructor-poll", polls, "main", padding=0, max_height=560)
        full = await open_page("teacher", "/polls/", "full")
        await highlighted("overview-polls", full,
                          [POLLS_TAB, "#polling-instructor"])
        await run(scene["stop_poll"])
        # Once a poll stops, students find its results on their Polls page.
        polls_student = await open_page("student", "/polls/")
        await polls_student.frame_locator("#polling-student").get_by_text(
            "View Past Poll Results").click()
        await polls_student.wait_for_timeout(2000)
        await shot("polls-student-results", polls_student, "#polling-student", padding=0,
                   max_height=460)

        # Each kind of poll: what students answer, and for some, the results.
        for kind in ("multiple", "likert", "numerical", "participation", "text"):
            await run(scene["run_poll"], kind)
            student = await open_page("student", "/agora_dash/")
            await student.wait_for_timeout(500)
            await shot(f"polls-kind-{kind}", student, "#poll-inline-container", padding=0)
            if kind == "text":
                polls = await open_page("teacher", "/polls/")
                await shot("polls-kind-text-results", polls, "#polling-instructor",
                           padding=0, max_height=520)
            if kind == "participation":
                # Moving hands is offered once the poll has stopped.
                polls = await open_page("teacher", "/polls/")
                frame = polls.frame_locator("#polling-instructor")
                polls.once("dialog", lambda dialog: asyncio.ensure_future(dialog.accept()))
                await frame.get_by_role("button", name="Stop Poll").click()
                await polls.wait_for_timeout(2500)
                await shot("polls-kind-participation-results", polls, "#polling-instructor",
                           padding=0, max_height=400)
        await run(scene["stop_poll"])

        # ======== Scheduling ======================================================
        settings_page = await open_page("teacher_scheduled", f"/course/{scheduled}/edit/")
        await settings_page.locator("summary:has-text('Change when lectures repeat')").click()
        await settings_page.wait_for_timeout(500)
        await shot("schedule-pattern", settings_page, ".pattern-editor__row")
        await shot("schedule-calendar", settings_page, ".lecture-calendar", max_height=330)
        await shot("schedule-auto-start", settings_page, ".settings-field:has(#id_auto_start)")
        full = await open_page("teacher_scheduled", f"/course/{scheduled}/edit/", "full")
        await full.evaluate("""() => {
            // Jump, not glide: a smooth scroll would be photographed half done.
            document.documentElement.style.scrollBehavior = 'auto';
            const top = document.getElementById('weekly-schedule').getBoundingClientRect().top;
            window.scrollTo({top: window.scrollY + top - 24, behavior: 'instant'});
        }""")
        await full.wait_for_timeout(800)
        await highlighted("overview-session-management", full,
                          [COURSE_TAB, ("#weekly-schedule", ".lecture-calendar")])
        lecture_page = await open_page("teacher_scheduled", "/agora_dash/")
        await shot("schedule-start-button", lecture_page, "#agora-header-with-btn")
        home = await open_page("student_scheduled", f"/course/{scheduled}/")
        await shot("schedule-student-home", home, "header#agora-header-with-btn")
        lectures = await open_page("teacher_history", f"/course/{history}/lectures/")
        await shot("schedule-lectures", lectures, "main table", max_height=330)

        # ======== Participation scoring ===========================================
        grading = await open_page("teacher_history", f"/course/{history}/edit/")
        await shot("scoring-preset", grading, "div.mb-3.row:has(select[name='scheme-preset'])")
        await shot("scoring-summary", grading, ".grade-summary")
        mine = await open_page("graded_student", f"/course/{history}/")
        await shot("scoring-student-summary",
                   mine, "xpath=//*[contains(@class,'panel')][.//*[normalize-space(text())='Your participation']]")
        record = await open_page("graded_student", f"/course/{history}/{world['graded_student_id']}/")
        await shot("scoring-student-chart", record,
                   "xpath=//*[normalize-space(text())='Hand raises counted, lecture by lecture']/../..")
        overview = await open_page("teacher_history", f"/course/{history}/")
        full = await open_page("teacher_history", f"/course/{history}/", "full")
        await highlighted("overview-participation-scoring", full, [
            COURSE_TAB,
            "xpath=//*[normalize-space(text())='Participation']/ancestor::*[contains(@class,'panel') or contains(@class,'stat')][1]",
            "a:has-text('Participation grading')",
            "a:has-text('Participation data')",
        ])
        await shot("scoring-course", overview,
                   "xpath=//*[normalize-space(text())='Participation']/ancestor::*[contains(@class,'panel') or contains(@class,'stat')][1]")
        export = await open_page("teacher_history", "/agora_dash/")
        await export.evaluate(
            "() => bootstrap.Modal.getOrCreateInstance(document.getElementById('emailTempCSvModal')).show()"
        )
        await export.wait_for_timeout(1000)
        await shot("scoring-export", export, "#emailTempCSvModal .modal-content", padding=0)

        # ======== Classroom microphone ============================================
        await run(scene["microphone_on"])
        mic_settings = await open_page("teacher", f"/course/{course}/edit/")
        await shot("microphone-setting", mic_settings, ".settings-field:has(#id_classroom_microphone)")
        sound = await open_page("teacher", f"/sound/{course}/")
        await shot("microphone-sound-page", sound, "[data-classroom-microphone]")
        await run(scene["choose_for_microphone"])
        teacher = await open_page("teacher", "/agora_dash/")
        await shot("microphone-instructor", teacher, "[data-classroom-microphone]")
        student = await open_page("student", "/agora_dash/")
        await shot("microphone-student", student, "[data-classroom-microphone]")
        full = await open_page("teacher", "/agora_dash/", "full")
        await highlighted("overview-classroom-microphone", full,
                          [LECTURE_TAB, "[data-classroom-microphone]"])

        await chromium.close()
    if failures:
        raise SystemExit(f"Not captured: {', '.join(failures)}")
    (output / "manifest.json").write_text(json.dumps(sizes, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
