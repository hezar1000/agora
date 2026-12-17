"""Test helpers for the Institution settings."""

from django.test import TestCase

from peer_home.models import Institution


class NeutralInstitutionTestCase(TestCase):
    """Starts from an Institution row with the model's own defaults.

    On the ubc-login branch, migration peer_home 0003 fills the row in with
    UBC's values, so the test database starts with them too. Tests of what
    an unconfigured deployment looks like start from a neutral row instead;
    the row comes back with the defaults on its next use.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Institution.objects.filter(pk=1).delete()
