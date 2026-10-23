from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from .oauth import google_login, google_callback, sign_out


def landing(request):
    return render(request, "social/landing.html")


@login_required
def page(request, page):
    pages = {
        "home": (
            "Eagle Feed",
            "Your campus, all in one place",
            "Catch up on what’s happening around the Heights.",
        ),
        "connections": (
            "Connections",
            "Find your people",
            "Meet classmates, teammates, and fellow Eagles.",
        ),
        "marketplace": (
            "Marketplace",
            "Pass it along",
            "A campus space for textbooks, furniture, and everyday finds.",
        ),
        "communities": (
            "Clubs & Communities",
            "Belong to something",
            "Explore student groups and build your circle.",
        ),
        "events": (
            "Campus Events",
            "Make plans on the Heights",
            "See what's coming up across campus.",
        ),
        "profile": (
            "Profile",
            "Your corner of campus",
            "Your activity and connections will appear here.",
        ),
    }

    title, headline, intro = pages[page]

    navigation = [
    {"route": "home", "label": "Home Feed", "icon": "social/img/icons/home.png"},
    {"route": "connections", "label": "Connections", "icon": "social/img/icons/connections.png"},
    {"route": "events", "label": "Campus Events", "icon": "social/img/icons/events.png"},
    {
        "route": "communities",
        "label": "Clubs & Communities",
        "icon": "social/img/icons/communities.png",
    },
    {"route": "marketplace", "label": "Marketplace", "icon": "social/img/icons/marketplace.png"},
    {"route": "profile", "label": "Profile", "icon": "social/img/icons/profile.png"},
    ]
    # Use stored account details when available.
    # Your current Google login may only populate the email address.
    display_name = (
        request.user.get_full_name().strip()
        or request.user.email.split("@")[0]
        or "Eagle"
    )

    first_name = request.user.first_name or display_name.split()[0]

    initials = "".join(
        word[0] for word in display_name.split()[:2]
    ).upper()

    

    context = {
        "page": page,
        "title": title,
        "headline": headline,
        "intro": intro,
        "navigation": navigation,
        "display_name": display_name,
        "first_name": first_name,
        "user_initials": initials,
    }

    return render(request, "social/home.html", context)