# peer_account/models.py
from django.conf import settings
from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver

class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    photo = models.ImageField(upload_to='profile_photos/', null=True, blank=True)
    # A CWL an administrator has verified belongs to this account, recorded
    # with ``link_saml_identity`` before its holder first signs in with it.
    # Only read by the SAML resolver, and only once the account's password
    # is retired; after that sign-in the FederatedIdentity row decides.
    cwl = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        help_text="CWL identifier from SAML login",
    )

    # The name this person is called, as opposed to the name on their account.
    # Kept apart from User.first_name/last_name on purpose: those identify the
    # person to their instructors and are not theirs to edit, while this is
    # what the class sees when they are called on.
    preferred_first_name = models.CharField(
        "Preferred first name", max_length=60, blank=True, default=""
    )
    preferred_last_name = models.CharField(
        "Preferred last name", max_length=60, blank=True, default=""
    )

    # The institution's student number, blank for anyone without one. Only
    # the institution's sign-in sets it; no form lets anybody edit it: it is
    # the institution's record of who this is, not the person's own.
    student_number = models.CharField(
        "Student number", max_length=32, blank=True, default=""
    )

    # When this person agreed to the terms on the course list, or None if
    # they have not. The terms prompt opens until this is set. It used to open
    # only while the account had no first name, so anyone whose name came from
    # the institution's sign-in never saw the terms at all.
    terms_accepted_at = models.DateTimeField(
        "Terms accepted at", null=True, blank=True
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("student_number",),
                condition=~models.Q(student_number=""),
                name="unique_profile_student_number",
            )
        ]

    def display_name(self):
        """What to call this person, falling back to the registrar's name."""
        first = (self.preferred_first_name or self.user.first_name or "").strip()
        last = (self.preferred_last_name or self.user.last_name or "").strip()
        return " ".join(part for part in (first, last) if part)

    def __str__(self):
        return f"{self.user.username}'s profile"

    @property
    def computing_id(self):
        """The CAS identifier this account signs in with, or "" if none."""
        return (
            FederatedIdentity.objects.filter(user_id=self.user_id)
            .values_list("subject", flat=True)
            .first()
            or ""
        )


class FederatedIdentity(models.Model):
    """The account a central sign-in (CAS or SAML) identity belongs to.

    Bound once, when that identity first signs in, and looked up by
    (issuer, subject) from then on -- never by username or email. Both of
    those can be chosen by whoever signs up first, so matching on them would
    hand somebody's computing ID to an account a stranger registered with
    that name.
    """

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="federated_identity",
    )
    # The CAS server's URL, or the SAML provider's entity ID, so identities
    # from two servers never collide.
    issuer = models.CharField(max_length=255)
    # The identifier the server vouches for: an SFU computing ID, casefolded,
    # or a UBC CWL as the provider released it.
    subject = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("issuer", "subject"),
                name="unique_federated_issuer_subject",
            )
        ]

    def __str__(self):
        return f"{self.subject} at {self.issuer}"

    @property
    def label(self):
        """What the institution calls this identifier, e.g. "CWL"."""
        if self.issuer and self.issuer == getattr(settings, "SAML_IDP_ENTITY_ID", ""):
            return getattr(settings, "SAML_ID_LABEL", "") or "Institution ID"
        return "Computing ID"


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, raw=False, **kwargs):
    # `raw` marks a save that is replaying serialised data, where the fixture
    # supplies its own Profile rows. Creating one here collides with them on
    # the one-to-one constraint and aborts the whole load.
    if raw or not created:
        return
    Profile.objects.create(user=instance)


# There used to be a second post_save receiver here, save_user_profile, whose
# whole body was ``instance.profile.save()``. Accessing ``instance.profile``
# caches it on the user, so any later ``user.save()`` wrote that cached copy
# back over the row, silently dropping fields written in between by a
# queryset update. Nothing depended on the write: a profile is created above
# when the user is, and the edit page saves its own form. So it is gone.
