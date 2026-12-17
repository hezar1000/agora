"""Signing in with a computing ID through CAS.

The CAS server is never contacted: ``urlopen`` is replaced by one that
answers the way SFU's /p3/serviceValidate does.
"""

from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from peer_account import cas
from peer_account.models import FederatedIdentity
from peer_course.models import Course, CourseMember

CAS_SERVER = "https://cas.example.edu/cas"
CALLBACK = "http://testserver/account/cas/callback/"


def success(user, **attributes):
    attrs = "".join(f"<cas:{k}>{v}</cas:{k}>" for k, v in attributes.items())
    return (
        '<cas:serviceResponse xmlns:cas="http://www.yale.edu/tp/cas">'
        "<cas:authenticationSuccess>"
        f"<cas:user>{user}</cas:user>"
        f"<cas:attributes>{attrs}</cas:attributes>"
        "</cas:authenticationSuccess></cas:serviceResponse>"
    ).encode()


FAILURE = (
    b'<cas:serviceResponse xmlns:cas="http://www.yale.edu/tp/cas">'
    b'<cas:authenticationFailure code="INVALID_TICKET">Ticket not recognized'
    b"</cas:authenticationFailure></cas:serviceResponse>"
)


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def read(self, limit=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def cas_answers(body):
    return mock.patch(
        "peer_account.cas.urlopen", return_value=FakeResponse(body)
    )


@override_settings(CAS_SERVER_URL=CAS_SERVER, CAS_EMAIL_DOMAIN="example.edu",
                   CAS_LOGIN_LABEL="Sign in with your Computing ID", MFA_ENFORCED=True)
class CasSignInTests(TestCase):
    def setUp(self):
        cache.clear()

    def sign_in(self, user="jdoe", **attributes):
        with cas_answers(success(user, **attributes)) as urlopen:
            response = self.client.get(reverse("account:cas_callback"), {"ticket": "ST-1"})
        return response, urlopen

    # The sign-in page -------------------------------------------------

    def test_the_sign_in_page_offers_two_buttons(self):
        page = self.client.get(reverse("account:login")).content.decode()
        self.assertIn('href="/account/cas/login/"', page)
        self.assertIn("Sign in with your Computing ID", page)
        self.assertIn('href="/account/login/?with=password"', page)
        self.assertNotIn('id="login-form"', page)

    @override_settings(SIGNUP_ENABLED=True)
    def test_the_second_button_leads_to_the_password_form_and_signing_up(self):
        page = self.client.get(reverse("account:login"), {"with": "password"}).content.decode()
        self.assertIn('id="login-form"', page)
        self.assertIn('href="/account/signup/"', page)
        self.assertIn("Other ways to sign in", page)

    def test_a_wrong_password_stays_on_the_password_form(self):
        response = self.client.post(reverse("account:login"), {"stid": "nobody", "password": "x"})
        self.assertIn("with=password", response["Location"])
        page = self.client.get(response["Location"]).content.decode()
        self.assertIn("Invalid username, email, or password.", page)

    @override_settings(CAS_SERVER_URL="")
    def test_without_cas_the_page_is_just_the_password_form(self):
        page = self.client.get(reverse("account:login")).content.decode()
        self.assertIn('id="login-form"', page)
        self.assertNotIn("/account/cas/login/", page)
        self.assertEqual(self.client.get(reverse("account:cas_login")).status_code, 404)

    # Going to CAS and coming back -------------------------------------

    def test_the_cas_button_goes_to_the_cas_server_with_a_fixed_service_url(self):
        response = self.client.get(reverse("account:cas_login"), {"next": "/course/7/"})
        location = urlsplit(response["Location"])
        self.assertEqual(f"{location.scheme}://{location.netloc}{location.path}", f"{CAS_SERVER}/login")
        self.assertEqual(parse_qs(location.query)["service"], [CALLBACK])
        self.assertEqual(self.client.session[cas.NEXT_SESSION_KEY], "/course/7/")

    def test_the_ticket_is_checked_against_the_same_service_url(self):
        _, urlopen = self.sign_in()
        url = urlsplit(urlopen.call_args.args[0].full_url)
        self.assertEqual(url.path, "/cas/p3/serviceValidate")
        self.assertEqual(parse_qs(url.query), {"service": [CALLBACK], "ticket": ["ST-1"]})

    def test_first_sign_in_makes_an_account_and_shows_the_enrollment_page(self):
        response, _ = self.sign_in("JDoe", givenName="Jane", sn="Doe")
        self.assertRedirects(response, reverse("course:list"), fetch_redirect_response=False)
        user = User.objects.get(federated_identity__subject="jdoe")
        self.assertEqual(user.username, "jdoe")
        self.assertEqual(user.email, "jdoe@example.edu")
        self.assertEqual((user.first_name, user.last_name), ("Jane", "Doe"))
        self.assertFalse(user.has_usable_password())

        page = self.client.get(reverse("course:list")).content.decode()
        self.assertIn('name="coursecode"', page)
        self.assertIn("Enter the enrollment code", page)

    def test_first_sign_in_ignores_where_it_was_heading(self):
        self.client.get(reverse("account:cas_login"), {"next": "/course/7/"})
        response, _ = self.sign_in()
        self.assertEqual(response["Location"], reverse("course:list"))

    def test_returning_sign_in_uses_the_same_account_and_lists_its_courses(self):
        self.sign_in()
        self.client.get(reverse("course:list"))  # shows, and so uses up, the welcome
        user = User.objects.get(username="jdoe")
        course = Course.objects.create(displayname="CMPT 120", browsable=True, archived=False)
        CourseMember.objects.create(user=user, course=course, role="student", active=True)
        self.client.post(reverse("account:logout"))

        response, _ = self.sign_in()
        self.assertEqual(response["Location"], reverse("course:list"))
        self.assertEqual(User.objects.filter(federated_identity__isnull=False).count(), 1)
        page = self.client.get(reverse("course:list")).content.decode()
        self.assertIn("CMPT 120", page)
        self.assertNotIn("Welcome to Agora", page)

    def test_returning_sign_in_goes_where_it_was_heading(self):
        self.sign_in()
        self.client.post(reverse("account:logout"))
        self.client.get(reverse("account:cas_login"), {"next": "/course/7/"})
        response, _ = self.sign_in()
        self.assertEqual(response["Location"], "/course/7/")

    def test_an_unsafe_destination_is_dropped(self):
        self.sign_in()
        self.client.post(reverse("account:logout"))
        self.client.get(reverse("account:cas_login"), {"next": "https://evil.example/"})
        response, _ = self.sign_in()
        self.assertEqual(response["Location"], reverse("course:list"))

    # Accounts that already exist --------------------------------------

    def test_a_local_account_with_the_same_name_is_not_handed_over(self):
        local = User.objects.create_user("jdoe", "jdoe@example.edu", "a-long-password")
        self.sign_in()
        federated = User.objects.get(federated_identity__subject="jdoe")
        self.assertNotEqual(federated.pk, local.pk)
        self.assertEqual(federated.username, "jdoe-2")
        local.refresh_from_db()
        self.assertEqual(local.username, "jdoe")
        self.assertTrue(local.check_password("a-long-password"))

    def test_a_disabled_account_cannot_sign_in(self):
        self.sign_in()
        self.client.post(reverse("account:logout"))
        User.objects.filter(username="jdoe").update(is_active=False)
        response, _ = self.sign_in()
        self.assertEqual(response["Location"], "/account/login/?error=cas")
        self.assertNotIn("_auth_user_id", self.client.session)

    # Tickets CAS does not vouch for -----------------------------------

    def test_a_rejected_ticket_signs_nobody_in(self):
        with cas_answers(FAILURE):
            response = self.client.get(reverse("account:cas_callback"), {"ticket": "ST-bad"})
        self.assertEqual(response["Location"], "/account/login/?error=cas")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(User.objects.exists())
        page = self.client.get(response["Location"]).content.decode()
        self.assertIn("couldn't sign you in", page)

    def test_an_unreachable_cas_server_signs_nobody_in(self):
        with mock.patch("peer_account.cas.urlopen", side_effect=OSError("timed out")):
            response = self.client.get(reverse("account:cas_callback"), {"ticket": "ST-1"})
        self.assertEqual(response["Location"], "/account/login/?error=cas")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_unreadable_xml_signs_nobody_in(self):
        with cas_answers(b"<html>oops"):
            response = self.client.get(reverse("account:cas_callback"), {"ticket": "ST-1"})
        self.assertEqual(response["Location"], "/account/login/?error=cas")

    def test_no_ticket_goes_back_to_the_sign_in_page(self):
        with mock.patch("peer_account.cas.urlopen") as urlopen:
            response = self.client.get(reverse("account:cas_callback"))
        self.assertEqual(response["Location"], reverse("account:login"))
        urlopen.assert_not_called()

    # After signing in -------------------------------------------------

    def test_a_cas_account_is_not_asked_for_agoras_second_factor(self):
        self.sign_in()
        response = self.client.get(reverse("course:list"))
        self.assertEqual(response.status_code, 200)

    def test_signing_out_ends_the_cas_session_too(self):
        self.sign_in()
        response = self.client.post(reverse("account:logout"))
        location = urlsplit(response["Location"])
        self.assertEqual(f"{location.scheme}://{location.netloc}{location.path}", f"{CAS_SERVER}/logout")
        self.assertEqual(parse_qs(location.query)["service"], ["http://testserver/account/login/"])
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_a_password_sign_out_stays_on_agora(self):
        User.objects.create_user("local", "l@example.edu", "a-long-password")
        self.client.force_login(User.objects.get(username="local"))
        response = self.client.post(reverse("account:logout"))
        self.assertEqual(response["Location"], "/")

    def test_password_reset_does_not_give_a_cas_account_a_password(self):
        self.sign_in()
        self.client.post(reverse("account:logout"))
        self.client.post(reverse("account:password_reset"), {"email": "jdoe@example.edu"})
        self.assertEqual(len(mail.outbox), 0)


@override_settings(CAS_SERVER_URL=CAS_SERVER, CAS_STUDENT_ID_ATTRIBUTE="studentNumber")
class StudentNumberTests(TestCase):
    """The computing ID is the username; the student number is on the profile."""

    def setUp(self):
        cache.clear()

    def sign_in(self, user="jdoe", **attributes):
        with cas_answers(success(user, **attributes)):
            self.client.get(reverse("account:cas_callback"), {"ticket": "ST-1"})
        self.client.post(reverse("account:logout"))

    def account(self):
        return User.objects.select_related("profile").get(federated_identity__subject="jdoe")

    def test_both_identifiers_are_kept(self):
        self.sign_in(studentNumber="301234567")
        user = self.account()
        self.assertEqual(user.username, "jdoe")
        self.assertEqual(user.profile.student_number, "301234567")
        self.assertEqual(user.profile.computing_id, "jdoe")
        member = CourseMember(user=user)
        self.assertEqual(member.get_user_id(), "jdoe")
        self.assertEqual(member.get_student_number(), "301234567")

    def test_without_a_student_number_the_profile_has_none(self):
        self.sign_in()  # staff carry no student number
        self.assertEqual(self.account().profile.student_number, "")

    @override_settings(CAS_STUDENT_ID_ATTRIBUTE="")
    def test_with_no_attribute_configured_nothing_is_stored(self):
        self.sign_in(studentNumber="301234567")
        self.assertEqual(self.account().profile.student_number, "")

    def test_an_account_picks_up_its_student_number_on_a_later_sign_in(self):
        self.sign_in()
        self.sign_in(studentNumber="301234567")
        self.assertEqual(self.account().profile.student_number, "301234567")

    def test_a_sign_in_without_the_number_keeps_the_stored_one(self):
        self.sign_in(studentNumber="301234567")
        self.sign_in()
        self.assertEqual(self.account().profile.student_number, "301234567")

    def test_a_number_already_on_another_account_is_not_moved(self):
        other = User.objects.create_user("other", "o@example.edu", "a-long-password")
        other.profile.student_number = "301234567"
        other.profile.save()
        self.sign_in(studentNumber="301234567")
        self.assertEqual(self.account().profile.student_number, "")
        other.profile.refresh_from_db()
        self.assertEqual(other.profile.student_number, "301234567")


@override_settings(CAS_SERVER_URL=CAS_SERVER, CAS_STUDENT_ID_ATTRIBUTE="studentNumber")
class EditingACasProfileTests(TestCase):
    """A CAS student edits everything but the two identifiers."""

    def setUp(self):
        cache.clear()
        with cas_answers(success("jdoe", studentNumber="301234567", givenName="Jane", sn="Doe")):
            self.client.get(reverse("account:cas_callback"), {"ticket": "ST-1"})
        self.user = User.objects.get(federated_identity__subject="jdoe")
        self.url = reverse("account:edit", kwargs={"uid": self.user.pk})

    def test_the_edit_page_shows_both_identifiers_read_only(self):
        page = self.client.get(self.url).content.decode()
        self.assertRegex(page, r'name="computing_id"[^>]*value="jdoe"[^>]*disabled|disabled[^>]*name="computing_id"')
        self.assertIn('value="301234567"', page)
        self.assertRegex(page, r'<input[^>]*name="student_number"[^>]*disabled')
        self.assertNotIn('name="username"', page)

    def test_a_forged_post_cannot_change_either_identifier(self):
        response = self.client.post(self.url, {
            "username": "hijacked",
            "computing_id": "hijacked",
            "student_number": "999999999",
            "email": "new@example.edu",
            "preferred_first_name": "JJ",
            "preferred_last_name": "",
        })
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.username, "jdoe")
        self.assertEqual(self.user.federated_identity.subject, "jdoe")
        self.assertEqual(self.user.profile.student_number, "301234567")
        # ...while everything else they sent was saved.
        self.assertEqual(self.user.email, "new@example.edu")
        self.assertEqual(self.user.profile.preferred_first_name, "JJ")

    def test_a_superuser_cannot_change_them_either(self):
        admin = User.objects.create_superuser("root", "r@example.edu", "a-long-password")
        self.client.force_login(admin)
        with override_settings(MFA_ENFORCED=False):
            self.client.post(self.url, {
                "username": "hijacked", "student_number": "1",
                "email": "jdoe@example.edu", "first_name": "Jane", "last_name": "Doe",
            })
        self.user.refresh_from_db()
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.username, "jdoe")
        self.assertEqual(self.user.profile.student_number, "301234567")

    def test_the_profile_page_shows_both_identifiers(self):
        page = self.client.get(reverse("account:view", kwargs={"uid": self.user.pk})).content.decode()
        self.assertIn("Computing ID", page)
        self.assertIn("301234567", page)

    def test_a_password_account_edit_page_is_unchanged(self):
        local = User.objects.create_user("local", "l@example.edu", "a-long-password")
        self.client.force_login(local)
        with override_settings(MFA_ENFORCED=False):
            page = self.client.get(reverse("account:edit", kwargs={"uid": local.pk})).content.decode()
        self.assertIn('name="username"', page)
        self.assertNotIn("computing_id", page)


class ParseValidationResponseTests(TestCase):
    def test_reads_the_user_and_attributes(self):
        identity = cas.parse_validation_response(success("jdoe", mail="j@x.edu"))
        self.assertEqual(identity.username, "jdoe")
        self.assertEqual(identity.attributes, {"mail": "j@x.edu"})

    def test_a_response_without_attributes_is_fine(self):
        body = (
            b'<cas:serviceResponse xmlns:cas="http://www.yale.edu/tp/cas">'
            b"<cas:authenticationSuccess><cas:user>jdoe</cas:user>"
            b"</cas:authenticationSuccess></cas:serviceResponse>"
        )
        self.assertEqual(cas.parse_validation_response(body).username, "jdoe")

    def test_an_empty_user_is_refused(self):
        self.assertIsNone(cas.parse_validation_response(success("  ")))
