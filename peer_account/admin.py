from django.contrib import admin

from .models import FederatedIdentity

# Where a CWL or computing ID sign-in lands. Viewable and fixable by a
# superuser; ordinarily made only by the sign-in itself.
admin.site.register(FederatedIdentity)
