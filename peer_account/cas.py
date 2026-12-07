"""Sign-in through a CAS server, such as SFU's (https://cas.sfu.ca/cas).

Off unless ``CAS_SERVER_URL`` is set. The protocol is small enough to speak
directly rather than through a library:

1. ``/account/cas/login/`` sends the browser to ``<server>/login?service=<callback>``.
2. The person signs in there, with the server's own second factor.
3. The server sends the browser back to the callback with a one-time ticket.
4. The callback asks ``<server>/p3/serviceValidate`` whether the ticket is
   good, over a direct HTTPS request the browser cannot tamper with, and gets
   back the identifier (the computing ID) plus any attributes released to us.

Accounts made here have no password, so the second-factor rule in
``peer_account.mfa`` (which covers password accounts) leaves them alone: the
CAS server has already asked for a factor.
"""

import logging
import re
from dataclasses import dataclass, field
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from django.conf import settings
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction

from .models import FederatedIdentity, Profile

logger = logging.getLogger(__name__)

CAS_NAMESPACE = "{http://www.yale.edu/tp/cas}"

#: Set in the session by a CAS sign-in, so signing out can end the CAS
#: session too. Without that, the next person at a shared lab computer
#: pressing the sign-in button would be let straight back in as the last one.
SESSION_FLAG = "signed_in_with_cas"

#: Where the browser should go after signing in, kept in the session rather
#: than in the service URL: the CAS server checks the service URL against the
#: one registered for Agora, so it has to be the same every time.
NEXT_SESSION_KEY = "cas_next"

VALIDATE_TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 256 * 1024
MAX_TICKET_LENGTH = 256

# Attribute names that different CAS servers use for the same thing. Only
# used when the server releases them; none of them is required.
_FIRST_NAME_ATTRIBUTES = ("givenName", "firstName", "first_name")
_LAST_NAME_ATTRIBUTES = ("sn", "surname", "lastName", "last_name")
_EMAIL_ATTRIBUTES = ("mail", "email")


@dataclass
class CasIdentity:
    username: str
    attributes: dict = field(default_factory=dict)

    def first(self, names):
        for name in names:
            value = (self.attributes.get(name) or "").strip()
            if value:
                return value
        return ""


def server_url():
    return (getattr(settings, "CAS_SERVER_URL", "") or "").strip().rstrip("/")


def enabled():
    return bool(server_url())


def login_url(service):
    return f"{server_url()}/login?{urlencode({'service': service})}"


def logout_url(service):
    return f"{server_url()}/logout?{urlencode({'service': service})}"


def validate(service, ticket):
    """The identity the server vouches for with this ticket, or None.

    A ticket is good for one validation only, so a replayed or forged one
    fails here. Every failure is logged and returned as None: the person is
    sent back to the sign-in page either way, and the log says why.
    """
    if not ticket or len(ticket) > MAX_TICKET_LENGTH:
        return None
    query = urlencode({"service": service, "ticket": ticket})
    request = Request(
        f"{server_url()}/p3/serviceValidate?{query}",
        headers={"Accept": "application/xml"},
    )
    try:
        with urlopen(request, timeout=VALIDATE_TIMEOUT_SECONDS) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except (URLError, OSError) as error:
        logger.warning("CAS ticket validation could not reach the server: %s", error)
        return None
    if len(body) > MAX_RESPONSE_BYTES:
        logger.warning("CAS ticket validation response was too large")
        return None
    return parse_validation_response(body)


def parse_validation_response(body):
    """Read a CAS 2/3 serviceValidate response."""
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as error:
        logger.warning("CAS ticket validation returned unreadable XML: %s", error)
        return None

    success = root.find(f"{CAS_NAMESPACE}authenticationSuccess")
    if success is None:
        failure = root.find(f"{CAS_NAMESPACE}authenticationFailure")
        if failure is not None:
            logger.warning(
                "CAS rejected the ticket: %s %s",
                failure.get("code", "UNKNOWN"),
                (failure.text or "").strip(),
            )
        else:
            logger.warning("CAS ticket validation returned neither success nor failure")
        return None

    username = (success.findtext(f"{CAS_NAMESPACE}user") or "").strip()
    if not username:
        logger.warning("CAS ticket validation succeeded without naming a user")
        return None

    attributes = {}
    container = success.find(f"{CAS_NAMESPACE}attributes")
    if container is not None:
        for element in container:
            name = element.tag.removeprefix(CAS_NAMESPACE)
            # A multi-valued attribute repeats its element; the first wins.
            attributes.setdefault(name, (element.text or "").strip())
    return CasIdentity(username=username, attributes=attributes)


def _username_base(identifier):
    """The identifier with only the characters a Django username allows."""
    return re.sub(r"[^A-Za-z0-9_.@+-]", "", identifier)[:140]


def _free_username(identifier):
    """The computing ID itself, or the first free ``<id>-2``, ``<id>-3``...

    Case-insensitive, like the signup form's own check, because older data
    holds names that differ only in case. A local account that already uses
    the name keeps it; the CAS account takes a suffixed one instead.
    """
    base = _username_base(identifier)
    if not base:
        return None
    candidates = [base] + [f"{base}-{n}" for n in range(2, 100)]
    for candidate in candidates:
        if not User.objects.filter(username__iexact=candidate).exists():
            return candidate
    return None


def _student_number(identity):
    """The student number the server released, or "" if it released none.

    Read from the attribute named by ``CAS_STUDENT_ID_ATTRIBUTE``. Staff have
    no student number, so its absence is normal, not an error.
    """
    name = (getattr(settings, "CAS_STUDENT_ID_ATTRIBUTE", "") or "").strip()
    if not name:
        return ""
    return _username_base(identity.attributes.get(name) or "")


def _store_student_number(user, student_number):
    """Record the student number on the account's profile.

    Done on every sign-in, not only the first, so accounts made before the
    server started releasing the number pick it up the next time they sign
    in. A sign-in that carries no number leaves a stored one alone. A number
    already on another profile is not moved: that profile is somebody
    else's, and this sign-in has no claim to it.

    A queryset update rather than ``profile.save()``, so it cannot write a
    stale cached copy of the rest of the profile back over the row.
    """
    if not student_number:
        return
    profiles = Profile.objects.filter(user=user)
    if profiles.filter(student_number=student_number).exists():
        return
    clash = (
        Profile.objects.filter(student_number=student_number)
        .exclude(user=user)
        .exists()
    )
    if not clash:
        try:
            with transaction.atomic():
                profiles.update(student_number=student_number)
            return
        except IntegrityError:
            pass  # another account took it in between
    logger.warning(
        "A CAS sign-in's student number is already on another account; "
        "not recording it",
        extra={"user_id": user.pk},
    )


def resolve_user(identity):
    """The account for this identity, and whether it was made just now.

    A first sign-in always makes a new account. It is never merged into an
    existing one by username or email, because those were typed in by
    whoever signed up and nothing checked they belong to that person.

    The account is found by computing ID, which never changes, and its
    username is that computing ID (or ``<id>-2`` when a password account
    already has the name). The student number, when the server releases
    one, goes on the profile.
    """
    issuer = server_url()
    subject = identity.username.casefold()
    student_number = _student_number(identity)
    with transaction.atomic():
        link = (
            FederatedIdentity.objects.select_for_update()
            .select_related("user")
            .filter(issuer=issuer, subject=subject)
            .first()
        )
        if link is not None:
            if not link.user.is_active:
                raise PermissionError("This account has been disabled")
            _store_student_number(link.user, student_number)
            return link.user, False

        username = _free_username(subject)
        if username is None:
            raise PermissionError("Could not allocate a username")

        email = identity.first(_EMAIL_ATTRIBUTES)
        domain = (getattr(settings, "CAS_EMAIL_DOMAIN", "") or "").strip().lstrip("@")
        if not email and domain:
            email = f"{subject}@{domain}"

        user = User(
            username=username,
            email=email[:254],
            first_name=identity.first(_FIRST_NAME_ATTRIBUTES)[:150],
            last_name=identity.first(_LAST_NAME_ATTRIBUTES)[:150],
        )
        user.set_unusable_password()
        try:
            # A savepoint, so losing a race with a second tab signing the same
            # person in for the first time leaves the outer transaction usable.
            with transaction.atomic():
                user.save()
                FederatedIdentity.objects.create(
                    user=user, issuer=issuer, subject=subject
                )
        except IntegrityError:
            link = (
                FederatedIdentity.objects.select_related("user")
                .filter(issuer=issuer, subject=subject)
                .first()
            )
            if link is None:
                # The username was taken in between, by somebody else.
                raise PermissionError("Username conflict; signing in again will work")
            return link.user, False
        _store_student_number(user, student_number)
        logger.info(
            "Created an account from a CAS sign-in",
            extra={"user_id": user.pk},
        )
        return user, True
