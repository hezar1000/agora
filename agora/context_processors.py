from django.conf import settings
from django.utils.functional import SimpleLazyObject

from peer_home.models import Institution

def global_settings(request):
    """
    Expose immutable deployment-level product capabilities to templates.
    """
    return {
        "AGORA_MODE": settings.AGORA_MODE,
        "SIGNUP_ENABLED": settings.SIGNUP_ENABLED,
        "GUEST_SESSIONS_ENABLED": settings.GUEST_SESSIONS_ENABLED,
        "OPEN_COURSE_CREATION": settings.OPEN_COURSE_CREATION,
        "CAS_ENABLED": bool(settings.CAS_SERVER_URL),
        "CAS_LOGIN_LABEL": settings.CAS_LOGIN_LABEL,
        # Read only by the pages that name the institution.
        "institution": SimpleLazyObject(Institution.current),
    }
