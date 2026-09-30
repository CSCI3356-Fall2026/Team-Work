from django.shortcuts import render

def landing(request):
    return render(request, "social/landing.html")

def page(request, page):
    pages = {
        "home": ("Home", "Your campus, all in one place", "Catch up on what’s happening around the Heights."),
        "connections": ("Connections", "Find your people", "Meet classmates, teammates, and fellow Eagles."),
        "marketplace": ("Marketplace", "Pass it along", "A campus space for textbooks, furniture, and everyday finds."),
        "communities": ("Communities & Clubs", "Belong to something", "Explore student groups and build your circle."),
        "events": ("Events", "Make plans on the Heights", "See what’s coming up across campus."),
        "profile": ("Profile", "Your corner of campus", "Your activity and connections will appear here."),
    }
    title, headline, intro = pages[page]
    return render(request, "social/page.html", {"page": page, "title": title, "headline": headline, "intro": intro})
