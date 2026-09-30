from django.urls import path
from . import views
urlpatterns = [
    path("", views.landing, name="landing"),
    path("home/", views.page, {"page": "home"}, name="home"),
    path("connections/", views.page, {"page": "connections"}, name="connections"),
    path("marketplace/", views.page, {"page": "marketplace"}, name="marketplace"),
    path("communities/", views.page, {"page": "communities"}, name="communities"),
    path("events/", views.page, {"page": "events"}, name="events"),
    path("profile/", views.page, {"page": "profile"}, name="profile"),
]
