"""Flash messages are text unless the code that made them says otherwise.

The page layout rendered its messages with ``| safe``, so a name quoted in a
message ("Successfully created the course ...") was written into the page as
markup. Without the filter Django still renders markup that was built on
purpose: a ``format_html`` message is marked safe by the code that produced
it, and stays so through the message store.
"""

from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from peer_course.models import Course, CourseMember

PAYLOAD = "<script>alert('flash')</script>"
ESCAPED = "&lt;script&gt;alert(&#x27;flash&#x27;)&lt;/script&gt;"


class FlashMessageEscapingTests(TestCase):
    def setUp(self):
        course = Course.objects.create(
            displayname="Messages", browsable=True, archived=False
        )
        instructor = User.objects.create_user("prof")
        CourseMember.objects.create(
            course=course, user=instructor, role="instructor", active=True
        )
        self.client.force_login(instructor)

    def test_a_name_quoted_in_a_message_is_shown_as_text(self):
        page = self.client.post(
            reverse("course:create"), {"cname": "Algebra " + PAYLOAD}, follow=True
        )

        self.assertEqual(page.status_code, 200)
        body = page.content.decode()
        self.assertIn("Successfully created the course Algebra " + ESCAPED, body)
        self.assertNotIn(PAYLOAD, body)


class FlashMessageTemplateTests(SimpleTestCase):
    def test_no_page_layout_renders_messages_as_raw_markup(self):
        base = Path(settings.BASE_DIR) / "peer_home" / "templates"
        for name in ("base.html", "form_simp_base.html"):
            source = (base / name).read_text(encoding="utf-8")
            self.assertNotRegex(source, r"\{\{\s*message\s*\|\s*safe\s*\}\}", name)
