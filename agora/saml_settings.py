"""SAML settings for UBC sign-in (CWL), loaded only when
``SAML2_INTEGRATION_ENABLED`` is on.

The identity provider defaults to UBC's. Each value can be overridden from
the environment for a test provider, but the security block below is written
for what UBC's provider sends and should only change with it.
"""

import os

from django.core.exceptions import ImproperlyConfigured


def _secret_or_file(value_name, file_name):
    value = os.environ.get(value_name)
    if value:
        return value.replace("\\n", "\n")
    path = os.environ.get(file_name)
    if path:
        try:
            with open(path, "r", encoding="utf-8") as material_file:
                return material_file.read()
        except OSError as exc:
            raise ImproperlyConfigured(f"Unable to read {file_name}: {exc}") from exc
    raise ImproperlyConfigured(f"Set {value_name} or {file_name} when SAML is enabled.")


SAML_SP_PUBLIC_CERT = _secret_or_file("SAML_SP_PUBLIC_CERT", "SAML_SP_PUBLIC_CERT_FILE")
SAML_SP_PRIVATE_KEY = _secret_or_file("SAML_SP_PRIVATE_KEY", "SAML_SP_PRIVATE_KEY_FILE")
SAML_IDP_PUBLIC_CERT = _secret_or_file("SAML_IDP_PUBLIC_CERT", "SAML_IDP_PUBLIC_CERT_FILE")

# This server's entity ID, as registered with the provider. The assertion
# consumer and single logout URLs below are built from it, and they are the
# ones UBC has on file, so they keep main's paths exactly.
SAML_ENTITY_ID = os.environ.get("SAML_ENTITY_ID", "https://agora.students.cs.ubc.ca/")
if not SAML_ENTITY_ID.endswith("/"):
    SAML_ENTITY_ID += "/"

SAML_IDP_ENTITY_ID = os.environ.get("SAML_IDP_ENTITY_ID", "https://authentication.ubc.ca")
SAML_IDP_SSO_URL = os.environ.get(
    "SAML_IDP_SSO_URL", "https://authentication.ubc.ca/idp/profile/SAML2/Redirect/SSO"
)
SAML_IDP_SLO_URL = os.environ.get(
    "SAML_IDP_SLO_URL", "https://authentication.ubc.ca/idp/profile/Logout"
)

# The one provider Agora knows; its key appears in the sign-in URL.
SAML_DEFAULT_PROVIDER = "ubc-ca"

SAML_CONTACTS = {
    "technical": {
        "given_name": os.environ.get("SAML_TECHNICAL_CONTACT_NAME", "Agora support"),
        "email_address": os.environ.get(
            "SAML_TECHNICAL_CONTACT_EMAIL", "agora.help@ubc.ca"
        ),
    },
    "support": {
        "given_name": os.environ.get("SAML_SUPPORT_CONTACT_NAME", "Agora support"),
        "email_address": os.environ.get(
            "SAML_SUPPORT_CONTACT_EMAIL", "agora.help@ubc.ca"
        ),
    },
}

# The attributes the assertion consumer reads, by their URN. The student
# number is released for students only; the CWL (uid) for everyone.
SAML_ATTRIBUTE_CWL = "urn:oid:0.9.2342.19200300.100.1.1"
SAML_ATTRIBUTE_STUDENT_NUMBER = "urn:mace:dir:attribute-def:ubcEduStudentNumber"
SAML_ATTRIBUTE_FIRST_NAME = "urn:oid:2.5.4.42"
SAML_ATTRIBUTE_LAST_NAME = "urn:oid:2.5.4.4"
SAML_ATTRIBUTE_EMAIL = "urn:oid:0.9.2342.19200300.100.1.3"

SAML_PROVIDERS = {
    SAML_DEFAULT_PROVIDER: {
        "strict": True,
        "debug": False,
        "custom_base_path": "",
        "sp": {
            "entityId": SAML_ENTITY_ID,
            "assertionConsumerService": {
                "url": SAML_ENTITY_ID + "sso/saml/?acs",
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
            },
            "singleLogoutService": {
                "url": SAML_ENTITY_ID + "sso/saml/?sls",
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
            },
            "NameIDFormat": "urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified",
            "x509cert": SAML_SP_PUBLIC_CERT,
            "privateKey": SAML_SP_PRIVATE_KEY,
        },
        "idp": {
            "entityId": SAML_IDP_ENTITY_ID,
            "singleSignOnService": {
                "url": SAML_IDP_SSO_URL,
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
            },
            "singleLogoutService": {
                "url": SAML_IDP_SLO_URL,
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
            },
            "x509cert": SAML_IDP_PUBLIC_CERT,
        },
        "organization": {
            "en-US": {
                "name": "Agora",
                "displayname": "Agora",
                "url": SAML_ENTITY_ID,
            }
        },
        "contact_person": SAML_CONTACTS,
        "security": {
            "nameIdEncrypted": False,
            "authnRequestsSigned": True,
            "logoutRequestSigned": True,
            "logoutResponseSigned": False,
            "signMetadata": False,
            # UBC signs the Response and encrypts the Assertion inside
            # it; it does not sign that Assertion separately. Requiring
            # both refuses every real assertion with "The Assertion of the
            # Response is not signed and the SP require it". Requiring the
            # message signature keeps the guarantee that matters: the
            # Response, and the encrypted Assertion it carries, is signed
            # by the provider and cannot be substituted. Do not raise
            # wantAssertionsSigned without confirming the provider signs
            # assertions.
            "wantMessagesSigned": True,
            "wantAssertionsSigned": False,
            "wantAttributeStatement": True,
            "wantNameId": True,
            "wantNameIdEncrypted": False,
            "wantAssertionsEncrypted": True,
            "rejectUnsolicitedResponsesWithInResponseTo": True,
            "signatureAlgorithm": "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256",
            "digestAlgorithm": "http://www.w3.org/2001/04/xmlenc#sha256",
        },
    }
}
