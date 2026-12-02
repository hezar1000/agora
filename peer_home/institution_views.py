"""The Institution settings page, for superusers."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.urls import reverse

from .forms import InstitutionForm
from .institution_presets import INSTITUTION_PRESETS
from .models import Institution
from .wrappers import render


@login_required
def institution_settings(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    institution = Institution.current()
    form = InstitutionForm(request.POST or None, instance=institution)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Institution settings saved.")
        return HttpResponseRedirect(reverse("peer_home:institution"))
    return render(
        request,
        "institution-settings.html",
        {"form": form, "presets": INSTITUTION_PRESETS},
    )
