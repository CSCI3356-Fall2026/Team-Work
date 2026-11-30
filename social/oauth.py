"""Google authorization-code login restricted to verified BC Workspace accounts."""
import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode

import requests
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.shortcuts import redirect
from django.views.decorators.http import require_GET, require_POST
from .models import Profile

def fail(request, message):
    print("OAUTH FAILURE:", message)
    messages.error(request, message)
    return redirect("landing")


@require_GET
def google_login(request):
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        return fail(request, "Google login is not configured yet.")
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    request.session["google_oauth"] = {
        "state": state, "nonce": nonce, "verifier": verifier, "created": time.time(),
    }
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return redirect("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "response_type": "code", "scope": "openid email profile",
        "state": state, "nonce": nonce, "hd": "bc.edu", "prompt": "select_account",
        "code_challenge": challenge, "code_challenge_method": "S256",
    }))


@require_GET
def google_callback(request):
    flow = request.session.pop("google_oauth", None)
    state = request.GET.get("state", "")
    if not flow or not secrets.compare_digest(state, flow["state"]) or time.time() - flow["created"] > 600:
        return fail(request, "Your sign-in expired or could not be verified. Please try again.")
    if request.GET.get("error") or not request.GET.get("code"):
        return fail(request, "Google sign-in was cancelled. Please try again.")
    try:
        response = requests.post("https://oauth2.googleapis.com/token", data={
            "code": request.GET["code"], "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "grant_type": "authorization_code", "code_verifier": flow["verifier"],
        }, timeout=10)
        response.raise_for_status()
        claims = id_token.verify_oauth2_token(response.json()["id_token"], Request(), settings.GOOGLE_CLIENT_ID)
        if claims.get("nonce") != flow["nonce"]:
            raise ValueError("Invalid nonce")
        email = claims.get("email", "").lower()
        if claims.get("email_verified") is not True or claims.get("hd") != "bc.edu" or email.count("@") != 1 or not email.endswith("@bc.edu"):
            return fail(request, "Only verified @bc.edu Google accounts can sign in.")
        subject = claims["sub"]
        if not isinstance(subject, str) or not subject or len(subject) > 128:
            raise ValueError("Invalid subject")
    except (requests.RequestException, GoogleAuthError, ValueError, KeyError, TypeError, AttributeError) as e:
        if settings.DEBUG:
            print("GOOGLE OAUTH ERROR:", type(e).__name__)
            if isinstance(e, requests.RequestException):
                print("HTTP STATUS:", e.response.status_code if e.response is not None else "Unavailable")
            else:
                print(str(e))
        return fail(request, "Google sign-in could not be verified. Please try again.")
    # Google's immutable subject identifies accounts; never link by email alone.
    user, created = get_user_model().objects.get_or_create(username="google_" + subject, defaults={"email": email})
    if created:
        user.set_unusable_password()
    if not user.is_active:
        return fail(request, "This account is disabled.")
    user.email = email
    user.first_name = (claims.get("given_name") or "")[:150]
    user.last_name = (claims.get("family_name") or "")[:150]
    user.save()
    
    profile, _ = Profile.objects.update_or_create(
        user=user,
        defaults={
            "picture_url": claims.get("picture") or "",
        },
    )
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    if settings.DEBUG:
        request.session["google_profile_debug"] = {
            field: claims.get(field) for field in (
                "sub", "email", "email_verified", "hd", "name",
                "given_name", "family_name", "picture", "locale",
            )
        }
    # First-time students must finish their profile before reaching the feed.
    return redirect("home" if profile.is_complete else "profile_edit")

@require_POST
def sign_out(request):
    logout(request)
    return redirect("landing")
