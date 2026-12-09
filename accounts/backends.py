from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q


class EmailOrMobileBackend(ModelBackend):
    """Authenticate with username, mobile number, or email."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        UserModel = get_user_model()
        identifier = (username or kwargs.get(UserModel.USERNAME_FIELD) or "").strip()
        if not identifier or password is None:
            return None

        candidates = UserModel._default_manager.filter(
            Q(**{f"{UserModel.USERNAME_FIELD}__iexact": identifier})
            | Q(mobile_number=identifier)
            | Q(email__iexact=identifier)
        )

        # Try normalized mobile form (users may type spaces/dashes).
        if not candidates.exists():
            from .forms import normalize_mobile

            mobile = normalize_mobile(identifier)
            if mobile and mobile != identifier:
                candidates = UserModel._default_manager.filter(mobile_number=mobile)

        for user in candidates.iterator():
            if user.check_password(password) and self.user_can_authenticate(user):
                return user
        return None
