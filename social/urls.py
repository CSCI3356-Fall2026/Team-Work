from django.urls import path
from . import views
urlpatterns = [
    path("", views.landing, name="landing"),
    path("auth/google/", views.google_login, name="google_login"),
    path("auth/google/callback/", views.google_callback, name="google_callback"),
    path("logout/", views.sign_out, name="logout"),
    path("home/", views.page, {"page": "home"}, name="home"),
    path("connections/", views.page, {"page": "connections"}, name="connections"),
    path("marketplace/", views.page, {"page": "marketplace"}, name="marketplace"),
    path("communities/", views.page, {"page": "communities"}, name="communities"),
    path("events/", views.page, {"page": "events"}, name="events"),
    path("profile/", views.page, {"page": "profile"}, name="profile"),
    path("posts/create/", views.create_post,name="create_post"),
    path("posts/<int:post_id>/comments/", views.add_comment, name="add_comment"),
    path("posts/<int:post_id>/delete/", views.delete_post, name="delete_post"),
]
