from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import CommentForm, ListingForm, PostForm, ProfileForm
from .models import Comment, Listing, Post, PostImage, Profile
from .oauth import google_login, google_callback, sign_out

def landing(request):
    return render(request, "social/landing.html")


def app_context(request, page):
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
            "How other Eagles see you on the Heights.",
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
        "avatar_url": getattr(getattr(request.user, "profile", None), "avatar_url", ""),
    }
    return context


@login_required
def page(request, page, post_form=None):
    context = app_context(request, page)
    if page == "home":
        feed_page = Paginator(feed_posts(), 20).get_page(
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


@login_required
def marketplace(request):
    context = app_context(request, "marketplace")
    query = request.GET.get("q", "").strip()
    category = request.GET.get("category", "")
    listings = Listing.objects.filter(is_sold=False).select_related("seller")
    if query:
        listings = listings.filter(Q(title__icontains=query) | Q(description__icontains=query))
    if category:
        listings = listings.filter(category=category)
    context.update({
        "title": "Eagle Exchange", "query": query, "category": category,
        "categories": Listing.Category.choices,
        "listings": Paginator(listings, 12).get_page(request.GET.get("p")),
    })
    return render(request, "social/marketplace.html", context)


@login_required
def listing_detail(request, listing_id):
    listing = get_object_or_404(
        Listing.objects.select_related("seller").filter(Q(is_sold=False) | Q(seller=request.user)),
        pk=listing_id,
    )
    context = app_context(request, "marketplace")
    context.update({"title": "Eagle Exchange", "listing": listing})
    return render(request, "social/listing_detail.html", context)


@login_required
def listing_form(request, listing_id=None):
    listing = get_object_or_404(Listing, pk=listing_id, seller=request.user) if listing_id else None
    form = ListingForm(request.POST or None, request.FILES or None, instance=listing)
    if request.method == "POST":
        # Bind even an empty submission so required-field errors are displayed.
        form = ListingForm(request.POST, request.FILES, instance=listing)
        old_photo = listing.photo.name if listing else None
        if form.is_valid():
            item = form.save(commit=False)
            item.seller = request.user
            storage = item.photo.storage
            try:
                with transaction.atomic():
                    item.save()
                    if old_photo and old_photo != item.photo.name:
                        transaction.on_commit(lambda: storage.delete(old_photo))
            except Exception:
                if item.photo.name != old_photo and item.photo._committed:
                    storage.delete(item.photo.name)
                raise
            messages.success(request, "Your listing was updated." if listing else "Your listing was posted.")
            return redirect("listing_detail", listing_id=item.pk)
    context = app_context(request, "marketplace")
    context.update({"title": "Eagle Exchange", "form": form, "listing": listing})
    return render(request, "social/listing_form.html", context)


@login_required
@require_POST
def listing_sold(request, listing_id):
    listing = get_object_or_404(Listing, pk=listing_id, seller=request.user)
    listing.is_sold = True
    listing.save(update_fields=["is_sold"])
    messages.success(request, "Marked as sold. Your item is no longer in the marketplace.")
    return redirect("marketplace")


@login_required
@require_POST
def listing_delete(request, listing_id):
    listing = get_object_or_404(Listing, pk=listing_id, seller=request.user)
    with transaction.atomic():
        listing.delete()
    messages.success(request, "Your listing was deleted.")
    return redirect("marketplace")


def feed_posts():
    return (
        Post.objects
        .select_related("author", "author__profile")
        .prefetch_related(
            "images",
            Prefetch("comments", queryset=Comment.objects.select_related("author")),
        )
    )


@login_required
def profile(request):
    context = app_context(request, "profile")
    context.update({
        "profile": request.user.profile,
        "posts": feed_posts().filter(author=request.user)[:5],
        "post_count": request.user.posts.count(),
        "listings": request.user.listings.filter(is_sold=False)[:4],
    })
    return render(request, "social/profile.html", context)


@login_required
def profile_edit(request):
    profile, _ = Profile.objects.get_or_create(user=request.user)
    onboarding = not profile.is_complete
    if request.method == "POST":
        form = ProfileForm(request.POST, request.FILES, instance=profile)
        if "save_draft" in request.POST:
            profile.draft = form.draft_data()
            profile.save(update_fields=["draft"])
            messages.success(request, "Draft saved. Your answers will be here when you come back.")
            return redirect("profile_edit")
        old_photo = profile.photo.name
        if form.is_valid():
            saved = form.save(commit=False)
            storage = saved.photo.storage
            try:
                with transaction.atomic():
                    saved.save()
                    if old_photo and old_photo != saved.photo.name:
                        transaction.on_commit(lambda: storage.delete(old_photo))
            except Exception:
                if saved.photo.name and saved.photo.name != old_photo:
                    storage.delete(saved.photo.name)
                raise
            if onboarding:
                messages.success(request, f"Welcome to the Heights, {request.user.first_name or 'Eagle'}!")
                return redirect("home")
            messages.success(request, "Your profile was updated.")
            return redirect("profile")
    else:
        # A saved draft takes priority over the stored profile values.
        form = ProfileForm(instance=profile, initial=profile.draft or None)

    context = app_context(request, "profile")
    context.update({
        "title": "Complete your profile" if onboarding else "Edit profile",
        "form": form,
        "profile": profile,
        "onboarding": onboarding,
        "has_draft": bool(profile.draft),
    })
    template = "social/profile_setup.html" if onboarding else "social/profile_edit.html"
    return render(request, template, context)
