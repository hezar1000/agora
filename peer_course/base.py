from django.core.exceptions import PermissionDenied
import secrets
from datetime import timedelta

from django.utils import timezone
from django.db.models import Q


from .models import *
from .models import INSTRUCTOR_ROLES, STAFF_ROLES, default_course_timezone

# Create your views here.


class CourseBase:

    #: How many digits a new course's codes have. The student code is short
    #: enough to type off a slide; typing a TA or instructor code makes you
    #: staff of the course, so those are twice as long.
    STUDENT_CODE_DIGITS = 8
    STAFF_CODE_DIGITS = 16

    @staticmethod
    def _digit_code(digits=STUDENT_CODE_DIGITS):
        """A random code of ``digits`` digits."""
        return "".join(secrets.choice("0123456789") for _ in range(digits))

    @staticmethod
    def generate_unique_code(digits=STAFF_CODE_DIGITS, max_attempts=100, make=None):
        """A code no other course is using, in any of its three codes.

        `make` builds each candidate and defaults to a random code of
        ``digits`` digits. The instructor can replace any of a course's codes
        on the settings page.
        """
        make = make or (lambda: CourseBase._digit_code(digits))
        for _ in range(max_attempts):
            code = make()
            if not Course.objects.filter(
                Q(stucode=code)
                | Q(tascode=code)
                | Q(instructor_code=code)
            ).exists():
                return code
        raise RuntimeError("Unable to generate a unique enrollment capability")

    @staticmethod
    def create(user, name, browsable, archived=False):
        "Create the course"
        if not name or not name.strip():
            raise ValueError("Course name cannot be empty")
        c = Course(
            displayname=name, browsable=browsable, archived=archived,
            course_timezone=default_course_timezone(),
        )
        expires_at = timezone.now() + timedelta(days=180)
        c.stucode = CourseBase.generate_unique_code(CourseBase.STUDENT_CODE_DIGITS)
        c.tascode = CourseBase.generate_unique_code()
        c.instructor_code = CourseBase.generate_unique_code()
        c.student_code_expires_at = expires_at
        c.ta_code_expires_at = expires_at
        c.instructor_code_expires_at = expires_at
        c.save()

        return c

    @staticmethod
    def get_user_role(user, cid):
        cm = CourseBase.get_course_member(user, cid)
        if cm:
            return cm.role
        return None

    @staticmethod
    def is_student(user, cid, superuser_fine=True):
        if user.is_superuser and superuser_fine:
            return False
        return CourseBase.get_user_role(user, cid) == "student"

    @staticmethod
    def is_course_member(user, cid, superuser_fine=True):
        if user.is_superuser and superuser_fine:
            return True
        return CourseBase.get_user_role(user, cid) is not None

    @staticmethod
    def is_ta(user, cid, superuser_fine=True):
        if user.is_superuser and superuser_fine:
            return False
        return CourseBase.get_user_role(user, cid) == "ta"

    @staticmethod
    def is_instructor(user, cid, superuser_fine=True):
        if user.is_superuser and superuser_fine:
            return True
        return CourseBase.get_user_role(user, cid) in INSTRUCTOR_ROLES

    @staticmethod
    def is_instructor_some_course(user, superuser_fine=True):
        if user.is_superuser and superuser_fine:
            return True
        # Whoever starts a demonstration class is its instructor, and anyone
        # signed in can start one. That must not count as having been made
        # an instructor of a course.
        return CourseMember._default_manager.filter(
            user=user,
            role__in=INSTRUCTOR_ROLES,
            active=True,
            course__is_sandbox=False,
        ).exists()

    @staticmethod
    def is_course_staff(user, cid, superuser_fine=True):
        return CourseBase.is_instructor(user, cid, superuser_fine) or CourseBase.is_ta(
            user, cid, superuser_fine
        )

    @staticmethod
    def is_cm_staff(cm, user, superuser_fine=True):
        if superuser_fine and user.is_superuser:
            return True
        if cm is None:
            return False
        return cm.role in STAFF_ROLES


    @staticmethod
    def get_course_member(user, cid):
        coursemember = CourseMember._default_manager.filter(
            course__id=cid, user=user, active=True
        ).first()
        if coursemember is None and user.is_superuser:
            course = Course._default_manager.get(id=cid)
            coursemember = CourseMember(
                course=course,
                user=user,
                role='superuser',  
                active=True,
            )
        return coursemember

    @staticmethod
    def get_course_students(cid):
        return CourseMember._default_manager.filter(
            course__id=cid, role="student", active=True
        )

    @staticmethod
    def get_course_staff(cid):
        return CourseMember._default_manager.filter(
            course__id=cid, role__in=["instructor", "ta"], active=True
        )

    @staticmethod
    def get_tas(cid):
        return CourseMember._default_manager.filter(
            course__id=cid, role="ta", active=True
        )

    @staticmethod
    def get_students(cid):
        return CourseMember._default_manager.filter(
            course__id=cid, role="student", active=True
        )

    @staticmethod
    def get_courses(user):
        return [cm.course for cm in user.memberships.filter(active=True)]

    @staticmethod
    def _enroll(user, course, role):
        "Enroll a user in a course with a given role"
        existing_cm = CourseMember._default_manager.filter(
            course=course, user=user
        ).first()
        if existing_cm is not None:
            if existing_cm.active:
                raise AssertionError(
                    "Already enrolled in this course as: "
                    + existing_cm.role.capitalize()
                )
            else:
                raise AssertionError(
                    "Your membership in this course has been deactivated, please contact course staff"
                )
        cm = CourseMember._default_manager.create(course=course, user=user, role=role)
        return cm

    @staticmethod
    def enroll(user, code):
        "Enroll a user in a course"

        now = timezone.now()
        c = Course._default_manager.filter(
            instructor_code=code,
            instructor_code_expires_at__gt=now,
        ).first()
        if c is not None:
            return CourseBase._enroll(user, c, "instructor")

        c = Course._default_manager.filter(
            browsable=True,
            stucode=code,
            student_code_expires_at__gt=now,
        ).first()
        if c is not None:
            if not c.enrolment_open:
                # The code is right, so say why rather than calling it invalid.
                raise AssertionError(
                    "Enrolment in this course is closed. Ask your instructor "
                    "if you think you should be able to join."
                )
            return CourseBase._enroll(user, c, "student")

        c = Course._default_manager.filter(
            tascode=code,
            ta_code_expires_at__gt=now,
        ).first()
        if c is not None:
            return CourseBase._enroll(user, c, "ta")

        return None

class CoursePermissions:
    @staticmethod
    def require_course_staff(user, cid, message=None, superuser_fine=True):
        if not CourseBase.is_course_staff(user, cid, superuser_fine):
            # TODO: fix the message maybe?
            raise PermissionDenied(
                "Access to this page is only allowed for course staff"
                if message is None
                else message
            )

    @staticmethod
    def require_instructor_some_course(user, message=None, superuser_fine=True):
        if not CourseBase.is_instructor_some_course(user, superuser_fine):
            raise PermissionDenied(
                "Access to this page is only allowed for course instructor(s)"
                if message is None
                else message
            )

    @staticmethod
    def require_instructor(user, cid, message=None, superuser_fine=True):
        if not CourseBase.is_instructor(user, cid, superuser_fine):
            raise PermissionDenied(
                "Access to this page is only allowed for course instructor(s)"
                if message is None
                else message
            )

    @staticmethod
    def require_ta(user, cid, message=None, superuser_fine=True):
        if not CourseBase.is_ta(user, cid, superuser_fine):
            raise PermissionDenied(
                "Access to this page is only allowed for course TA(s)"
                if message is None
                else message
            )

    @staticmethod
    def require_course_member(user, cid, message=None, superuser_fine=True):
        if not CourseBase.is_course_member(user, cid, superuser_fine):
            raise PermissionDenied(
                "Access to this page is only allowed for course member(s)"
                if message is None
                else message
            )
