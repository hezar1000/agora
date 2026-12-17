import logging

logger = logging.getLogger(__name__)
import datetime
from datetime import datetime, date, time, timedelta
import csv
import pytz
from io import StringIO
import json 
import pandas as pd
import io
import threading

from django.shortcuts import (
    get_object_or_404,
    HttpResponseRedirect,
    HttpResponse,
    reverse,
    render as djangoRender,
)
from django.contrib import messages
from django.conf import settings
from django.urls import reverse
from django.template.loader import render_to_string
from django.core.mail import EmailMessage
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import JsonResponse, HttpResponseBadRequest
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.contrib.messages import get_messages
from django.http import JsonResponse, HttpResponseNotAllowed, HttpResponse
from django.db import models

from django.utils import timezone
from django.utils.timezone import now, make_aware
from peer_home.wrappers import render
from django.views.decorators.http import require_POST
from peer_account.models import Profile
from peer_lecture.models import Lecture, Poll, PollResult, Message
from peer_lecture.microphone import disable_classroom_microphone
from .participation import course_session_participation_grades
from . import selection_policy
from .models import Course, CourseMember, CourseParticipation, CourseSession, HandRaise
from . import course_home
from . import participation_forms
from . import lecture_calendar
from . import sandbox_guard
from . import participation_export
from . import participation_standing
from . import participation_summary
from . import participation_presets
from .participation_forms import (
    MeasureRubricFormSet,
    ParticipationSchemeForm,
)
from .forms import (
    CourseForm,
    CourseSessionForm,
    CourseSessionFormSet,
    LectureFormSet,
)
from .decorators import chosen_course_required
from peer_home.views import HomeViews
from .base import CourseBase, CoursePermissions
from itertools import groupby
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync

eventLogger = logging.getLogger("agora.events")

#: The roles an instructor may give when adding someone to a course by hand.
ADDABLE_ROLES = ("instructor", "ta", "student")


def _safe_csv_cell(value):
    """Prevent spreadsheet programs from evaluating exported user text as formulas."""
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


class _FormulaSafeCSVWriter:
    def __init__(self, target):
        self._writer = csv.writer(target)

    def writerow(self, row):
        return self._writer.writerow([_safe_csv_cell(value) for value in row])

    def writerows(self, rows):
        return self._writer.writerows(
            [_safe_csv_cell(value) for value in row] for row in rows
        )


def _csv_writer(target):
    return _FormulaSafeCSVWriter(target)


def _deliver_later(message, **log_extra):
    """Send an email on a background thread.

    Building the export needs the database and happens in the request; only
    the hand-off to the mail server, which can take many seconds or time out,
    is moved off it. A failure is logged, since no page is waiting to hear it.
    """
    def send():
        try:
            message.send()
        except Exception:
            eventLogger.exception("Participation export delivery failed", extra=log_extra)

    threading.Thread(target=send, name="agora-export-email", daemon=True).start()


def _broadcast_list_config(course, color_config, sender_pk):
    """A list was shown, hidden or renamed: tell the open lecture pages, which
    read the lists' names and visibility only when they load. The message
    carries the new setup, so no page has to ask for it."""
    colours = Course.QUEUE_COLOURS.values()
    value = {key: color_config[key] for colour in colours
             for key in (colour, f"hidden_{colour}") if key in color_config}
    HomeViews._broadcast(course.id, "list-config", sender_pk, value=value)


class CourseViews:
    @staticmethod
    @login_required
    @require_POST
    def create(request):
        # A guest joined a demonstration class with a six-digit code and a
        # name. OPEN_COURSE_CREATION is on so that a new instructor is not
        # deadlocked out of their first course, which would otherwise let a
        # guest make a real one.
        if sandbox_guard.is_guest(request.user):
            return HttpResponse(sandbox_guard.REFUSAL, status=403)
        can_create = (
            request.user.is_superuser
            or CourseBase.is_instructor_some_course(request.user)
            or settings.OPEN_COURSE_CREATION
        )
        if not can_create:
            return HttpResponse("Course creation requires an instructor invitation.", status=403)
        cname = request.POST.get("cname")

        browsable = False
        archived = False

        if Course._default_manager.filter(displayname=cname).exists():
            messages.error(
                request,
                "Cannot create course with name %s because there is already a course with this name." % cname,
            )
            return HttpResponseRedirect("/course/list/")

        c = CourseBase.create(
            request.user,
            cname,
            browsable=browsable,
            archived=archived,
        )
        if c is not None:
            messages.success(request, "Successfully created the course %s" % cname)
            messages.warning(request, "A course is NOT browsable when created.")

            CourseBase._enroll(request.user, c, "instructor")
            return HttpResponseRedirect("/course/list/")
        else:
            messages.error(request, "Error occurred creating the course %s" % cname)
            return HttpResponseRedirect("/course/list/")
    



    @staticmethod
    @login_required
    def list(request):
        "View the list of courses that I am associated with"

        render_dict = dict()

        cid = request.session.get("course_id", None)
        if cid is not None:
            course = Course._default_manager.filter(pk=cid).first()
            has_active_membership = (
                course is not None
                and (
                    request.user.is_superuser
                    or request.user.memberships.filter(
                        course=course, active=True
                    ).exists()
                )
            )
            if has_active_membership:
                render_dict["course"] = course
            else:
                # A course can be deleted or a membership can be revoked while
                # the browser still holds the old selection. Treat that
                # selection as expired instead of raising a 404/500 from this
                # recovery page or from the shared template wrapper.
                request.session.pop("course_id", None)
                request.session.pop("course_role", None)

        render_dict["courses"] = Course._default_manager.all().order_by("displayname")
        render_dict["messages"] = get_messages(request)

        courses_as_student = request.user.memberships.filter(role="student", active=True)
        courses_as_ta = request.user.memberships.filter(role="ta", active=True)
        courses_as_instructor = request.user.memberships.filter(
            role="instructor", active=True
        )

        render_dict["courses_as_student"] = courses_as_student
        render_dict["courses_as_ta"] = courses_as_ta
        render_dict["courses_as_instructor"] = courses_as_instructor
        render_dict["has_visible_course"] = (
            (request.user.is_superuser and Course._default_manager.exists())
            or courses_as_student.exists()
            or courses_as_ta.exists()
            or courses_as_instructor.exists()
        )

        render_dict["next"] = request.GET.get("next", "")

        # The welcome prompt: the terms until this person has accepted them,
        # with a name box only when the account has no first name. Accounts
        # made for a demonstration class or a lecture's guests are left out,
        # as they were when the prompt keyed on the name: they always have one.
        profile, _ = Profile.objects.get_or_create(user=request.user)
        render_dict["needs_terms"] = (
            profile.terms_accepted_at is None
            and not sandbox_guard.is_guest(request.user)
        )
        # Someone signing in for the first time is pointed at the About
        # page: beside the terms prompt, and for the rest of that visit once
        # they have accepted (update_name sets the flag). From their next
        # sign-in it is gone.
        render_dict["welcome_to_agora"] = (
            render_dict["needs_terms"] or request.session.get("welcome_to_agora", False)
        )
        render_dict["needs_name"] = (
            getattr(settings, "ASK_FOR_NAME", False)
            and not (request.user.first_name or "").strip()
        )

        return render(request, "course-list.html", render_dict)

    @staticmethod
    def _participation_forms(course, data=None):
        """The scheme forms, creating a scheme for a course that has none.

        A course without a scheme keeps the behaviour it had before schemes
        existed, so one is only created when an instructor first opens these
        settings -- seeded from the rubric the course already grades by, so
        opening the page changes nothing on its own.
        """
        scheme = getattr(course, "participation_scheme", None)
        if scheme is None:
            scheme = participation_presets.apply_preset(
                course, participation_presets.suggest_preset(course)
            )
            course.refresh_from_db()
        rubrics = scheme.rubrics.order_by("measure")
        return (
            ParticipationSchemeForm(data, instance=scheme, prefix="scheme"),
            MeasureRubricFormSet(data, queryset=rubrics, prefix="rubrics"),
        )

    @staticmethod
    @login_required
    def edit(request, cid):
        course = Course._default_manager.get(id=cid)
        CoursePermissions.require_instructor(request.user, cid)

        render_dict = {}
        # The weekly pattern and the lectures it produced are different things
        # and were previously edited through one formset that only ever showed
        # the pattern. An instructor could describe "Tuesdays at ten" but say
        # nothing about last Tuesday, which is where a name and an exclusion
        # from participation belong.
        templates = course.sessions.filter(is_template=True)
        # Chronological. Newest-first made sense while this listed only
        # lectures that had already run; a term entered in advance reads as a
        # term, from the first lecture to the last.
        lectures = course.sessions.filter(is_template=False).order_by(
            "session_date", "start_time_pst"
        )

        if request.method == "POST":
            formCourse = CourseForm(request.POST, instance=course)
            session_formset = CourseSessionFormSet(
                request.POST, instance=course, queryset=templates
            )
            lecture_formset = LectureFormSet(
                request.POST, queryset=lectures, prefix="lectures"
            )
            scheme_form, rubric_formset = CourseViews._participation_forms(
                course, request.POST
            )
            chosen_preset = request.POST.get("scheme-preset", "")
            if chosen_preset and chosen_preset != participation_forms.KEEP:
                # A starting point replaces the curves wholesale, so the values
                # posted alongside it describe the scheme being replaced and
                # would be written back over the preset that was just applied.
                participation_presets.apply_preset(course, chosen_preset)
                messages.success(
                    request,
                    "Applied "
                    f"{participation_presets.PRESETS[chosen_preset]['label']}.",
                )
                return HttpResponseRedirect(
                    reverse("course:edit", kwargs={"cid": course.id})
                )
            if (
                formCourse.is_valid()
                and session_formset.is_valid()
                and lecture_formset.is_valid()
                and scheme_form.is_valid()
                and rubric_formset.is_valid()
            ):
                for subform in session_formset:
                    subform.instance.is_template = True
                formCourse.save()
                if (
                    "classroom_microphone" in formCourse.changed_data
                    and not formCourse.instance.classroom_microphone
                ):
                    # Close every open microphone socket for this course now,
                    # not at its next lease check.
                    disable_classroom_microphone(course.pk)
                session_formset.save()
                lecture_formset.save()
                scheme_form.save()
                rubric_formset.save()

                messages.success(request, "Course configuration updated.")
                return HttpResponseRedirect(reverse("home:home"))

            messages.error(request, "Please correct the errors below.")
        else:
            formCourse = CourseForm(instance=course)
            session_formset = CourseSessionFormSet(
                queryset=templates, instance=course
            )
            lecture_formset = LectureFormSet(queryset=lectures, prefix="lectures")
            scheme_form, rubric_formset = CourseViews._participation_forms(course)

        render_dict["formCourse"] = formCourse
        render_dict["selection_policy"] = selection_policy.describe(course)
        render_dict["session_formset"] = session_formset
        render_dict["lecture_formset"] = lecture_formset
        render_dict["scheme_form"] = scheme_form
        render_dict["rubric_formset"] = rubric_formset
        render_dict["course"] = course
        render_dict["queue_labels"] = course.queue_labels()
        course.refresh_from_db()
        summary = participation_summary.for_course(course)
        render_dict["participation_summary"] = summary
        # Each measure's share of the grade, carried on the form that sets it,
        # so the page can say "5 of 15 -- a third" beside the box holding "5".
        if summary:
            shares = {entry["measure"]: entry for entry in summary["measures"]}
            for form in rubric_formset:
                entry = shares.get(form.instance.measure)
                form.share = entry["share"] if entry else None
                form.sentences = entry["sentences"] if entry else []
        render_dict["calendar"] = lecture_calendar.build(course)
        render_dict["patterns"] = lecture_calendar.pattern_sentences(list(templates))
        if request.method == "POST":
            render_dict["messages"] = get_messages(request)
        return render(request, "course-edit.html", render_dict)
    @staticmethod
    @login_required
    @chosen_course_required
    def get_color_config(request, cid):
        """
        Returns the color configuration JSON for the specified course.
        """
        CoursePermissions.require_course_member(request.user, cid)
        course = get_object_or_404(Course, pk=cid)
        try:
            color_config = json.loads(course.color_config) if course.color_config else {}
        except json.JSONDecodeError:
            color_config = {}
        return JsonResponse(color_config)
    
    @staticmethod
    @login_required
    def view(request, cid):
        course = get_object_or_404(Course, id=cid)
        CoursePermissions.require_course_member(request.user, cid)
        request.session["course_id"] = course.id

        # This used to compute a colour config, discard it, and redirect to the
        # lecture screen -- so a course had no page of its own, and the roster,
        # the exports it links to, and a student's own standing had no route to
        # them at all.
        member = CourseBase.get_course_member(request.user, course.id)
        return render(
            request,
            "course-home.html",
            course_home.context_for(course, member, request.user),
        )


    @staticmethod
    @login_required
    @require_POST
    def modify(request, cid):
        "Show, hide, or archive a course"
        action = request.POST.get("action", "")
        CoursePermissions.require_instructor(request.user, cid)

        eventLogger.info("Modifying course (%s) with action: %s" % (str(cid), action))

        if action == "show":
            Course._default_manager.filter(id=cid).update(browsable=True)
        elif action == "hide":
            Course._default_manager.filter(id=cid).update(browsable=False)
        elif action == "archive":
            Course._default_manager.filter(id=cid).update(archived=True)
        else:
            messages.error(request, "Operation not supported")

        return HttpResponseRedirect("/course/list/")

    @staticmethod
    @login_required
    def list_users(request, cid):
        CoursePermissions.require_course_staff(request.user, cid)
        course = Course._default_manager.get(id=cid)
        render_dict = {}
        render_dict["course"] = course
        return render(request, "course-list-users.html", render_dict)
    
    @staticmethod
    def _member_identity(viewer, member):
        """Who this record belongs to, for the top of their record page.

        The photo is offered only to someone the photo endpoint will serve
        (the person themselves, or an instructor in one of their courses); a
        TA, who can read the record but not load the photo, gets initials
        instead of a broken image.
        """
        from peer_account.views import _can_manage_user

        user = member.user
        name = member.get_user_fullname().strip() or user.username
        registered = " ".join(
            part for part in ((user.first_name or "").strip(), (user.last_name or "").strip()) if part
        )
        profile = getattr(user, "profile", None)
        photo_url = ""
        if profile is not None and profile.photo and _can_manage_user(viewer, user):
            photo_url = reverse("account:protected_photo", kwargs={"uid": user.id})
        initials = "".join(word[0] for word in name.split()[:2]).upper() or "?"
        return {
            "name": name,
            # Shown beside the preferred name when it differs, so staff can
            # match the record to the registrar's roster.
            "registered_name": registered if registered and registered != name else "",
            "user_id": member.get_user_id(),
            "student_number": member.get_student_number(),
            "email": user.email,
            "role": {"ta": "TA"}.get(member.role, member.role.capitalize()),
            "photo_url": photo_url,
            "initials": initials,
        }

    @staticmethod
    def _record_member(request, cid, uid):
        """``(course, member, viewing_self)`` for a record page, or 404/403.

        A student reads their own record; anyone else must be course staff.
        """
        course = get_object_or_404(Course, id=cid)
        coursemember = get_object_or_404(
            CourseMember.objects.select_related("user", "user__profile"),
            course=course,
            user_id=uid,
            active=True,
        )
        viewing_self = request.user.id == coursemember.user_id
        if not viewing_self:
            CoursePermissions.require_course_staff(request.user, cid)
        return course, coursemember, viewing_self

    #: Rows of the recorded hand raises sent at a time.
    HAND_RAISE_PAGE = 50

    @staticmethod
    def _recorded_hand_raises(member):
        """The queryset behind a record's "Recorded hand raises", newest first,
        with the name of its time field.

        ``HandRaise`` is the log of every hand that went up. Records from
        before it existed have only ``CourseParticipation`` rows, which are
        shown instead when there is no log at all.
        """
        raises = HandRaise.objects.filter(member=member)
        if raises.exists():
            return raises.select_related("session"), "raised_at"
        return (
            CourseParticipation.objects.filter(
                participant=member, count_in_calculations=True,
            ).select_related("session"),
            "time_participated",
        )

    @staticmethod
    @login_required
    def user_view(request, cid, uid):
        "View a participant's Agora activity in one authorized course."
        course, coursemember, viewing_self = CourseViews._record_member(request, cid, uid)
        standing = (
            participation_standing.standing_for(course, coursemember)
            if course.show_participation_grade
            else None
        )
        # Courses without the configurable scheme retain their historical
        # per-session grade.  A configured course must not show both systems.
        session_grades = []
        if course.show_participation_grade and standing is None:
            for session in course_session_participation_grades(course):
                result = session["students"].get(coursemember.id)
                if result is None:
                    continue
                session_grades.append(
                    {
                        "label": session["label"],
                        "median": session["median"],
                        "maximum": session["maximum"],
                        **result,
                    }
                )

        return render(
            request,
            "course-user-participation.html",
            {
                "course": course,
                "coursemember": coursemember,
                "identity": CourseViews._member_identity(request.user, coursemember),
                # The rows themselves load when the section is opened, a page
                # at a time (user_hand_raises): a term of hand raises is long,
                # and most visits never open it.
                "record_count": CourseViews._recorded_hand_raises(coursemember)[0].count(),
                "session_grades": session_grades,
                "standing": standing,
                # Staff see where the arithmetic stands today; students see
                # their record, because the arithmetic is provisional all term.
                "is_staff_view": not viewing_self,
            },
        )

    @staticmethod
    @login_required
    def user_hand_raises(request, cid, uid):
        """One page of a record's "Recorded hand raises", as table rows.

        Newest first, ``HAND_RAISE_PAGE`` at a time. ``before`` is the cursor
        the previous page returned (its last row's time and id), so each page
        is an indexed range read however long the record is, and rows added
        meanwhile never shift a page.
        """
        course, coursemember, _viewing_self = CourseViews._record_member(request, cid, uid)
        rows, field = CourseViews._recorded_hand_raises(coursemember)

        before = request.GET.get("before", "")
        if before:
            try:
                stamp, _, row_id = before.rpartition("|")
                when = datetime.fromisoformat(stamp)
                row_id = int(row_id)
            except ValueError:
                return HttpResponseBadRequest("Invalid cursor.")
            rows = rows.filter(
                models.Q(**{f"{field}__lt": when})
                | models.Q(**{field: when, "id__lt": row_id})
            )

        size = CourseViews.HAND_RAISE_PAGE
        page = list(rows.order_by(f"-{field}", "-id")[: size + 1])
        more = len(page) > size
        page = page[:size]
        next_cursor = (
            f"{getattr(page[-1], field).isoformat()}|{page[-1].id}" if more else ""
        )
        html = render_to_string(
            "blocks/hand-raise-rows.html",
            {
                "rows": page,
                "is_log": field == "raised_at",
                "queue_labels": course.queue_labels(),
            },
            request=request,
        )
        return JsonResponse({"html": html, "next": next_cursor})

    @staticmethod
    @login_required
    def add_user(request, cid):
        "Add the selected user to the course for the role"
        CoursePermissions.require_instructor(request.user, cid)
        # Whoever starts a demonstration class from the sign-in page is its
        # instructor. Adding a member is the third door out of a course, after
        # creating one and enrolling: it pulls any account on the site into
        # the guest's class, which is the membership everything else trusts.
        if sandbox_guard.is_guest(request.user):
            return HttpResponse(sandbox_guard.REFUSAL, status=403)

        if request.method == "POST":
            course = get_object_or_404(Course, pk=cid)
            role = request.POST.get("role") or "student"
            # The role is stored as free text and "superuser" counts as an
            # instructor (INSTRUCTOR_ROLES), so only the three the form offers.
            if role not in ADDABLE_ROLES:
                messages.error(request, "Choose a role of instructor, TA or student.")
                return HttpResponseRedirect("/course/%s/list_users/" % cid)
            user_id = request.POST.get("user", 0)
            if user_id == "":
                user_id = 0
            user = get_object_or_404(User, pk=user_id)

            cm = CourseMember._default_manager.filter(course=course, user=user).first()

            eventLogger.info(
                "Course membership added",
                extra={"course_id": course.id, "member_id": user.id, "role": role},
            )

            if cm is not None:
                if cm.active:
                    messages.error(
                        request,
                        "Cannot add user %s to this course. This user is already associated with this course."
                        % user.username,
                    )
                else:
                    cm.active = True
                    cm.role = role
                    cm.save()
            else:
                CourseMember._default_manager.create(course=course, user=user, role=role)

        return HttpResponseRedirect("/course/%s/list_users/" % cid)
    

    

    @staticmethod
    @login_required
    @require_POST
    def remove_user(request, cid, uid):
        "Deactivates user account: he/she can't activate it by themselves"
        CoursePermissions.require_instructor(request.user, cid)

        course = get_object_or_404(Course, pk=cid)
        user = get_object_or_404(User, pk=uid)

        eventLogger.warning(
            "Course membership deactivated",
            extra={"course_id": course.id, "member_id": user.id},
        )

        CourseMember._default_manager.filter(course=course, user=user).update(active=False)
        return HttpResponseRedirect("/course/%s/list_users/" % cid)

    @staticmethod
    @login_required
    def enroll(request):
        "Enroll the user in a course"
        if request.method == "POST":
            client = request.META.get("REMOTE_ADDR", "unknown")
            rate_key = f"course-enroll:{request.user.pk}:{client}"
            try:
                attempt_count = cache.incr(rate_key)
            except ValueError:
                cache.set(rate_key, 1, timeout=300)
                attempt_count = 1
            if attempt_count > 10:
                messages.error(request, "Too many enrollment attempts. Please try again later.")
                return HttpResponseRedirect("/course/list/")
            if sandbox_guard.is_guest(request.user):
                messages.error(request, sandbox_guard.REFUSAL)
                return HttpResponseRedirect(reverse("home:home"))
            code = request.POST.get("coursecode")
            try:
                cm = CourseBase.enroll(request.user, code)
                if cm is not None:
                    messages.success(request, "Successfully enrolled in the course.")
                    eventLogger.info(
                        "Course enrollment succeeded",
                        extra={
                            "course_id": cm.course_id,
                            "member_id": cm.user_id,
                            "role": cm.role,
                        },
                    )
                else:
                    messages.error(request, "Please provide a valid course code.")
            except AssertionError as err:
                messages.error(request, str(err))

        return HttpResponseRedirect("/course/list/")

    @staticmethod
    @login_required
    def export_instructors(request, cid):
        "Export list of instructors for a course"
        CoursePermissions.require_course_staff(request.user, cid)
        course = Course._default_manager.get(id=cid)
        instructors = CourseMember._default_manager.filter(course=course, active=True, role='instructor')

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            'attachment; filename="Instructor_list_in_course_%s.csv"'
            % (course.displayname)
        )

        writer = _csv_writer(response)
        headers = ["Instructor ID", "First Name", "Last Name", "Email Address"]
        writer.writerow(headers)
        for instructor in instructors:
            if instructor.active:
                row = [
                    instructor.user.username,
                    instructor.user.first_name,
                    instructor.user.last_name,
                    instructor.user.email
                ]
                writer.writerow(row)

        return response

    @staticmethod
    @login_required
    def export_tas(request, cid):
        "Export list of TAs for a course"
        CoursePermissions.require_course_staff(request.user, cid)
        course = Course._default_manager.get(id=cid)
        tas = CourseMember._default_manager.filter(course=course, active=True, role='ta')

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            'attachment; filename="TA_list_in_course_%s.csv"'
            % (course.displayname)
        )

        writer = _csv_writer(response)
        headers = ["TA ID", "First Name", "Last Name", "Email Address"]
        writer.writerow(headers)
        for ta in tas:
            if ta.active:
                row = [
                    ta.user.username,
                    ta.user.first_name,
                    ta.user.last_name,
                    ta.user.email
                ]
                writer.writerow(row)

        return response

    @staticmethod
    @login_required
    def export_students(request, cid):
        "Export list of students for a course"
        CoursePermissions.require_course_staff(request.user, cid)
        course = Course._default_manager.get(id=cid)
        students = CourseMember._default_manager.filter(
            course=course, active=True, role='student'
        ).select_related("user__profile")

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            'attachment; filename="Student_list_in_course_%s.csv"'
            % (course.displayname)
        )

        writer = _csv_writer(response)
        headers = ["Student ID", "Student number", "First Name", "Last Name", "Email Address"]
        writer.writerow(headers)
        for student in students:
            if student.active:
                row = [
                    student.user.username,
                    student.get_student_number(),
                    student.user.first_name,
                    student.user.last_name,
                    student.user.email
                ]
                writer.writerow(row)

        return response

    @staticmethod
    def _export_request(data):
        """``(kind, start_date, end_date, lists)`` from a request's fields,
        or an ``HttpResponse`` saying what was wrong with them.

        Shared by download and email, so the two always mean the same report.
        No dates means every lecture so far.
        """
        start_date_str = (data.get("start_date") or "").strip()
        end_date_str = (data.get("end_date") or "").strip()
        start_date = end_date = None
        if start_date_str and end_date_str:
            try:
                start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
                end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
            except ValueError:
                return HttpResponse(
                    "Invalid date format. Must be YYYY-MM-DD.", status=400
                )
            if end_date < start_date:
                return HttpResponse("End date cannot be before start date.", status=400)

        # ``email_type`` is what the email form used to send.
        kind = participation_export.resolve_kind(
            data.get("download_type") or data.get("email_type")
        )
        lists = [
            name.strip() for name in (data.get("lists") or "").split(",")
            if name.strip() in Course.QUEUE_COLOURS.values()
        ]
        return kind, start_date, end_date, lists

    @staticmethod
    def _export_csv(course, kind, start_date, end_date, lists):
        buffer = io.StringIO()
        _csv_writer(buffer).writerows(
            participation_export.build(
                course, kind=kind, start_date=start_date, end_date=end_date,
                lists=lists,
            )
        )
        return buffer.getvalue()

    @staticmethod
    @login_required
    @chosen_course_required
    def export_participation_data_custom(request, cid):
        """One of three participation reports, as a CSV.

        ``download_type`` is ``grades`` (what goes in the gradebook),
        ``lectures`` (hands raised, one column per lecture) or ``full``
        (everything recorded). The old values ``points_only`` and ``all`` still
        resolve, so links already in circulation keep working.
        """
        course = Course.objects.get(id=cid)
        CoursePermissions.require_instructor(request.user, course.id)

        parsed = CourseViews._export_request(request.GET)
        if isinstance(parsed, HttpResponse):
            return parsed
        kind, start_date, end_date, lists = parsed
        course_tz = pytz.timezone(course.course_timezone)

        response = HttpResponse(
            CourseViews._export_csv(course, kind, start_date, end_date, lists),
            content_type="text/csv",
        )
        response["Content-Disposition"] = (
            f'attachment; filename="{participation_export.filename(course, kind, course_tz)}"'
        )
        return response

    @staticmethod
    @login_required
    @chosen_course_required
    @require_POST
    def export_participation_data_email(request, cid):
        """Email one of the same three reports the download offers.

        The report is built here, so a bad request or an empty course is
        answered at once; the email itself is handed to the mail server in
        the background (see ``_deliver_later``), so a slow mail server never
        holds the instructor's page.
        """
        course = Course.objects.get(id=cid)
        CoursePermissions.require_instructor(request.user, course.id)

        # Only deliver identifiable student data to an active staff address in this course.
        recipient_email = request.POST.get("email", "").strip()
        if not recipient_email:
            return HttpResponse("Enter an email address to send the export to.", status=400)
        try:
            validate_email(recipient_email)
        except ValidationError:
            return HttpResponse(f"{recipient_email} isn't a valid email address.", status=400)
        allowed_recipients = set(
            CourseMember.objects.filter(
                course=course,
                active=True,
                role__in=("instructor", "ta"),
            )
            .exclude(user__email="")
            .values_list("user__email", flat=True)
        )
        if request.user.is_superuser and request.user.email:
            allowed_recipients.add(request.user.email)
        allowed_recipients = {address.casefold() for address in allowed_recipients}
        if recipient_email.casefold() not in allowed_recipients:
            return HttpResponse(
                "Exports can only be emailed to the address of an instructor or TA "
                "in this course. Use your own course address, or download the file.",
                status=403,
            )

        parsed = CourseViews._export_request(request.POST)
        if isinstance(parsed, HttpResponse):
            return parsed
        kind, start_date, end_date, lists = parsed
        course_tz = pytz.timezone(course.course_timezone)

        email_message = EmailMessage(
            subject=f"{participation_export.TITLES[kind]}: {course.displayname}",
            body=f"The {participation_export.TITLES[kind].lower()} you asked for from Agora is attached.",
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[recipient_email],
        )
        email_message.attach(
            participation_export.filename(course, kind, course_tz),
            CourseViews._export_csv(course, kind, start_date, end_date, lists),
            "text/csv",
        )
        _deliver_later(email_message, course_id=course.id, requester_id=request.user.id)
        return HttpResponse(
            f"Sending the {participation_export.TITLES[kind].lower()} to {recipient_email}. "
            "It should arrive within a few minutes."
        )

    @staticmethod
    @login_required
    @chosen_course_required
    def export_poll_participation(request, cid): # Renamed from export_poll_participation_data
        poll_id = request.GET.get('poll_id', False)
        date = request.GET.get('date', False)
        course = Course._default_manager.get(id=cid)
        CoursePermissions.require_instructor(request.user, course.id)

        response = HttpResponse(content_type="text/csv")
        df_dict = None

        if poll_id:
            response["Content-Disposition"] = (
                'attachment; filename="Poll-Participation-Count-Poll-ID-%s-%s (%s).csv"'
                % (poll_id, course.displayname, timezone.now().strftime("%F-%X"))
            )
            df_dict = {
                "Student ID": [],
                "Student number": [],
                "Student Name": [],
                "Poll Title": [],
                "Correct Answer(s)": [], # Renamed Header
                "Poll Start Time": [],
                "Poll End Time": [],
                "Student Answer": [],
                "Time Answered": [],
            }
            students = CourseMember.objects.filter(course_id=cid, role='student', active=True).select_related("user__profile")
            poll = get_object_or_404(Poll, pk=poll_id, course=course)
            if not poll.dont_save_answer:
                df_dict["Student Answer"] = []

                

            for student in students:
                student_id = student.user_id
                student_name = student.get_user_fullname()
                poll_results_student = PollResult.objects.filter(poll_id=poll_id, auth_user_id=student_id)

                if not poll_results_student.exists():
                    continue

                poll_result = poll_results_student.first()
                poll_title = poll.title
                correct_answers = poll.answer
                if isinstance(correct_answers, list):
                    poll_answer_str = ", ".join(correct_answers)
                else:
                    poll_answer_str = correct_answers
                
                # Convert times to course timezone
                course_tz = pytz.timezone(course.course_timezone) if course.course_timezone else None
                
                def format_time_for_csv(dt):
                    """Convert datetime to course timezone and format for CSV"""
                    if dt is None:
                        return ""
                    if course_tz:
                        local_time = timezone.localtime(dt, course_tz)
                        return local_time.strftime("%Y-%m-%d %H:%M:%S")
                    return dt.strftime("%Y-%m-%d %H:%M:%S")
                
                poll_start_time = format_time_for_csv(poll.start_time)
                poll_end_time = format_time_for_csv(poll.end_time)
                time_answered = format_time_for_csv(poll_result.time)
                
                student_answer = poll_result.answer
                if isinstance(student_answer, list):
                    student_answer = ", ".join(student_answer)
                else:
                    student_answer = str(student_answer)

                df_dict["Student ID"].append(student.get_user_id())

                df_dict["Student number"].append(student.get_student_number())
                df_dict["Student Name"].append(student_name)
                df_dict["Poll Title"].append(poll_title)
                df_dict["Correct Answer(s)"].append(poll_answer_str) # Use the formatted string
                df_dict["Poll Start Time"].append(poll_start_time)
                df_dict["Poll End Time"].append(poll_end_time)
                df_dict["Student Answer"].append(student_answer)
                df_dict["Time Answered"].append(time_answered)

        else:
            # This 'else' block handles the case for exporting multiple polls over a date range
            response["Content-Disposition"] = (
                'attachment; filename="Poll-Participation-Count-%s (%s).csv"'
                % (course.displayname, timezone.now().strftime("%F-%X"))
            )
            students = CourseMember.objects.filter(course_id=cid, role='student', active=True).select_related("user__profile")
            lectures = (
                Lecture.objects
                    .filter(course_id=cid, start_time__startswith=date)
                    .order_by('start_time')
                if date
                else Lecture.objects.filter(course_id=cid).order_by('start_time')
            )
            polls = Poll.objects.filter(lecture__in=lectures).order_by('lecture')

            df_dict = {
                "Student ID": [],
                "Student number": [],
                "Student Name": [],
                "Lecture ID": [],
                "Poll ID": [],
                "Poll Title": [],
                "Correct Answer(s)": [], # Renamed Header
                "Poll Start Time": [],
                "Poll End Time": [],
                "Student Answer": [],
                "Time Answered": [],
            }

            for student in students:
                student_id = student.user_id
                student_name = student.get_user_fullname()
                poll_results_student = PollResult.objects.filter(poll__in=polls, auth_user_id=student_id).order_by('poll')
                polls_student = Poll.objects.filter(poll_id__in=poll_results_student.values('poll_id')).order_by('lecture')

                if not poll_results_student.exists():
                    continue

                for poll in polls_student:
                    poll_id_val = poll.pk
                    poll_title = poll.title

                    # --- START: FIX FOR POLL EXPORT (APPLIED IN THE SECOND CASE) ---
                    correct_answers = poll.answer
                    if isinstance(correct_answers, list):
                        poll_answer_str = ", ".join(correct_answers)
                    else:
                        poll_answer_str = correct_answers
                    # --- END: FIX FOR POLL EXPORT ---
                    
                    # Convert times to course timezone
                    course_tz = pytz.timezone(course.course_timezone) if course.course_timezone else None
                    
                    def format_time_for_csv(dt):
                        """Convert datetime to course timezone and format for CSV"""
                        if dt is None:
                            return ""
                        if course_tz:
                            local_time = timezone.localtime(dt, course_tz)
                            return local_time.strftime("%Y-%m-%d %H:%M:%S")
                        return dt.strftime("%Y-%m-%d %H:%M:%S")
                    
                    poll_start_time = format_time_for_csv(poll.start_time)
                    poll_end_time = format_time_for_csv(poll.end_time)

                    poll_results_student_poll = poll_results_student.filter(poll=poll).order_by('poll')
                    for poll_result in poll_results_student_poll:
                        time_answered = format_time_for_csv(poll_result.time)
                        lecture_id = poll.lecture.pk
                        student_answer = poll_result.answer
                        if isinstance(student_answer, list):
                            student_answer = ", ".join(student_answer)
                        else:
                            student_answer = str(student_answer)

                        df_dict["Student ID"].append(student.get_user_id())

                        df_dict["Student number"].append(student.get_student_number())
                        df_dict["Student Name"].append(student_name)
                        df_dict["Lecture ID"].append(lecture_id)
                        df_dict["Poll ID"].append(poll_id_val)
                        df_dict["Poll Title"].append(poll_title)
                        df_dict["Correct Answer(s)"].append(poll_answer_str) # Use the formatted string
                        df_dict["Poll Start Time"].append(poll_start_time)
                        df_dict["Poll End Time"].append(poll_end_time)
                        df_dict["Student Answer"].append(student_answer)
                        df_dict["Time Answered"].append(time_answered)

        df = pd.DataFrame(df_dict).map(_safe_csv_cell)
        df.to_csv(response, index=False)
        return response

    @staticmethod
    @login_required
    @chosen_course_required
    def export_messages(request, cid):
        date = request.GET.get('date', False)
        course = Course._default_manager.get(id=cid)
        CoursePermissions.require_instructor(request.user, course.id)

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            'attachment; filename="Messages-%s (%s).csv"'
            % (course.displayname, timezone.now().strftime("%F-%X"))
        )

        df_dict = {
            "Message ID": [],
            "Lecture ID": [],
            "Student ID": [],
            "Message": [],
            "Message Time": [],
            "Reply": [],
            "Blocked": [],
            "Hidden": [],
            "Broadcasted": [],
        }

        if date:
            msgs = Message.objects.filter(lecture__course_id=cid, time__startswith=date).order_by('lecture')
        else:
            lectures = Lecture.objects.filter(course_id=cid).order_by('start_time')
            msgs = Message.objects.filter(lecture__in=lectures).order_by('lecture')

        for m in msgs:
            df_dict["Message ID"].append(m.pk)
            df_dict["Lecture ID"].append(m.lecture.pk)
            df_dict["Student ID"].append(m.auth_user_id)
            df_dict["Message"].append(m.message)
            df_dict["Message Time"].append(m.time)
            df_dict["Reply"].append(m.reply_message)
            df_dict["Blocked"].append(m.blocked)
            df_dict["Hidden"].append(m.hidden)
            df_dict["Broadcasted"].append(m.broadcast)

        df = pd.DataFrame(df_dict).map(_safe_csv_cell)
        df.to_csv(response, index=False)
        return response
    
    @staticmethod
    @login_required
    @require_POST
    def cancel_next_session(request, cid):
        CoursePermissions.require_instructor(request.user, cid)
        course = get_object_or_404(Course, pk=cid)
        next_session = HomeViews.get_next_template_session(course)
        if not next_session:
            return JsonResponse({"status": "error", "message": "No session found"}, status=404)
        
        next_session.cancel_next_session = True
        next_session.save()
        
        return JsonResponse({"status": "success"})
    
    @staticmethod
    @login_required
    @require_POST
    def update_session_cancel(request, cid):
        CoursePermissions.require_instructor(request.user, cid)
        try:
            data = json.loads(request.body)
        except (TypeError, ValueError, json.JSONDecodeError):
            return JsonResponse({"status": "error", "message": "Invalid JSON"}, status=400)
        session = get_object_or_404(
            CourseSession,
            id=data.get("session_id"),
            course_id=cid,
            is_template=True,
        )
        cancel_value = data.get("cancel_next_session")
        if not isinstance(cancel_value, bool):
            return JsonResponse({"status": "error", "message": "Invalid cancellation value"}, status=400)
        session.cancel_next_session = cancel_value
        session.save(update_fields=["cancel_next_session"])
        return JsonResponse({"status": "success"})
    
    @staticmethod
    @login_required
    @require_POST
    def delete_session(request, cid):
        CoursePermissions.require_instructor(request.user, cid)
        try:
            data = json.loads(request.body)
        except (TypeError, ValueError, json.JSONDecodeError):
            return JsonResponse({"status": "error", "message": "Invalid JSON"}, status=400)
        session = get_object_or_404(
            CourseSession,
            id=data.get("session_id"),
            course_id=cid,
            is_template=True,
        )
        session.delete()
        return JsonResponse({"status": "success"})
    
    
    @staticmethod
    @login_required
    @require_POST
    def uncancel_next_session(request, cid):
        CoursePermissions.require_instructor(request.user, cid)
        course = get_object_or_404(Course, pk=cid)
        next_session = HomeViews.get_next_template_session(course)
        if not next_session:
            return JsonResponse({"status": "error", "message": "No session found"}, status=404)
        
        next_session.cancel_next_session = False
        next_session.save()
        
        return JsonResponse({"status": "success"})
    
    @staticmethod
    @login_required
    @chosen_course_required
    def rename_color(request, cid):
        """
        AJAX endpoint: Rename a given color in the course's color_config (JSON).
        Expects POST with fields:
        - color: one of "green","blue","red","yellow"
        - new_name: the new label
        """
        CoursePermissions.require_instructor(request.user, cid)
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])

        color = request.POST.get("color", "").strip()
        new_name = request.POST.get("new_name", "").strip()

        if color not in ["green", "blue", "red", "yellow"]:
            return JsonResponse({"error": "invalid color key"}, status=400)

        if not new_name:
            return JsonResponse({"error": "Name cannot be empty."}, status=400)

        if len(new_name) > 15:
            return JsonResponse({"error": "New name cannot exceed 15 characters."}, status=400)
        if any(character in new_name for character in "<>&") or any(
            ord(character) < 32 for character in new_name
        ):
            return JsonResponse({"error": "Name contains unsupported characters."}, status=400)

        course = get_object_or_404(Course, pk=cid)
        try:
            color_config = json.loads(course.color_config) if course.color_config else {}
        except json.JSONDecodeError:
            color_config = {}

        color_config[color] = new_name
        course.color_config = json.dumps(color_config)
        course.save()
        _broadcast_list_config(course, color_config, request.user.pk)
        return JsonResponse({"status": "ok", "color": color, "new_name": new_name})
    
    @staticmethod
    @login_required
    @require_POST
    def set_lecture_skipped(request, cid):
        """Say there is, or is not, a lecture on one date.

        The weekly pattern creates a lecture on every matching day, holidays
        included, and the only way to stop one was to tick "cancel the next
        session" on the morning it would have appeared. This records the
        decision against the date itself, whenever the instructor makes it.
        """
        CoursePermissions.require_instructor(request.user, cid)
        course = get_object_or_404(Course, pk=cid)
        try:
            payload = json.loads(request.body)
        except (TypeError, ValueError, json.JSONDecodeError):
            return JsonResponse({"error": "Invalid JSON"}, status=400)

        try:
            day = datetime.strptime(str(payload.get("date", "")), "%Y-%m-%d").date()
        except ValueError:
            return JsonResponse({"error": "Expected date as YYYY-MM-DD"}, status=400)
        skipped = payload.get("skipped")
        if not isinstance(skipped, bool):
            return JsonResponse({"error": "Expected skipped true or false"}, status=400)

        session = CourseSession.objects.filter(
            course=course, is_template=False, session_date=day
        ).order_by("id").first()

        if session is None:
            if not skipped:
                return JsonResponse({"status": "ok", "state": "no-lecture-row"})
            # No lecture exists yet on a day the pattern covers. Recording the
            # skip as a row is what stops the pattern from creating one, since
            # it only ever fills an empty slot.
            template = course.sessions.filter(is_template=True).order_by("id").first()
            start = getattr(template, "start_time_pst", None) or time(0, 0)
            end = getattr(template, "end_time_pst", None) or time(23, 59)
            session = CourseSession.objects.create(
                course=course, is_template=False, session_date=day,
                start_time_pst=start, end_time_pst=end,
                cancelled=True, counts_for_participation=False,
            )
            return JsonResponse({"status": "ok", "state": "cancelled",
                                 "session_id": session.id})

        if session.hand_raises.exists() and skipped:
            return JsonResponse(
                {"error": "Hands were raised in this lecture. Uncheck "
                          "\u201ccounts toward the grade\u201d instead, which "
                          "keeps its records."},
                status=409,
            )

        session.cancelled = skipped
        fields = ["cancelled"]
        if skipped:
            session.counts_for_participation = False
            fields.append("counts_for_participation")
        session.save(update_fields=fields)
        return JsonResponse({"status": "ok",
                             "state": "cancelled" if skipped else "lecture",
                             "session_id": session.id})

    @staticmethod
    @login_required
    @require_POST
    def update_session_date(request, cid):
        """
        Updates (or creates) a CourseSession for the given course with the provided session_date.
        Expects a POST request with a 'session_date' field in "YYYY-MM-DD" format.
        """
        CoursePermissions.require_instructor(request.user, cid)
        course = get_object_or_404(Course, pk=cid)
        session_date_str = request.POST.get("session_date", "").strip()
        if not session_date_str:
            return JsonResponse({"error": "Missing session_date"}, status=400)
        
        try:
            session_date = datetime.strptime(session_date_str, "%Y-%m-%d").date()
        except ValueError:
            return JsonResponse({"error": "Invalid date format. Use YYYY-MM-DD."}, status=400)
        
        course_tz = pytz.timezone(course.course_timezone)
        local_now = timezone.localtime(timezone.now(), course_tz)
        # "The open lecture" is the newest unended one that has already begun.
        # Sessions are ended only once their window passes, so where a term's
        # schedule was entered in advance every later lecture is unended too,
        # and the newest by id is the last one of the term -- whose date this
        # would silently rewrite to today.
        open_session = CourseSession.objects.filter(
            course=course,
            is_template=False,
            ended=False,
            session_date__lte=local_now.date(),
        ).order_by("-id").first()
        if open_session:
            open_session.session_date = session_date
            open_session.save(update_fields=["session_date"])
        else:
            end_time = local_now + (course.default_session_duration or timedelta(hours=1))
            CourseSession.objects.create(
                course=course,
                session_date=session_date,
                start_time_pst=local_now.time(),
                end_time_pst=end_time.time(),
                is_template=False,
            )
        return JsonResponse({"status": "success", "session_date": session_date_str})
    

    @staticmethod
    @login_required
    @chosen_course_required
    def hide_list(request, cid):
        """
        POST: Toggle the hidden state for a color in the color_config.
        Fields:
        color: e.g. "green"
        hidden: "true" or "false"
        """
        CoursePermissions.require_instructor(request.user, cid)
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])

        color = request.POST.get("color", "").strip()
        hidden_str = request.POST.get("hidden", "").strip()
        if color not in ["green", "blue", "red", "yellow"]:
            return JsonResponse({"error": "invalid color"}, status=400)

        hidden_bool = (hidden_str.lower() == "true")

        course = get_object_or_404(Course, pk=cid)

        if hidden_bool:
            # A running participation poll offers students its lists; hiding
            # one would leave them answering for a list that is gone.
            from peer_lecture.models import Poll

            running = Poll.objects.filter(
                course=course,
                poll_type="list",
                start_time__isnull=False,
                end_time__isnull=True,
                lecture__end_time__isnull=True,
            ).first()
            if running is not None and color in running.list_colours_used():
                name = course.queue_labels()[
                    {colour: position for position, colour in Course.QUEUE_COLOURS.items()}[color]
                ]
                return JsonResponse(
                    {
                        "error": (
                            f"{name} can't be hidden while the running poll "
                            f"“{running.title}” offers it to students. Stop the "
                            "poll first, then hide the list."
                        )
                    },
                    status=409,
                )

        try:
            color_config = json.loads(course.color_config) if course.color_config else {}
        except json.JSONDecodeError:
            color_config = {}
        key = f"hidden_{color}"
        color_config[key] = hidden_bool

        course.color_config = json.dumps(color_config)
        course.save()
        if hidden_bool:
            # A hidden list's raised hands are cleared, as its Clear button
            # does: no student is left waiting in a list nobody can see.
            position = {colour: pos for pos, colour in Course.QUEUE_COLOURS.items()}[color]
            HomeViews._lower_students(course, [position])
        # Student pages lower the hidden list's hand when this arrives.
        _broadcast_list_config(course, color_config, request.user.pk)

        return JsonResponse({"status": "ok", "color": color, "hidden": hidden_bool})
