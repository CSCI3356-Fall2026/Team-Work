from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import CommentForm, PostForm
from .models import Comment, Post, PostImage
from .oauth import google_login, google_callback, sign_out

def landing(request):
    return render(request, "social/landing.html")


@login_required
def page(request, page, post_form=None):
    pages = {
        "home": (
            "Eagle Feed",
            "Your campus, all in one place",
            "Catch up on what's happening around the Heights.",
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
    if page == "home":
        posts = (
            Post.objects
            .select_related("author", "author__profile")
            .prefetch_related(
                "images",
                Prefetch(
                    "comments",
                    queryset=Comment.objects.select_related("author"),
                ),
            )
        )

        feed_page = Paginator(posts, 20).get_page(
            request.GET.get("feed_page")
        )

        context["posts"] = feed_page
        context["post_form"] = post_form if post_form is not None else PostForm()
    return render(request, "social/home.html", context)
@login_required
@require_POST
def create_post(request):
    form = PostForm(request.POST, request.FILES)

    if not form.is_valid():
        return page(request, "home", post_form=form)

    saved_files = []

    try:
        with transaction.atomic():
            post = Post.objects.create(
                author=request.user,
                body=form.cleaned_data["body"],
            )

            for uploaded_image in form.cleaned_data["images"]:
                post_image = PostImage(
                    post=post,
                    image=uploaded_image,
                )

                # Track the stored file even if the database insert fails.
                post_image.image.save(
                    uploaded_image.name,
                    uploaded_image,
                    save=False,
                )
                saved_files.append(
                    (
                        post_image.image.storage,
                        post_image.image.name,
                    )
                )
                post_image.save()

    except Exception:
        # Database rollback does not undo filesystem writes.
        for storage, name in saved_files:
            storage.delete(name)
        raise

    messages.success(request, "Your post was published.")
    return redirect("home")


@login_required
@require_POST
def add_comment(request, post_id):
    post = get_object_or_404(Post, pk=post_id)
    form = CommentForm(request.POST)

    if form.is_valid():
        Comment.objects.create(
            post=post,
            author=request.user,
            body=form.cleaned_data["body"],
        )
        messages.success(request, "Your comment was added.")
    else:
        messages.error(
            request,
            "Enter a comment between 1 and 1,000 characters.",
        )

    return redirect("home")


@login_required
@require_POST
def delete_post(request, post_id):
    post = get_object_or_404(
        Post,
        pk=post_id,
        author=request.user,
    )

    with transaction.atomic():
        post.delete()

    messages.success(request, "Your post was deleted.")
    return redirect("home")