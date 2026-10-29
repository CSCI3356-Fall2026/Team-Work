from django.urls import path
from . import views
urlpatterns = [
    path("", views.landing, name="landing"),
    path("auth/google/", views.google_login, name="google_login"),
    path("auth/google/callback/", views.google_callback, name="google_callback"),
    path("logout/", views.sign_out, name="logout"),
    path("home/", views.page, {"page": "home"}, name="home"),
    path("connections/", views.page, {"page": "connections"}, name="connections"),
    path("marketplace/", views.marketplace, name="marketplace"),
    path("marketplace/new/", views.listing_form, name="listing_create"),
    path("marketplace/<int:listing_id>/", views.listing_detail, name="listing_detail"),
    path("marketplace/<int:listing_id>/edit/", views.listing_form, name="listing_edit"),
    path("marketplace/<int:listing_id>/sold/", views.listing_sold, name="listing_sold"),
    path("marketplace/<int:listing_id>/delete/", views.listing_delete, name="listing_delete"),
    path("communities/", views.page, {"page": "communities"}, name="communities"),
    path("events/", views.page, {"page": "events"}, name="events"),
    path("profile/", views.profile, name="profile"),
    path("profile/edit/", views.profile_edit, name="profile_edit"),
    path("posts/create/", views.create_post,name="create_post"),
    path("posts/<int:post_id>/comments/", views.add_comment, name="add_comment"),
    path("posts/<int:post_id>/delete/", views.delete_post, name="delete_post"),
]
