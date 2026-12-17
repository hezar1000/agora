"""Signing in with a UBC CWL through SAML.

UBC's identity provider is never contacted. The resolver is tested directly,
and the views get a stand-in for python3-saml's ``OneLogin_Saml2_Auth`` that
answers the way the provider's signed responses are read.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.http import HttpResponseRedirect
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from peer_account import saml
from peer_account.models import FederatedIdentity, Profile

UBC = "https://authentication.ubc.ca"
SSO_URL = f"{UBC}/idp/profile/SAML2/Redirect/SSO"

CWL = "urn:oid:0.9.2342.19200300.100.1.1"
STUDENT_NUMBER = "urn:mace:dir:attribute-def:ubcEduStudentNumber"
FIRST_NAME = "urn:oid:2.5.4.42"
LAST_NAME = "urn:oid:2.5.4.4"
EMAIL = "urn:oid:0.9.2342.19200300.100.1.3"

SAML_ON = dict(
    SAML2_INTEGRATION_ENABLED=True,
    SAML_DEFAULT_PROVIDER="ubc-ca",
    SAML_ENTITY_ID="https://agora.example.edu/",
    SAML_IDP_ENTITY_ID=UBC,
    SAML_PROVIDERS={"ubc-ca": {"idp": {"entityId": UBC}}},
    SAML_ATTRIBUTE_CWL=CWL,
    SAML_ATTRIBUTE_STUDENT_NUMBER=STUDENT_NUMBER,
    SAML_ATTRIBUTE_FIRST_NAME=FIRST_NAME,
    SAML_ATTRIBUTE_LAST_NAME=LAST_NAME,
    SAML_ATTRIBUTE_EMAIL=EMAIL,
    SAML_LOGIN_LABEL="Log in with CWL",
    SAML_ID_LABEL="CWL",
    MFA_ENFORCED=True,
)


class FakeAuth:
    """What the views ask of OneLogin_Saml2_Auth, with a canned answer."""

    def __init__(self, attributes=None, errors=(), name_id="transient-1"):
        self.attributes = attributes or {}
        self.errors = list(errors)
        self.name_id = name_id
        self.logout_called_with = None

    # Sign-in
    def login(self, return_to=None):
        self.return_to = return_to
        return SSO_URL + "?SAMLRequest=abc"

    def get_last_request_id(self):
        return "ONELOGIN_request"

    def process_response(self, request_id=None):
        self.request_id = request_id

    def get_errors(self):
        return self.errors

    def get_last_error_reason(self):
        return "reason" if self.errors else None

    def is_authenticated(self):
        return not self.errors

    def get_attributes(self):
        return self.attributes

    def get_nameid(self):
        return self.name_id

    def get_session_index(self):
        return "session-1"

    # Sign-out
    def logout(self, **kwargs):
        self.logout_called_with = kwargs
        return f"{UBC}/idp/profile/Logout?SAMLRequest=xyz"


def assertion(cwl="astudent", student_number="", first="Ada", last="Lovelace",
              email="ada@student.ubc.ca"):
    attributes = {CWL: [cwl], FIRST_NAME: [first], LAST_NAME: [last], EMAIL: [email]}
    if student_number:
        attributes[STUDENT_NUMBER] = [student_number]
    return attributes


def resolve(**kwargs):
    kwargs.setdefault("student_number", "")
    return saml._resolve_saml_user(issuer=UBC, **kwargs)


# The resolver -------------------------------------------------------------


class IdentityBindingTests(TestCase):
    """UBC issues a transient NameID and releases the student number to
    students only. Binding on the NameID refuses every returning user on
    their second sign-in; requiring the student number refuses all staff."""

    def test_a_returning_user_keeps_one_identity(self):
        first, created = resolve(student_number="12345678", cwl="astudent")
        second, created_again = resolve(student_number="12345678", cwl="astudent")

        self.assertEqual(first, second)
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(FederatedIdentity.objects.get(user=first).subject, "astudent")

    def test_a_student_account_is_named_by_student_number(self):
        user, _ = resolve(student_number="12345678", cwl="astudent")
        self.assertEqual(user.username, "12345678")
        self.assertEqual(Profile.objects.get(user=user).student_number, "12345678")

    def test_staff_without_a_student_number_can_sign_in(self):
        user, _ = resolve(cwl="instrb")

        self.assertEqual(user.username, "instrb")
        self.assertFalse(user.has_usable_password())

    def test_a_signed_student_number_adopts_a_pre_sso_password_account(self):
        User.objects.create_user(username="12345678", password="pre-sso")

        user, _ = resolve(student_number="12345678", cwl="astudent")

        user.refresh_from_db()
        self.assertEqual(user.username, "12345678")
        self.assertFalse(user.has_usable_password())

    def test_a_student_number_on_a_profile_adopts_that_account(self):
        holder = User.objects.create_user(username="someone")
        holder.set_unusable_password()
        holder.save()
        Profile.objects.filter(user=holder).update(student_number="12345678")

        user, _ = resolve(student_number="12345678", cwl="astudent")

        self.assertEqual(user.pk, holder.pk)

    def test_a_student_number_never_takes_over_another_sso_account(self):
        other, _ = resolve(student_number="12345678", cwl="first")
        with self.assertRaises(PermissionError):
            resolve(student_number="12345678", cwl="second")
        self.assertEqual(FederatedIdentity.objects.get(user=other).subject, "first")

    def test_a_claimable_cwl_does_not_adopt_a_password_account(self):
        target = User.objects.create_user(username="attacker-cwl", password="local")

        resolved, _ = resolve(cwl="attacker-cwl")

        # The account keeps its password and its rows; the assertion gets a
        # fresh one. It is renamed, which costs it a label and nothing else.
        self.assertNotEqual(resolved.pk, target.pk)
        target.refresh_from_db()
        self.assertTrue(target.has_usable_password())
        self.assertEqual(target.username, "attacker-cwl-2")

    def test_a_disabled_account_is_refused(self):
        user, _ = resolve(cwl="gone")
        User.objects.filter(pk=user.pk).update(is_active=False)
        with self.assertRaises(PermissionError):
            resolve(cwl="gone")

    def test_an_sso_account_is_never_displaced(self):
        incumbent, _ = resolve(cwl="shared")
        with self.assertRaises(PermissionError):
            saml._resolve_saml_user(issuer="https://other-idp.example", student_number="", cwl="shared")
        incumbent.refresh_from_db()
        self.assertEqual(incumbent.username, "shared")


class LegacyStaffLinkingTests(TestCase):
    """Instructor accounts that predate SSO carry a password, so reaching one
    requires an administrator-recorded link."""

    def _instructor(self, username):
        return User.objects.create_user(username=username, password="pre-sso")

    def test_an_unlinked_instructor_still_gets_in_under_their_cwl(self):
        legacy = self._instructor("instrb")

        resolved, _ = resolve(cwl="instrb")

        self.assertNotEqual(resolved.pk, legacy.pk)
        self.assertEqual(resolved.username, "instrb")
        legacy.refresh_from_db()
        self.assertEqual(legacy.username, "instrb-2")
        self.assertTrue(legacy.has_usable_password())

    def test_linking_lets_the_instructor_reach_their_own_account(self):
        instructor = self._instructor("PatSampleton")
        call_command("link_saml_identity", username="PatSampleton", cwl="pat", stdout=open(os.devnull, "w"))

        resolved, _ = resolve(cwl="pat")

        self.assertEqual(resolved.pk, instructor.pk)
        self.assertFalse(resolved.has_usable_password())

    def test_a_link_survives_the_second_sign_in(self):
        instructor = self._instructor("instrg")
        call_command("link_saml_identity", username="instrg", cwl="instrg", stdout=open(os.devnull, "w"))

        first, _ = resolve(cwl="instrg")
        second, _ = resolve(cwl="instrg")

        self.assertEqual(first.pk, instructor.pk)
        self.assertEqual(second.pk, instructor.pk)
        self.assertEqual(FederatedIdentity.objects.filter(user=instructor).count(), 1)

    def test_a_staged_link_with_a_password_is_refused(self):
        self._instructor("instrk")
        call_command("link_saml_identity", username="instrk", cwl="instrk",
                     keep_password=True, stdout=open(os.devnull, "w"))
        with self.assertRaises(PermissionError):
            resolve(cwl="instrk")

    def test_linking_refuses_a_cwl_already_recorded_elsewhere(self):
        self._instructor("dsample")
        self._instructor("instrd")
        call_command("link_saml_identity", username="dsample", cwl="instrd", stdout=open(os.devnull, "w"))

        with self.assertRaises(CommandError):
            call_command("link_saml_identity", username="instrd", cwl="instrd")

    def test_a_linked_account_cannot_reset_a_password_by_email(self):
        user = self._instructor("instre")
        user.email = "instre@ubc.ca"
        user.save()
        call_command("link_saml_identity", username="instre", cwl="instre", stdout=open(os.devnull, "w"))

        self.client.post(reverse("account:password_reset"), {"email": "instre@ubc.ca"})
        self.assertEqual(len(mail.outbox), 0)


# The views ----------------------------------------------------------------


@override_settings(**SAML_ON)
class SamlSignInTests(TestCase):
    def sign_in(self, attributes=None, errors=(), relay_state=None):
        fake = FakeAuth(attributes if attributes is not None else assertion(), errors)
        data = {"SAMLResponse": "signed"}
        if relay_state:
            data["RelayState"] = relay_state
        with mock.patch("peer_account.saml._saml_auth", return_value=fake):
            return self.client.post("/sso/saml/?acs", data), fake

    def test_the_sign_in_page_offers_cwl_first(self):
        page = self.client.get(reverse("account:login")).content.decode()
        self.assertIn('id="saml-sign-in"', page)
        self.assertIn("Log in with CWL", page)
        self.assertIn('action="/sso/custom_saml/login/ubc-ca/"', page)
        self.assertIn('id="password-sign-in"', page)
        self.assertNotIn('id="cas-sign-in"', page)
        self.assertLess(page.index('id="saml-sign-in"'), page.index('id="password-sign-in"'))

    def test_the_password_form_is_one_click_away(self):
        page = self.client.get(reverse("account:login"), {"with": "password"}).content.decode()
        self.assertIn('id="login-form"', page)
        self.assertNotIn('id="saml-sign-in"', page)

    @override_settings(SAML2_INTEGRATION_ENABLED=False)
    def test_without_saml_the_page_is_just_the_password_form(self):
        page = self.client.get(reverse("account:login")).content.decode()
        self.assertIn('id="login-form"', page)
        self.assertNotIn('id="saml-sign-in"', page)

    @override_settings(SAML2_INTEGRATION_ENABLED=False)
    def test_without_saml_the_endpoints_are_gone(self):
        self.assertEqual(self.client.post("/sso/saml/?acs").status_code, 404)
        self.assertEqual(self.client.post("/sso/custom_saml/login/ubc-ca/").status_code, 404)

    def test_the_button_redirects_to_the_provider_and_keeps_the_request_id(self):
        fake = FakeAuth()
        with mock.patch("peer_account.saml._saml_auth", return_value=fake):
            response = self.client.post("/sso/custom_saml/login/ubc-ca/", {"next": "/course/list/"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(SSO_URL))
        self.assertIn(saml.SAML_TRANSACTION_COOKIE, response.cookies)
        self.assertEqual(fake.return_to, "/course/list/")

    def test_signing_in_cannot_be_started_by_get(self):
        self.assertEqual(self.client.get("/sso/custom_saml/login/ubc-ca/").status_code, 405)
        self.assertEqual(self.client.get("/sso/saml/?login").status_code, 405)

    def test_an_unknown_provider_is_not_found(self):
        self.assertEqual(self.client.post("/sso/custom_saml/login/elsewhere/").status_code, 404)

    def test_a_good_response_signs_in_and_fills_in_the_name(self):
        response, _ = self.sign_in(assertion(student_number="12345678"))
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="12345678")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertEqual((user.first_name, user.last_name, user.email), ("Ada", "Lovelace", "ada@student.ubc.ca"))
        self.assertTrue(self.client.session[saml.SESSION_FLAG])

    def test_it_goes_to_the_relay_state_if_it_is_local(self):
        response, _ = self.sign_in(relay_state="/course/list/")
        self.assertEqual(response["Location"], "/course/list/")
        response, _ = self.sign_in(relay_state="https://evil.example/")
        self.assertEqual(response["Location"], saml.DEFAULT_DESTINATION)

    def test_a_rejected_response_signs_nobody_in(self):
        response, _ = self.sign_in(errors=["invalid_response"])
        self.assertEqual(response["Location"], reverse("account:login") + "?error=saml")
        self.assertNotIn("_auth_user_id", self.client.session)
        page = self.client.get(response["Location"]).content.decode()
        self.assertIn("sign you in that way", page)

    def test_a_response_without_a_cwl_signs_nobody_in(self):
        attributes = assertion()
        del attributes[CWL]
        response, _ = self.sign_in(attributes)
        self.assertEqual(response["Location"], reverse("account:login") + "?error=saml")
        self.assertFalse(User.objects.exists())

    def test_a_conflict_says_an_administrator_must_link_it(self):
        other, _ = resolve(student_number="12345678", cwl="first")
        response, _ = self.sign_in(assertion(cwl="second", student_number="12345678"))
        self.assertEqual(response["Location"], reverse("account:login") + "?error=saml_conflict")
        page = self.client.get(response["Location"]).content.decode()
        self.assertIn("linked by an administrator", page)

    def test_a_cwl_account_is_not_asked_for_agoras_second_factor(self):
        self.sign_in()
        self.assertEqual(self.client.get(reverse("course:list")).status_code, 200)

    def test_the_sso_paths_are_open_to_a_password_account_without_a_factor(self):
        local = User.objects.create_user("local", "l@example.edu", "a-long-password")
        self.client.force_login(local)
        # Held at enrolment everywhere else...
        self.assertIn(reverse("account:mfa_setup"), self.client.get(reverse("course:list"))["Location"])
        # ...but free to switch to CWL.
        with mock.patch("peer_account.saml._saml_auth", return_value=FakeAuth()):
            response = self.client.post("/sso/custom_saml/login/ubc-ca/")
        self.assertTrue(response["Location"].startswith(SSO_URL))

    def test_signing_out_goes_through_the_provider(self):
        self.sign_in()
        fake = FakeAuth()
        with mock.patch("peer_account.saml._saml_auth", return_value=fake):
            response = self.client.post(reverse("account:logout"))
        self.assertTrue(response["Location"].startswith(f"{UBC}/idp/profile/Logout"))
        self.assertEqual(fake.logout_called_with["name_id"], "transient-1")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_a_password_sign_out_stays_on_agora(self):
        local = User.objects.create_user("local", "l@example.edu", "a-long-password")
        with override_settings(MFA_ENFORCED=False):
            self.client.force_login(local)
            response = self.client.post(reverse("account:logout"))
        self.assertEqual(response["Location"], "/")

    def test_password_reset_does_not_give_a_cwl_account_a_password(self):
        self.sign_in()
        with mock.patch("peer_account.saml._saml_auth", return_value=FakeAuth()):
            self.client.post(reverse("account:logout"))
        self.client.post(reverse("account:password_reset"), {"email": "ada@student.ubc.ca"})
        self.assertEqual(len(mail.outbox), 0)

    def test_the_profile_calls_the_identifier_a_cwl(self):
        self.sign_in(assertion(student_number="12345678"))
        user = User.objects.get(username="12345678")
        page = self.client.get(reverse("account:edit", kwargs={"uid": user.pk})).content.decode()
        self.assertIn('<label for="id_computing_id">CWL:</label>', page)
        self.assertNotIn("Computing ID", page)
        page = self.client.get(reverse("account:view", kwargs={"uid": user.pk})).content.decode()
        self.assertIn("<dt>CWL</dt>", page)


# Protocol details ---------------------------------------------------------


class SamlDestinationUrlTests(TestCase):
    """Strict mode requires the assertion Destination to match our own URL."""

    def _self_url(self, **meta):
        from onelogin.saml2.utils import OneLogin_Saml2_Utils

        request = RequestFactory().post("/sso/saml/?acs")
        request.META["HTTP_HOST"] = "agora.students.cs.ubc.ca"
        request.META["SERVER_PORT"] = "8000"
        request.META.update(meta)
        with override_settings(
            ALLOWED_HOSTS=["agora.students.cs.ubc.ca"],
            SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
        ):
            return OneLogin_Saml2_Utils.get_self_url_no_query(saml._build_saml_req(request))

    def test_the_application_port_never_reaches_the_destination_url(self):
        url = self._self_url(HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(url, "https://agora.students.cs.ubc.ca/sso/saml/")

    def test_an_explicit_forwarded_port_is_honoured(self):
        self.assertEqual(
            self._self_url(HTTP_X_FORWARDED_PROTO="https", HTTP_X_FORWARDED_PORT="443"),
            "https://agora.students.cs.ubc.ca/sso/saml/",
        )


class SamlCrossSiteTransactionTests(TestCase):
    """The provider returns the assertion by cross-site POST."""

    def test_the_correlation_cookie_can_cross_sites(self):
        with override_settings(SESSION_COOKIE_SECURE=True):
            response = saml._store_saml_request_id(HttpResponseRedirect("/"), "req-1")
        cookie = response.cookies[saml.SAML_TRANSACTION_COOKIE]
        self.assertEqual(cookie["samesite"], "None")
        self.assertTrue(cookie["secure"])
        self.assertTrue(cookie["httponly"])

    def test_the_session_cookie_itself_stays_lax(self):
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")

    def test_a_round_trip_recovers_the_request_id(self):
        with override_settings(SESSION_COOKIE_SECURE=True):
            response = saml._store_saml_request_id(HttpResponseRedirect("/"), "req-1")
        request = RequestFactory().post("/sso/saml/?acs")
        request.COOKIES["saml_txn"] = response.cookies["saml_txn"].value
        self.assertEqual(saml._read_saml_request_id(request), "req-1")

    def test_a_tampered_cookie_is_refused(self):
        request = RequestFactory().post("/sso/saml/?acs")
        request.COOKIES["saml_txn"] = "not-a-valid-signed-value"
        self.assertIsNone(saml._read_saml_request_id(request))

    @override_settings(**SAML_ON)
    def test_the_consumer_reads_it(self):
        fake = FakeAuth(assertion())
        with override_settings(SESSION_COOKIE_SECURE=True):
            cookie = saml._store_saml_request_id(HttpResponseRedirect("/"), "req-7").cookies["saml_txn"].value
        self.client.cookies["saml_txn"] = cookie
        with mock.patch("peer_account.saml._saml_auth", return_value=fake):
            self.client.post("/sso/saml/?acs", {"SAMLResponse": "signed"})
        self.assertEqual(fake.request_id, "req-7")


class SamlSignatureRequirementTests(SimpleTestCase):
    """A signature is still required, matching what the provider sends."""

    def _source(self):
        return (Path(settings.BASE_DIR) / "agora" / "saml_settings.py").read_text(encoding="utf-8")

    def test_the_response_signature_is_still_required(self):
        self.assertIn('"wantMessagesSigned": True', self._source())

    def test_assertions_stay_encrypted(self):
        self.assertIn('"wantAssertionsEncrypted": True', self._source())

    def test_assertion_signing_is_not_demanded_of_this_provider(self):
        self.assertIn('"wantAssertionsSigned": False', self._source())

    def test_the_registered_urls_are_unchanged(self):
        source = self._source()
        self.assertIn('SAML_ENTITY_ID + "sso/saml/?acs"', source)
        self.assertIn('SAML_ENTITY_ID + "sso/saml/?sls"', source)


class SamlFormActionPolicyTests(SimpleTestCase):
    """form-action is enforced against redirect targets, so the provider's
    origin has to be allowed or the CWL button silently does nothing."""

    def _form_action(self, **overrides):
        with tempfile.TemporaryDirectory() as folder:
            cert = os.path.join(folder, "placeholder.pem")
            Path(cert).write_text("placeholder", encoding="utf-8")
            env = dict(os.environ)
            env.update({
                "DJANGO_ALLOW_INSECURE_LOCAL_DEFAULTS": "1",
                "DJANGO_SETTINGS_MODULE": "agora.settings",
                "SAML2_INTEGRATION_ENABLED": "1",
                "SAML_SP_PUBLIC_CERT_FILE": cert,
                "SAML_SP_PRIVATE_KEY_FILE": cert,
                "SAML_IDP_PUBLIC_CERT_FILE": cert,
            })
            env.update(overrides)
            result = subprocess.run(
                [sys.executable, "-c",
                 "import django; django.setup();"
                 "from django.conf import settings;"
                 "print(settings.CONTENT_SECURITY_POLICY)"],
                capture_output=True, text=True, env=env, cwd=str(settings.BASE_DIR),
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        for directive in result.stdout.strip().split("; "):
            if directive.startswith("form-action "):
                return directive
        self.fail("no form-action directive")

    def test_the_provider_may_receive_the_sign_in_redirect(self):
        directive = self._form_action()
        self.assertIn("'self'", directive)
        self.assertIn(UBC, directive)

    def test_only_the_origin_is_allowed_not_the_path(self):
        self.assertNotIn("/idp/profile", self._form_action())

    def test_without_saml_the_policy_stays_closed(self):
        self.assertEqual(
            self._form_action(SAML2_INTEGRATION_ENABLED="0", CAS_SERVER_URL=""),
            "form-action 'self'",
        )
