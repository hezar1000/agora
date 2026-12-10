"""The codes people type to join a course.

New courses get a random 8-digit student code, easy to read off a slide, and
16-digit TA and instructor codes, because `CourseBase.enroll` matches the
instructor code first, on any course, and hands out the instructor role. The
instructor can change any of them, to at least 8 characters for students and
16 for TAs and instructors.

The word list (peer_course.passphrase) is what new student codes were made
of before; its tests stay while the module does.
"""

import re

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from peer_course import passphrase
from peer_course.base import CourseBase
from peer_course.forms import MIN_STAFF_CODE_LENGTH, MIN_STUDENT_CODE_LENGTH
from peer_course.models import Course


class WordListTests(SimpleTestCase):
    def test_the_words_are_all_distinct(self):
        # A duplicate silently costs entropy and reads as a typo in the list.
        self.assertEqual(len(passphrase.WORDS), len(set(passphrase.WORDS)))

    def test_the_words_are_plain_lowercase_letters(self):
        # Anything else is a code somebody mistypes off a slide.
        odd = [w for w in passphrase.WORDS if not w.isalpha() or w != w.lower()]
        self.assertEqual(odd, [])

    def test_the_list_is_large_enough_to_be_worth_guessing_against(self):
        # 600 words over three positions is ~27 bits, against ten enrolment
        # attempts per account every five minutes.
        self.assertGreaterEqual(len(passphrase.WORDS), 500)

    def test_a_code_is_three_words_joined_by_hyphens(self):
        for _ in range(200):
            code = passphrase.generate()
            self.assertRegex(code, r"^[a-z]+-[a-z]+-[a-z]+$")
            self.assertTrue(all(w in passphrase.WORDS for w in code.split("-")))

    def test_a_code_never_repeats_a_word(self):
        for _ in range(500):
            words = passphrase.generate().split("-")
            self.assertEqual(len(words), len(set(words)))

    def test_every_code_clears_the_length_the_form_asks_for(self):
        # If the shortest possible code were rejected by clean_stucode, the
        # generator and the validator would disagree with each other.
        shortest = min(len(w) for w in passphrase.WORDS) * 3 + 2
        self.assertGreaterEqual(shortest, MIN_STUDENT_CODE_LENGTH)

    def test_two_codes_in_a_row_differ(self):
        self.assertNotEqual(passphrase.generate(), passphrase.generate())


class NewCourseCodeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("maker")

    def test_a_new_course_gets_an_8_digit_student_code(self):
        course = CourseBase.create(self.user, "CPSC 999 2026W1", True)

        self.assertRegex(course.stucode, r"^[0-9]{8}$")

    def test_a_new_course_gets_16_digit_staff_codes(self):
        course = CourseBase.create(self.user, "CPSC 998 2026W1", True)

        for code in (course.tascode, course.instructor_code):
            with self.subTest(code=code):
                self.assertRegex(code, r"^[0-9]{16}$")

    def test_the_generated_codes_meet_the_settings_minimums(self):
        # Otherwise a new course could not save its own settings.
        self.assertGreaterEqual(CourseBase.STUDENT_CODE_DIGITS, MIN_STUDENT_CODE_LENGTH)
        self.assertGreaterEqual(CourseBase.STAFF_CODE_DIGITS, MIN_STAFF_CODE_LENGTH)

    def test_the_three_codes_are_different_from_each_other(self):
        course = CourseBase.create(self.user, "CPSC 997 2026W1", True)

        self.assertEqual(
            len({course.stucode, course.tascode, course.instructor_code}), 3
        )

    def test_a_code_already_taken_is_not_handed_out_twice(self):
        # Taken as another course's student code; checked against all three
        # columns, so a student code is never handed out as a staff code.
        other = CourseBase.create(self.user, "CPSC 996 2026W1", True)
        taken = other.stucode

        calls = []

        def once():
            calls.append(1)
            return taken if len(calls) == 1 else CourseBase._digit_code()

        code = CourseBase.generate_unique_code(make=once)

        self.assertNotEqual(code, taken)
        self.assertGreater(len(calls), 1)

    def test_an_8_digit_code_enrolls_a_student(self):
        # The whole point: the code works when somebody types it.
        course = CourseBase.create(self.user, "CPSC 995 2026W1", True)
        student = User.objects.create_user("types-it-in")

        member = CourseBase.enroll(student, course.stucode)

        self.assertIsNotNone(member)
        self.assertEqual(member.role, "student")


class SettingsFormTests(TestCase):
    """What the settings page accepts when an instructor types a code in."""

    def setUp(self):
        self.course = CourseBase.create(
            User.objects.create_user("owner"), "CPSC 994 2026W1", True
        )

    def _bound(self, **overrides):
        """The form as the settings page posts it, with a field changed.

        Built from the unbound form's own initial values so that changing one
        code does not trip validation on twenty unrelated fields.
        """
        from django import forms as django_forms
        from peer_course.forms import CourseForm

        unbound = CourseForm(instance=self.course)
        data = {}
        for name, field in unbound.fields.items():
            value = unbound[name].value()
            if isinstance(field.widget, django_forms.CheckboxInput):
                if value:
                    data[name] = "on"
            elif value not in (None, ""):
                data[name] = value
        data.update(overrides)
        return CourseForm(data=data, instance=self.course)

    def test_the_generated_codes_save_as_they_are(self):
        form = self._bound()
        self.assertEqual(form.errors.as_data(), {}, form.errors.as_text())

    def test_a_student_code_of_8_characters_is_accepted(self):
        form = self._bound(stucode="58203716")

        self.assertNotIn("stucode", form.errors)

    def test_a_shorter_student_code_is_refused(self):
        form = self._bound(stucode="x" * (MIN_STUDENT_CODE_LENGTH - 1))

        self.assertIn("stucode", form.errors)
        self.assertIn("at least 8 characters", " ".join(form.errors["stucode"]))

    def test_a_staff_code_typed_in_needs_16_characters(self):
        for name in ("tascode", "instructor_code"):
            with self.subTest(field=name):
                short = self._bound(**{name: "7" * (MIN_STAFF_CODE_LENGTH - 1)})
                self.assertIn(name, short.errors)
                self.assertIn("at least 16 characters", " ".join(short.errors[name]))
                long_enough = self._bound(**{name: "7" * MIN_STAFF_CODE_LENGTH})
                self.assertNotIn(name, long_enough.errors)

    def test_an_8_digit_staff_code_is_refused(self):
        form = self._bound(tascode="12345678")

        self.assertIn("tascode", form.errors)

    def test_an_empty_code_is_refused(self):
        form = self._bound(stucode="")

        self.assertIn("stucode", form.errors)

    def test_another_courses_code_is_refused(self):
        other = CourseBase.create(User.objects.create_user("other"), "CPSC 993 2026W1", True)

        form = self._bound(stucode=other.instructor_code)

        self.assertIn("stucode", form.errors)
