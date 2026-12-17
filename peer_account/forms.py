# peer_account/forms.py
from django import forms
from django.forms import ModelForm
from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.password_validation import validate_password
from PIL import Image, UnidentifiedImageError
import re
from .models import FederatedIdentity, Profile

class UserForm(ModelForm):
    class Meta:
        model = User
        fields = ["username", "password", "email", "first_name", "last_name"]

    def clean_email(self):
        data = self.cleaned_data["email"].strip()
        if re.match(r"(^[a-zA-Z0-9_.+-]+)@([a-zA-Z0-9-]+\.){1,}[a-zA-Z0-9-.]+$", data) is None:
            raise forms.ValidationError("Email Address Required")
        # One account per email address. Django's password reset mails every
        # account matching the address, so duplicates leave people holding
        # several reset links for different usernames with no way to tell
        # which is which.
        if User.objects.filter(email__iexact=data).exists():
            raise forms.ValidationError(
                "An account with this email already exists. Log in with it, or use "
                "\"Forgotten password? Reset here\" on the login page."
            )
        return data

    def clean_username(self):
        data = self.cleaned_data["username"]
        if re.match("^[a-zA-Z0-9_.]{2,16}$", data) is None:
            raise forms.ValidationError("Student/Employee ID is not correct")
        # Usernames are case-sensitive at login, so "jsmith" and "Jsmith"
        # would be two accounts nobody can tell apart. Refuse the second one
        # rather than relying on the model's case-sensitive uniqueness.
        if User.objects.filter(username__iexact=data).exists():
            raise forms.ValidationError("A user with that username already exists.")
        return data

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        if password:
            # Checked here, not in clean_password, so the validators can
            # compare the password with the rest of what was typed: a
            # password equal to the username used to be accepted.
            candidate = User(
                username=cleaned.get("username", ""),
                email=cleaned.get("email", ""),
                first_name=cleaned.get("first_name", ""),
                last_name=cleaned.get("last_name", ""),
            )
            try:
                validate_password(password, user=candidate)
            except forms.ValidationError as error:
                self.add_error("password", error)
        return cleaned


class UserEditForm(ModelForm):
    class Meta:
        model = User
        fields = ["username", "email", "first_name", "last_name"]

    def __init__(self, *args, **kwargs):
        self.can_edit_identity = kwargs.pop("can_edit_identity", False)
        self.can_edit_email = kwargs.pop("can_edit_email", False)
        super().__init__(*args, **kwargs)
        for field in self.fields:
            self.fields[field].widget.attrs.update({"class": "form-control"})

        identity = (
            FederatedIdentity.objects.filter(user_id=self.instance.pk).first()
            if self.instance.pk
            else None
        )
        self.is_federated_account = identity is not None

        if self.is_federated_account:
            # A CWL account is identified by its CWL and student number,
            # which come from the institution's sign-in. Nobody edits them
            # here, superusers included: the sign-in would only put them back.
            # Disabled fields are shown but never read from the request, so
            # a hand-crafted POST cannot change them either. The username is
            # removed outright, because the CWL stands in for it.
            del self.fields["username"]
            profile = Profile.objects.filter(user_id=self.instance.pk).first()
            help_text = "From your institution's sign-in. It can't be changed here."
            self.fields = {
                "institution_id": forms.CharField(
                    label=identity.label,
                    initial=identity.subject,
                    disabled=True,
                    required=False,
                    help_text=help_text,
                ),
                "student_number": forms.CharField(
                    label="Student number",
                    initial=(profile.student_number if profile else "") or "Not provided",
                    disabled=True,
                    required=False,
                    help_text=help_text,
                ),
                **self.fields,
            }
            for name in ("institution_id", "student_number"):
                self.fields[name].widget.attrs.update({"class": "form-control"})
        elif self.instance.is_staff:
            self.fields["username"].label = "User ID"
            self.fields["username"].help_text = ""
        else:
            self.fields["username"].label = "Student ID"

        # The username is the name a password account signs in with, so
        # renaming an account changes who it answers to. That held for staff
        # accounts too, which this form used to leave editable by anyone
        # allowed to open it. Only a site administrator renames an account.
        # A CWL account has no username field here (it is removed above).
        if not self.can_edit_identity and "username" in self.fields:
            self.fields["username"].disabled = True
            self.fields["username"].help_text = "Please ask a site administrator to revise this identity."

        # The address is where a password reset goes, so changing it is
        # changing who owns the account. An instructor may open this form for
        # anyone in their course; that must not extend to the address.
        if not (self.can_edit_identity or self.can_edit_email):
            self.fields["email"].disabled = True
            self.fields["email"].help_text = (
                "Only the account's owner or a site administrator can change "
                "this address."
            )

        # The name on the account identifies this person to their instructors
        # and is not theirs to change. The name they are called by lives on
        # the profile as a preferred name instead.
        if not self.can_edit_identity:
            for name in ("first_name", "last_name"):
                self.fields[name].disabled = True
            self.fields["first_name"].help_text = (
                "As recorded on your account. To change the name your instructor sees, "
                "set a preferred name below."
            )


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["photo", "preferred_first_name", "preferred_last_name"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.update({"class": "form-control"})
        self.fields["preferred_first_name"].help_text = (
            "The name you are called. Leave both blank to use the name on "
            "your account."
        )
        self.fields["preferred_last_name"].help_text = (
            "This is what your instructor sees when they call on you, and "
            "what appears in the class list. It does not change your student "
            "number or your sign-in."
        )

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if not photo:
            return photo
        if photo.size > 5 * 1024 * 1024:
            raise forms.ValidationError("Profile photos must be 5 MB or smaller.")
        try:
            image = Image.open(photo)
            image.verify()
            photo.seek(0)
            image = Image.open(photo)
            if image.format not in {"JPEG", "PNG", "GIF", "WEBP"}:
                raise forms.ValidationError("Use a JPEG, PNG, GIF, or WebP image.")
            if image.width > 4096 or image.height > 4096:
                raise forms.ValidationError("Profile photos may be at most 4096×4096 pixels.")
        except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError):
            raise forms.ValidationError("The uploaded file is not a valid image.")
        finally:
            photo.seek(0)
        return photo


class HostPasswordResetForm(PasswordResetForm):
    """Build the reset link from the host that served the request.

    Django's default takes the domain from the Sites table, whose shipped row
    is ``example.com``. Production ran with that row for weeks, so every reset
    email that did arrive linked to example.com. ALLOWED_HOSTS already vets
    the Host header, so the request is the one domain that cannot be stale.
    """

    def get_users(self, email):
        """Active accounts with this address, including any with no password.

        Django skips accounts whose password is unusable, on the theory that
        they sign in some other way. Here there is no other way: an account
        without a password (one created by an administrator, or carried over
        from single sign-on) can only get in by setting one through this
        email. Demonstration guests have no address, so they never match.
        """
        email_field = get_user_model().get_email_field_name()
        # Except CWL accounts: they sign in with CWL, and a password set
        # here would only add a second way in that the CWL sign-in's own
        # factor does not guard. Leaving them out also keeps one reset link
        # per address when a CWL account shares its address with an older
        # password account. The same goes for an account an administrator
        # has linked to a CWL (link_saml_identity) that has not signed in
        # with it yet: a password set here would make the CWL sign-in refuse
        # it.
        users = get_user_model()._default_manager.filter(
            **{f"{email_field}__iexact": email, "is_active": True},
            federated_identity__isnull=True,
        ).exclude(profile__cwl__gt="")
        return (
            user for user in users
            if (getattr(user, email_field) or "").casefold() == email.casefold()
        )

    def save(self, *args, request=None, domain_override=None, **kwargs):
        if domain_override is None and request is not None:
            domain_override = request.get_host()
        return super().save(*args, request=request, domain_override=domain_override, **kwargs)
