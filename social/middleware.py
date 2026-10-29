from django.shortcuts import redirect

from .models import Profile


class ProfileCompletionMiddleware:
    """Send signed-in students with an unfinished profile to the profile form."""

    # Pages a student must still reach before their profile is complete.
    EXEMPT_URL_NAMES = {"landing", "google_login", "google_callback", "logout", "profile_edit"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if (
            not request.user.is_authenticated
            or not view_func.__module__.startswith("social.")
            or request.resolver_match.url_name in self.EXEMPT_URL_NAMES
        ):
            return None
        try:
            complete = request.user.profile.is_complete
        except Profile.DoesNotExist:
            complete = False
        return None if complete else redirect("profile_edit")
