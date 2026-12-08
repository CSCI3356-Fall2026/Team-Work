from .dining import get_dining_updates
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Prefetch, Q
from django.http import HttpResponseBadRequest
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from .locations import CAMPUS_MAP_BOUNDS, CUSTOM_PIN_MIN_DISTANCE_METERS, EVENT_LOCATIONS, LOCATION_ALIASES
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST
from django.http import JsonResponse
from .shuttles import get_routes, get_arrivals
import requests

from .forms import ClubForm, EventForm, CommentForm, ListingForm, MessageReplyForm, PostForm, ProfileForm
from .group_chats import (
    EVENT_CHAT_STATUSES,
    add_chat_member,
    club_conversation,
    event_conversation,
    sync_club_chat_member,
    sync_event_chat_member,
)
from .models import (
    Club,
    ClubMembership,
    Event,
    EventRSVP,
    Comment,
    CommentReplyCooldown,
    Connection,
    Conversation,
    ConversationMember,
    Listing,
    ListingPostingCooldown,
    Message,
    Post,
    PostCooldown,
    PostImage,
    Profile,
)
from .oauth import google_login, google_callback, sign_out


COMMENT_REPLY_COOLDOWN_ERROR = (
    f"Wait {CommentReplyCooldown.SECONDS} seconds between comments and messages."
)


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
        "message_inbox": (
            "Messages",
            "Your conversations",
            "Private and group conversations with other Eagles.",
        ),
    }

    title, headline, intro = pages[page]

    navigation = [
    {"route": "home", "label": "Home Feed", "icon": "social/img/icons/home.png"},
    {
        "route": "connections",
        "label": "Connections",
        "icon": "social/img/icons/connections.png",
        "badge": Connection.objects.filter(
            to_user=request.user, status=Connection.Status.PENDING
        ).count(),
    },
    {"route": "message_inbox", "label": "Messages", "icon": "social/img/icons/messages.svg", "badge": unread_messages(request.user).count(), "badge_label": "unread messages"},
    {"route": "events", "label": "Campus Events", "icon": "social/img/icons/events.png", "badge": new_going_people_count(request.user), "badge_label": "new people going to your events"},
    {
        "route": "communities",
        "label": "Clubs & Communities",
        "icon": "social/img/icons/communities.png",
    },
    {"route": "marketplace", "label": "Marketplace", "icon": "social/img/icons/marketplace.png"},
    {"route": "profile", "label": "Profile", "icon": "social/img/icons/profile.png"},
    ]
    notification_items = [item for item in navigation if item.get("badge")]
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
        "notification_items": notification_items,
        "notification_total": sum(item["badge"] for item in notification_items),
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
        query = request.GET.get("q", "").strip()[:200]
        tag = request.GET.get("tag", "").strip()[:100]
        category = request.GET.get("category", "").strip()
        items = filter_feed(feed_posts(), event_queryset(), query, tag, category)
        feed_page = Paginator(sorted(
            items,
            key=lambda item: (item.created_at, item.pk),
            reverse=True,
        ), 20).get_page(
            request.GET.get("feed_page")
        )

        map_scope = request.GET.get("map_scope", "upcoming")
        if map_scope not in EVENT_FILTERS:
            map_scope = "upcoming"
        map_items, _ = scoped_events(request.user, map_scope)
        context.update({
            "map_events": event_map_data(map_items),
            "event_filters": EVENT_FILTERS,
            "map_scope": map_scope,
        })
        context["posts"] = feed_page
        context.update({
            "feed_query": query,
            "feed_tag": tag,
            "feed_category": category,
            "feed_interests": Profile.INTERESTS,
            "event_categories": Event.Category.choices,
            "feed_filtered": bool(query or tag or category),
        })
        context["post_form"] = (
            post_form if post_form is not None else PostForm()
        )

        # Campus Dining
        dining_updates = get_dining_updates()

        featured_names = {
            "Carney's Dining Room",
            "Lower Live",
        }

        context["featured_dining"] = [
            dining for dining in dining_updates
            if dining["name"] in featured_names
        ]

        context["other_dining"] = [
            dining for dining in dining_updates
            if dining["name"] not in featured_names
        ]

        # BC Shuttle Tracker (no JavaScript)
        shuttle_routes = []
        selected_route = None
        selected_stop = None
        shuttle_arrivals = []
        shuttle_error = None

        try:
            shuttle_routes = get_routes()

            route_id = request.GET.get("shuttle_route")
            stop_id = request.GET.get("shuttle_stop")

            if route_id:
                selected_route = next(
                    (
                        route for route in shuttle_routes
                        if str(route["id"]) == route_id
                    ),
                    None,
                )

            if selected_route:
                if stop_id:
                    selected_stop = next(
                        (
                            stop for stop in selected_route["stops"]
                            if str(stop["id"]) == stop_id
                        ),
                        None,
                    )

                if selected_stop is None and selected_route["stops"]:
                    selected_stop = selected_route["stops"][0]

                if selected_stop and selected_route["running"]:
                    shuttle_arrivals = get_arrivals(
                        selected_route["id"],
                        selected_stop["id"],
                    )

        except Exception as e:
            print("SHUTTLE ERROR:", repr(e))
            shuttle_error = "Shuttle information is temporarily unavailable."

        context.update({
            "shuttle_routes": shuttle_routes,
            "selected_route": selected_route,
            "selected_stop": selected_stop,
            "shuttle_arrivals": shuttle_arrivals,
            "shuttle_error": shuttle_error,
        })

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
            seconds_left = PostCooldown.claim(request.user)
            if not seconds_left:
                post = Post.objects.create(
                    author=request.user,
                    body=form.cleaned_data["body"],
                    tags=form.cleaned_data["tags"],
                    event=form.cleaned_data["event"],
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

    # Render after the transaction ends: the feed calls outside services, and the
    # database would stay locked for everyone else while they respond.
    if seconds_left:
        error = f"You're posting too quickly. Try again in {seconds_left} second{'' if seconds_left == 1 else 's'}."
        if form.cleaned_data["images"]:
            error += " Choose your photos again when you retry."
        form.add_error(None, error)
        return page(request, "home", post_form=form)

    messages.success(request, "Your post was published.")
    return redirect("home")


@login_required
@require_POST
def add_comment(request, post_id):
    post = get_object_or_404(Post, pk=post_id, author__is_active=True)
    form = CommentForm(request.POST)

    if not form.is_valid():
        messages.error(request, "Enter a comment between 1 and 1,000 characters.")
        return redirect("home")

    with transaction.atomic():
        if not CommentReplyCooldown.claim(request.user):
            messages.error(request, COMMENT_REPLY_COOLDOWN_ERROR)
            return redirect("home")
        Comment.objects.create(
            post=post,
            author=request.user,
            body=form.cleaned_data["body"],
        )

    messages.success(request, "Your comment was added.")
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
    listings = Listing.objects.filter(is_sold=False, seller__is_active=True).select_related("seller")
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
def listing_detail(request, listing_id, draft=""):
    listing = get_object_or_404(
        Listing.objects.select_related("seller").filter(
            Q(is_sold=False, seller__is_active=True) | Q(seller=request.user)
        ),
        pk=listing_id,
    )
    context = app_context(request, "marketplace")
    context.update({"title": "Eagle Exchange", "listing": listing})
    if listing.seller_id == request.user.pk:
        context["buyer_conversation_count"] = listing.conversations.count()
    else:
        context["existing_conversation"] = _listing_conversation(listing, request.user)
        context["draft"] = draft
        context["default_message"] = (
            f"Hi {listing.seller_name.split()[0]}, is your “{listing.title}” still available?"
        )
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
                    posting_error = None if listing else ListingPostingCooldown.claim(request.user)
                    if posting_error is None:
                        item.save()
                        if old_photo and old_photo != item.photo.name:
                            transaction.on_commit(lambda: storage.delete(old_photo))
            except Exception:
                if item.photo.name != old_photo and item.photo._committed:
                    storage.delete(item.photo.name)
                raise
            if posting_error is None:
                messages.success(request, "Your listing was updated." if listing else "Your listing was posted.")
                return redirect("listing_detail", listing_id=item.pk)
            messages.warning(request, f"{posting_error} Choose your photo again when you retry.")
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


def filter_feed(posts, events, query="", tag="", category=""):
    """Search the shared feed; keep feed matching separate from other search sources."""
    terms = query.casefold().split()
    selected_tag = tag.casefold()
    results = []
    for item in [*posts, *events]:
        event = item if isinstance(item, Event) else item.event
        interests = item.tags + (event.tags if event and event is not item else [])
        hashtags = item.hashtags
        if event and event is not item:
            hashtags = list(dict.fromkeys(hashtags + event.hashtags))
        if selected_tag:
            if selected_tag.startswith("#"):
                if selected_tag[1:] not in hashtags:
                    continue
            elif selected_tag not in [interest.casefold() for interest in interests]:
                continue
        if category and (not event or event.category != category):
            continue
        text = item.body if isinstance(item, Post) else ""
        if event:
            text += f" {event.title} {event.description} {event.location} {event.get_category_display()}"
        searchable = f"{text} {' '.join(interests)}".casefold()
        # A hashtag query matches a complete hashtag, not a longer hashtag prefix.
        if not all(
            term[1:] in hashtags if term.startswith("#") else term in searchable
            for term in terms
        ):
            continue
        results.append(item)
    return results


def feed_posts():
    return (
        Post.objects
        # Content from suspended accounts stays hidden until they are reactivated.
        .filter(author__is_active=True)
        .select_related("author", "author__profile", "event__organizer")
        .prefetch_related(
            "images",
            Prefetch("comments", queryset=Comment.objects.filter(author__is_active=True).select_related("author")),
        )
    )


@login_required
def profile(request):
    context = app_context(request, "profile")
    context.update(profile_context(request.user, is_self=True, can_see_private=True))
    return render(request, "social/profile.html", context)


def profile_context(person, is_self, can_see_private):
    name = student_name(person)
    return {
        "person": person,
        "profile_name": name,
        "profile_initials": "".join(word[0] for word in name.split()[:2]).upper(),
        "profile": person.profile,
        "club_memberships": person.club_memberships.select_related("club").order_by("club__name", "club_id"),
        "is_self": is_self,
        "can_see_private": can_see_private,
        "posts": feed_posts().filter(author=person)[:5] if can_see_private else [],
        "post_count": person.posts.count(),
        "listings": person.listings.filter(is_sold=False)[:4] if can_see_private else [],
        "connection_count": len(Connection.connected_user_ids(person)),
    }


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
        old_banner = profile.banner.name
        if form.is_valid():
            saved = form.save(commit=False)
            storage = saved.photo.storage
            try:
                with transaction.atomic():
                    saved.save()
                    if old_banner and old_banner != saved.banner.name:
                        transaction.on_commit(lambda: storage.delete(old_banner))
                    if old_photo and old_photo != saved.photo.name:
                        transaction.on_commit(lambda: storage.delete(old_photo))
            except Exception:
                if saved.banner.name and saved.banner.name != old_banner:
                    storage.delete(saved.banner.name)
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


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------

def student_name(user):
    return user.get_full_name().strip() or user.email.split("@")[0] or "Eagle"


def students(viewer):
    """Other students who have finished setting up their profile."""
    return (
        get_user_model().objects
        .filter(is_active=True, profile__completed_at__isnull=False)
        .exclude(pk=viewer.pk)
        .select_related("profile")
    )


def attach_connection_states(viewer, people):
    """Set each person's relationship to the viewer: none, sent, received, or connected."""
    people = list(people)
    ids = [person.pk for person in people]
    requests = Connection.objects.filter(
        Q(from_user=viewer, to_user__in=ids) | Q(to_user=viewer, from_user__in=ids)
    )
    by_person = {request.other_user(viewer).pk: request for request in requests}
    for person in people:
        connection = by_person.get(person.pk)
        person.connection = connection
        person.display_name = student_name(person)
        person.initials = "".join(word[0] for word in person.display_name.split()[:2]).upper()
        if connection is None:
            person.connection_state = "none"
        elif connection.status == Connection.Status.ACCEPTED:
            person.connection_state = "connected"
        else:
            person.connection_state = "sent" if connection.from_user_id == viewer.pk else "received"
    return people


def back_to(request, fallback="connections"):
    target = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(target)
    return redirect(fallback)


def accept_connection(connection):
    connection.status = Connection.Status.ACCEPTED
    connection.accepted_at = timezone.now()
    connection.save(update_fields=["status", "accepted_at"])


@login_required
def connections(request):
    user = request.user
    query = request.GET.get("q", "").strip()[:100]
    connected_ids = Connection.connected_user_ids(user)
    received = Connection.objects.filter(to_user=user, status=Connection.Status.PENDING)
    sent = Connection.objects.filter(from_user=user, status=Connection.Status.PENDING)

    if query:
        found = students(user)
        for word in query.split():
            found = found.filter(
                Q(first_name__icontains=word) | Q(last_name__icontains=word)
                | Q(email__icontains=word) | Q(profile__major__icontains=word)
                | Q(profile__second_major__icontains=word)
            )
    else:
        # Suggest students who share a major or class year and have no request with you yet.
        profile = user.profile
        related_ids = connected_ids | set(received.values_list("from_user_id", flat=True)) | set(sent.values_list("to_user_id", flat=True))
        found = students(user).exclude(pk__in=related_ids).filter(
            Q(profile__major__in=profile.majors) | Q(profile__second_major__in=profile.majors)
            | Q(profile__class_year=profile.class_year)
        )

    context = app_context(request, "connections")
    context.update({
        "query": query,
        "results": attach_connection_states(user, found.order_by("first_name", "last_name", "pk")[:12]),
        "received": attach_connection_states(user, students(user).filter(pk__in=received.values("from_user_id"))),
        "sent": attach_connection_states(user, students(user).filter(pk__in=sent.values("to_user_id"))),
        "friends": attach_connection_states(user, students(user).filter(pk__in=connected_ids).order_by("first_name", "last_name")),
    })
    return render(request, "social/connections.html", context)


@login_required
def person_profile(request, user_id):
    if user_id == request.user.pk:
        return redirect("profile")
    person = attach_connection_states(request.user, [get_object_or_404(students(request.user), pk=user_id)])[0]
    context = app_context(request, "connections")
    # Email, bio, interests, posts, and listings stay private until the request is accepted.
    context.update(profile_context(person, is_self=False, can_see_private=person.connection_state == "connected"))
    context["title"] = person.display_name
    return render(request, "social/profile.html", context)


@login_required
@require_POST
def connection_request(request, user_id):
    other = get_object_or_404(students(request.user), pk=user_id)
    name = student_name(other)
    existing = Connection.between(request.user, other)
    if existing is None:
        with transaction.atomic():
            Connection.objects.get_or_create(from_user=request.user, to_user=other)
        messages.success(request, f"Connection request sent to {name}.")
    elif existing.status == Connection.Status.PENDING and existing.to_user_id == request.user.pk:
        # They already asked you, so sending one back accepts theirs.
        accept_connection(existing)
        messages.success(request, f"You're now connected with {name}.")
    else:
        messages.info(request, f"You already have a request or connection with {name}.")
    return back_to(request)


@login_required
@require_POST
def connection_accept(request, connection_id):
    connection = get_object_or_404(
        Connection.objects.select_related("from_user"),
        pk=connection_id, to_user=request.user, status=Connection.Status.PENDING,
    )
    accept_connection(connection)
    messages.success(request, f"You're now connected with {student_name(connection.from_user)}.")
    return back_to(request)


@login_required
@require_POST
def connection_decline(request, connection_id):
    connection = get_object_or_404(
        Connection, pk=connection_id, to_user=request.user, status=Connection.Status.PENDING,
    )
    connection.delete()
    messages.success(request, "Request declined.")
    return back_to(request)


@login_required
@require_POST
def connection_remove(request, user_id):
    """Cancel a request you sent, or remove an accepted connection."""
    other = get_object_or_404(get_user_model(), pk=user_id)
    connection = Connection.between(request.user, other)
    if connection is None or (
        connection.status == Connection.Status.PENDING and connection.to_user_id == request.user.pk
    ):
        messages.info(request, "There was nothing to remove.")
    else:
        was_connected = connection.status == Connection.Status.ACCEPTED
        connection.delete()
        messages.success(request, f"Removed {student_name(other)} from your connections." if was_connected else "Request cancelled.")
    return back_to(request)


# ---------------------------------------------------------------------------
# Messaging
# ---------------------------------------------------------------------------

MESSAGE_MAX_LENGTH = Message.MAX_BODY_LENGTH


def unread_messages(user):
    return Message.objects.filter(
        conversation__memberships__user=user,
        pk__gt=F("conversation__memberships__last_read_message_id"),
    ).exclude(sender=user)


def _conversation_queryset(user):
    return (
        Conversation.objects.filter(memberships__user=user)
        .distinct()
        .select_related("listing__seller", "club", "event__organizer")
        .prefetch_related(
            Prefetch(
                "memberships",
                queryset=ConversationMember.objects.select_related("user"),
                to_attr="member_list",
            ),
            Prefetch(
                "messages",
                queryset=Message.objects.select_related("sender").order_by("-created_at", "-pk"),
                to_attr="recent_messages",
            ),
        )
    )


def _conversation_title(conversation, user):
    # Club and event chats follow the club/event name, so renames show up automatically.
    if conversation.club_id:
        return conversation.club.name
    if conversation.event_id:
        return conversation.event.title
    if conversation.title:
        return conversation.title
    participants = [
        member.user.get_full_name().strip() or member.user.email
        for member in conversation.member_list
        if member.user_id != user.pk
    ]
    return ", ".join(participants) or "Conversation"


def _listing_conversation(listing, buyer):
    """Return the existing buyer-seller conversation about a listing, if any."""
    return (
        Conversation.objects.filter(listing=listing, memberships__user=buyer)
        .filter(memberships__user=listing.seller)
        .order_by("created_at", "pk")
        .first()
    )


def _clean_message_body(request):
    body = request.POST.get("body", "").strip()
    if not body:
        return None, "Write a message before sending."
    if len(body) > MESSAGE_MAX_LENGTH:
        return None, "Messages must be 4,000 characters or fewer."
    return body, None


INBOX_TABS = ("messages", "clubs", "events", "marketplace")

# Which conversations each inbox tab shows (field lookups on Conversation).
INBOX_TAB_FILTERS = {
    "messages": {"is_marketplace": False, "club__isnull": True, "event__isnull": True},
    "clubs": {"club__isnull": False},
    "events": {"event__isnull": False},
    "marketplace": {"is_marketplace": True},
}


def _inbox_tab(conversation):
    if conversation.club_id:
        return "clubs"
    if conversation.event_id:
        return "events"
    return "marketplace" if conversation.is_marketplace else "messages"


def _can_post(conversation, user):
    """Only officers can post in a club chat; every member can post anywhere else."""
    if conversation.club_id:
        return conversation.club.is_officer(user)
    return True


@login_required
def message_inbox(request):
    query = request.GET.get("q", "").strip()[:100]
    tab = request.GET.get("tab", "messages")
    if tab not in INBOX_TABS:
        tab = "messages"
    conversations = _conversation_queryset(request.user).filter(**INBOX_TAB_FILTERS[tab])
    if query:
        matching_messages = Message.objects.filter(
            conversation__memberships__user=request.user,
            body__icontains=query,
        ).values("conversation_id")
        matching_participants = ConversationMember.objects.filter(
            conversation__memberships__user=request.user,
            user__email__icontains=query,
        ).values("conversation_id")
        conversations = conversations.filter(
            Q(title__icontains=query)
            | Q(listing__title__icontains=query)
            | Q(club__name__icontains=query)
            | Q(event__title__icontains=query)
            | Q(pk__in=matching_messages)
            | Q(pk__in=matching_participants)
        )

    unread_counts = dict(unread_messages(request.user).values("conversation_id").annotate(total=Count("pk")).values_list("conversation_id", "total"))
    # Unread totals per tab, so each tab header can show its own badge.
    tab_unread = unread_messages(request.user).aggregate(**{
        key: Count("pk", filter=Q(**{f"conversation__{field}": value for field, value in lookups.items()}))
        for key, lookups in INBOX_TAB_FILTERS.items()
    })
    conversation_rows = [
        {
            "conversation": conversation,
            "title": _conversation_title(conversation, request.user),
            "last_message": conversation.recent_messages[0] if conversation.recent_messages else None,
            "member_count": len(conversation.member_list),
            "unread_count": unread_counts.get(conversation.pk, 0),
        }
        for conversation in conversations
    ]
    # Most recently active conversations first.
    conversation_rows.sort(
        key=lambda row: (
            row["last_message"].created_at if row["last_message"] else row["conversation"].created_at
        ),
        reverse=True,
    )
    context = app_context(request, "message_inbox")
    context.update({
        "query": query,
        "conversation_rows": conversation_rows,
        "tab": tab,
        "tabs": [
            {"key": "messages", "label": "Messages", "unread": tab_unread["messages"]},
            {"key": "clubs", "label": "Clubs", "unread": tab_unread["clubs"]},
            {"key": "events", "label": "Events", "unread": tab_unread["events"]},
            {"key": "marketplace", "label": "Marketplace", "unread": tab_unread["marketplace"]},
        ],
    })
    return render(request, "social/messages.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def new_conversation(request):
    form_data = {
        "recipients": request.POST.get("recipients", ""),
        "title": request.POST.get("title", ""),
        "body": request.POST.get("body", ""),
    }
    errors = []
    if request.method == "POST":
        recipient_emails = {
            email.strip().lower()
            for email in form_data["recipients"].replace(";", ",").split(",")
            if email.strip()
        }
        title = form_data["title"].strip()
        body = form_data["body"].strip()
        if len(form_data["recipients"]) > 2000:
            errors.append("Recipient addresses must be 2,000 characters or fewer.")
        if len(title) > 100:
            errors.append("Conversation titles must be 100 characters or fewer.")
        if not body:
            errors.append("Write a message to start the conversation.")
        elif len(body) > MESSAGE_MAX_LENGTH:
            errors.append("Messages must be 4,000 characters or fewer.")
        if not recipient_emails:
            errors.append("Enter at least one recipient email address.")
        if request.user.email.lower() in recipient_emails:
            errors.append("You cannot add yourself as a recipient.")

        recipient_accounts = (
            get_user_model().objects.annotate(normalized_email=Lower("email"))
            .filter(normalized_email__in=recipient_emails, is_active=True)
            .order_by("pk")
        )
        recipients_by_email = {}
        for recipient in recipient_accounts:
            recipients_by_email.setdefault(recipient.email.lower(), recipient)
        missing_emails = recipient_emails - set(recipients_by_email)
        if missing_emails:
            errors.append("No account was found for: " + ", ".join(sorted(missing_emails)))
        recipients = [
            recipient
            for recipient in recipients_by_email.values()
            if recipient.pk != request.user.pk
        ]

        if not errors:
            with transaction.atomic():
                if CommentReplyCooldown.claim(request.user):
                    conversation = Conversation.objects.create(title=title)
                    ConversationMember.objects.bulk_create(
                        [
                            ConversationMember(conversation=conversation, user=request.user),
                            *[
                                ConversationMember(conversation=conversation, user=recipient)
                                for recipient in recipients
                            ],
                        ]
                    )
                    Message.objects.create(
                        conversation=conversation,
                        sender=request.user,
                        body=body,
                    )
                    messages.success(request, "Your message has been sent.")
                    return redirect("message_conversation", conversation_id=conversation.pk)
            errors.append(COMMENT_REPLY_COOLDOWN_ERROR)

    context = app_context(request, "message_inbox")
    context.update({"title": "New message", "form_data": form_data, "errors": errors})
    return render(request, "social/new_conversation.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def message_conversation(request, conversation_id):
    conversation = get_object_or_404(
        _conversation_queryset(request.user),
        pk=conversation_id,
    )
    reply_form = MessageReplyForm(
        request.POST if request.method == "POST" else None,
        allow_meetup_pin=conversation.is_marketplace,
    )
    can_post = _can_post(conversation, request.user)
    if request.method == "POST":
        if not can_post:
            messages.error(request, "Only club officers can post in this chat.")
        elif reply_form.is_valid():
            with transaction.atomic():
                if CommentReplyCooldown.claim(request.user):
                    Message.objects.create(
                        conversation=conversation,
                        sender=request.user,
                        **reply_form.cleaned_data,
                    )
                    return redirect("message_conversation", conversation_id=conversation.pk)
            messages.error(request, COMMENT_REPLY_COOLDOWN_ERROR)
        else:
            for field_errors in reply_form.errors.values():
                for error in field_errors:
                    messages.error(request, error)

    # Mark only messages loaded for this response; a concurrent new message stays unread.
    thread_messages = list(conversation.messages.select_related("sender").order_by("created_at", "pk"))
    if thread_messages:
        latest_id = max(message.pk for message in thread_messages)
        ConversationMember.objects.filter(
            conversation=conversation, user=request.user, last_read_message_id__lt=latest_id,
        ).update(last_read_message_id=latest_id)
    listing = conversation.listing
    context = app_context(request, "message_inbox")
    context.update({
        "title": _conversation_title(conversation, request.user),
        "conversation": conversation,
        "members": conversation.member_list,
        "listing": listing,
        # Sold listings and suspended sellers are hidden from buyers, so only link when the page will open.
        "listing_visible": bool(
            listing and (
                (not listing.is_sold and listing.seller.is_active) or listing.seller_id == request.user.pk
            )
        ),
        "thread_messages": thread_messages,
        "inbox_tab": _inbox_tab(conversation),
        "reply_form": reply_form,
        "campus_map_bounds": CAMPUS_MAP_BOUNDS,
        "can_post": can_post,
        "host_id": conversation.event.organizer_id if conversation.event_id else None,
    })
    return render(request, "social/conversation.html", context)


@login_required
@require_POST
def listing_message(request, listing_id):
    """Message a listing's seller, reusing any earlier thread about the same item."""
    listing = get_object_or_404(
        Listing.objects.select_related("seller").filter(is_sold=False, seller__is_active=True),
        pk=listing_id,
    )
    if listing.seller_id == request.user.pk:
        messages.error(request, "This is your listing. Buyers' messages will appear in your inbox.")
        return redirect("listing_detail", listing_id=listing.pk)

    body, error = _clean_message_body(request)
    if error:
        messages.error(request, error)
        return redirect("listing_detail", listing_id=listing.pk)

    with transaction.atomic():
        can_send = CommentReplyCooldown.claim(request.user)
        if can_send:
            conversation = _listing_conversation(listing, request.user)
            if conversation is None:
                conversation = Conversation.objects.create(listing=listing, is_marketplace=True)
                ConversationMember.objects.bulk_create([
                    ConversationMember(conversation=conversation, user=request.user),
                    ConversationMember(conversation=conversation, user=listing.seller),
                ])
            Message.objects.create(conversation=conversation, sender=request.user, body=body)

    if not can_send:
        messages.error(request, COMMENT_REPLY_COOLDOWN_ERROR)
        return listing_detail(request, listing.pk, draft=body)

    messages.success(request, f"Message sent to {listing.seller_name}.")
    return redirect("message_conversation", conversation_id=conversation.pk)


def event_map_data(events):
    points = []
    for event in events:
        if event.latitude is not None and event.longitude is not None:
            location = event.location
            coordinates = [float(event.longitude), float(event.latitude)]
        else:
            location = LOCATION_ALIASES.get(event.location, event.location)
            coordinates = EVENT_LOCATIONS.get(location)
        if coordinates:
            points.append({
                "title": event.title, "location": location, "description": event.description,
                "club_name": event.club.name if event.club_id else None,
                "coordinates": coordinates,
                "starts_at": timezone.localtime(event.starts_at).strftime("%a, %b %d · %I:%M %p"),
                "url": reverse("event_detail", args=[event.pk]),
            })
    return points


# Events and RSVPs: all students can browse; only the organizer can manage an event.
def event_queryset():
    return Event.objects.filter(organizer__is_active=True).select_related("organizer", "club").annotate(
        going_count=Count("rsvps", filter=Q(rsvps__status=EventRSVP.Status.GOING))
    ).order_by("starts_at", "pk")


EVENT_FILTERS = {
    "suggested": ("Suggested for you", "Upcoming events that match the interests on your profile."),
    "upcoming": ("Upcoming", "All events that have yet to start."),
    "mine": ("My events", "Events you created, including events you created for a club."),
    "rsvped": ("Going & interested", "Events you marked Going or Interested."),
    "clubs": ("My club events", "Events hosted by clubs where you’re a member or officer."),
    "past": ("Past events", "Events whose scheduled start time has passed."),
}


def scoped_events(user, scope):
    items = event_queryset()
    if scope == "mine":
        items = items.filter(organizer=user)
    elif scope == "rsvped":
        items = items.filter(rsvps__user=user, rsvps__status__in=["going", "interested"])
    elif scope == "clubs":
        memberships = ClubMembership.objects.filter(user=user).values("club_id")
        items = items.filter(club_id__in=memberships)
    elif scope == "past":
        items = items.filter(starts_at__lt=timezone.now()).order_by("-starts_at", "-pk")
    else:
        items = items.filter(starts_at__gte=timezone.now())
    interests = [tag for tag in user.profile.interests if tag in Profile.INTERESTS]
    if scope == "suggested":
        # Quoted JSON strings match complete tags, not partial words (SQLite compatible).
        match = Q(pk__in=[])
        for interest in interests:
            match |= Q(tags__icontains='"' + interest + '"')
        items = items.filter(match)
    return items, interests


@login_required
def events(request):
    profile = request.user.profile
    profile.events_seen_at = timezone.now()
    profile.save(update_fields=["events_seen_at"])
    context = app_context(request, "events")
    query = request.GET.get("q", "").strip()[:150]
    scope = request.GET.get("scope", "suggested")
    if scope not in EVENT_FILTERS:
        scope = "suggested"
    items, interests = scoped_events(request.user, scope)
    if query:
        items = items.filter(Q(title__icontains=query) | Q(description__icontains=query) | Q(location__icontains=query))
    context["map_events"] = event_map_data(items)
    context["event_filters"] = EVENT_FILTERS
    context.update({"events": Paginator(items, 12).get_page(request.GET.get("p")), "query": query, "scope": scope, "interests": interests})
    return render(request, "social/events.html", context)


@login_required
def event_detail(request, event_id):
    event = get_object_or_404(event_queryset(), pk=event_id)
    rsvp = event.rsvps.filter(user=request.user).first()
    in_chat = event.organizer_id == request.user.pk or (rsvp is not None and rsvp.status in EVENT_CHAT_STATUSES)
    context = app_context(request, "events")
    context.update({
        "event": event, "title": event.title,
        "rsvp": rsvp,
        # Hosts and attendees get a link to the event's group chat.
        "event_chat": event_conversation(event) if in_chat else None,
        "rsvp_choices": EventRSVP.Status.choices,
        "attendees": event.rsvps.filter(status=EventRSVP.Status.GOING).select_related("user"),
    })
    return render(request, "social/event_detail.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def event_form(request, event_id=None):
    event = get_object_or_404(Event, pk=event_id, organizer=request.user) if event_id else None
    form = EventForm(request.POST if request.method == "POST" else None, instance=event, user=request.user)
    if request.method == "POST" and form.is_valid():
        saved = form.save(commit=False)
        saved.organizer = request.user
        with transaction.atomic():
            saved.save()
            if event is None:
                # Every new event gets a group chat with its host already in it.
                event_conversation(saved)
        messages.success(request, "Event updated. Existing RSVPs are kept." if event else "Event published to the campus feed. Its group chat is ready in the Events tab of Messages.")
        return redirect("event_detail", event_id=saved.pk)
    context = app_context(request, "events")
    context.update({"event": event, "form": form, "title": "Edit event" if event else "Create event"})
    context["event_pin_settings"] = {
        "bounds": CAMPUS_MAP_BOUNDS,
        "presetLocations": EVENT_LOCATIONS,
        "minDistance": CUSTOM_PIN_MIN_DISTANCE_METERS,
        "reservedNames": form.reserved_location_names,
    }
    return render(request, "social/event_form.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def event_delete(request, event_id):
    event = get_object_or_404(Event, pk=event_id, organizer=request.user)
    if request.method == "POST":
        event.delete()
        messages.success(request, "Event deleted. Its RSVPs were removed too.")
        return redirect("events")
    context = app_context(request, "events")
    context.update({"event": event, "title": "Delete event"})
    return render(request, "social/event_confirm_delete.html", context)


@login_required
@require_POST
def event_rsvp(request, event_id):
    event = get_object_or_404(Event, pk=event_id, organizer__is_active=True)
    status = request.POST.get("status")
    if status == "remove":
        with transaction.atomic():
            event.rsvps.filter(user=request.user).delete()
            sync_event_chat_member(event, request.user)
        messages.success(request, "Your RSVP was removed.")
    elif status in EventRSVP.Status.values:
        with transaction.atomic():
            rsvp, created = EventRSVP.objects.get_or_create(event=event, user=request.user, defaults={"status": status})
            if not created and rsvp.status != status:
                rsvp.status = status
                rsvp.save(update_fields=["status", "updated_at"])
            joined_chat = sync_event_chat_member(event, request.user)
        if joined_chat:
            messages.success(request, "Your RSVP was saved, and you've been added to the event's group chat in the Events tab of Messages.")
        else:
            messages.success(request, "Your RSVP was saved. You can change it at any time.")
    else:
        return HttpResponseBadRequest("Choose a valid RSVP response.")
    return redirect("event_detail", event_id=event.pk)


def new_going_people_count(user):
    my_events = EventRSVP.objects.filter(user=user, status=EventRSVP.Status.GOING).values("event_id")
    others = EventRSVP.objects.filter(event_id__in=my_events, status=EventRSVP.Status.GOING).exclude(user=user)
    seen_at = user.profile.events_seen_at
    if seen_at is not None:
        others = others.filter(updated_at__gt=seen_at)
    return others.values("user_id").distinct().count()


def shuttle_data(request):
    try:
        routes = get_routes()

        route_id = request.GET.get("route")
        stop_id = request.GET.get("stop")

        if not route_id or not stop_id:
            return JsonResponse({
                "routes": routes,
            })

        try:
            route_id = int(route_id)
            stop_id = int(stop_id)
        except ValueError:
            return JsonResponse(
                {"error": "Invalid route or stop."},
                status=400,
            )

        selected_route = next(
            (r for r in routes if r["id"] == route_id),
            None,
        )

        if selected_route is None:
            return JsonResponse(
                {"error": "Route not found."},
                status=404,
            )

        valid_stop = any(
            stop["id"] == stop_id
            for stop in selected_route["stops"]
        )

        if not valid_stop:
            return JsonResponse(
                {"error": "Stop does not belong to route."},
                status=400,
            )

        arrivals = []

        if selected_route["running"]:
            arrivals = get_arrivals(route_id, stop_id)

        return JsonResponse({
            "route": selected_route,
            "arrivals": arrivals,
        })

    except (ValueError, TypeError, KeyError, requests.RequestException):
        return JsonResponse(
            {"error": "Shuttle information is temporarily unavailable."},
            status=503,
        )


# --- Clubs ---
@login_required
@require_http_methods(["GET"])
def clubs(request):
    query = request.GET.get("q", "").strip()[:150]
    category = request.GET.get("category", "")
    my_clubs = request.GET.get("scope") == "mine"
    directory = Club.objects.annotate(member_count=Count("memberships")).order_by("name", "pk")
    if query:
        directory = directory.filter(
            Q(name__icontains=query) | Q(description__icontains=query)
            | Q(meeting_info__icontains=query) | Q(tags__icontains=query)
        )
    if category in Club.Category.values:
        directory = directory.filter(category=category)
    else:
        category = ""
    if my_clubs:
        directory = directory.filter(Exists(ClubMembership.objects.filter(club_id=OuterRef("pk"), user=request.user)))

    context = app_context(request, "communities")
    context.update({
        "clubs": Paginator(directory, 12).get_page(request.GET.get("p")),
        "query": query,
        "category": category,
        "categories": Club.Category.choices,
        "my_clubs": my_clubs,
        "scope": "mine" if my_clubs else "",
    })
    return render(request, "social/clubs.html", context)


# Any student can join a club; only its officers can edit it, delete it, or change roles.
def officer_club(user, club_id):
    return get_object_or_404(
        Club, pk=club_id, memberships__user=user, memberships__role=ClubMembership.Role.OFFICER
    )


def is_last_officer(membership):
    return (
        membership.role == ClubMembership.Role.OFFICER
        and not membership.club.memberships.filter(role=ClubMembership.Role.OFFICER)
        .exclude(pk=membership.pk).exists()
    )


@login_required
def club_detail(request, club_id):
    club = get_object_or_404(Club, pk=club_id)
    memberships = list(club.memberships.select_related("user__profile"))
    for membership in memberships:
        person = membership.user
        person.display_name = student_name(person)
        person.initials = "".join(word[0] for word in person.display_name.split()[:2]).upper()
    membership = next((m for m in memberships if m.user_id == request.user.pk), None)
    context = app_context(request, "communities")
    context.update({
        "title": club.name,
        "club": club,
        "membership": membership,
        "is_officer": membership is not None and membership.role == ClubMembership.Role.OFFICER,
        # Members get a link to the club's group chat (officers post, everyone reads).
        "club_chat": club_conversation(club) if membership else None,
        "officers": [m for m in memberships if m.role == ClubMembership.Role.OFFICER],
        "members": [m for m in memberships if m.role == ClubMembership.Role.MEMBER],
        "member_count": len(memberships),
        "upcoming_events": event_queryset().filter(club=club, starts_at__gte=timezone.now()),
    })
    return render(request, "social/club_detail.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def club_form(request, club_id=None):
    club = officer_club(request.user, club_id) if club_id else None
    form = ClubForm(request.POST or None, request.FILES or None, instance=club)
    if request.method == "POST":
        # Bind even an empty submission so required-field errors are displayed.
        form = ClubForm(request.POST, request.FILES, instance=club)
        old_banner = club.banner.name if club else ""
        if form.is_valid():
            saved = form.save(commit=False)
            storage = saved.banner.storage
            try:
                with transaction.atomic():
                    if club is None:
                        saved.created_by = request.user
                    saved.save()
                    if club is None:
                        ClubMembership.objects.create(club=saved, user=request.user, role=ClubMembership.Role.OFFICER)
                        add_chat_member(club_conversation(saved), request.user)
                    if old_banner and old_banner != saved.banner.name:
                        transaction.on_commit(lambda: storage.delete(old_banner))
            except Exception:
                if saved.banner.name and saved.banner.name != old_banner and saved.banner._committed:
                    storage.delete(saved.banner.name)
                raise
            messages.success(request, "Club updated." if club else "Your club was created. You're its first officer.")
            return redirect("club_detail", club_id=saved.pk)
    context = app_context(request, "communities")
    context.update({"title": "Edit club" if club else "Start a club", "club": club, "form": form})
    return render(request, "social/club_form.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def club_delete(request, club_id):
    club = officer_club(request.user, club_id)
    if request.method == "POST":
        club.delete()
        messages.success(request, "Club deleted. Its events were kept but are no longer linked to it.")
        return redirect("communities")
    context = app_context(request, "communities")
    context.update({"title": "Delete club", "club": club})
    return render(request, "social/club_confirm_delete.html", context)


@login_required
@require_POST
def club_join(request, club_id):
    club = get_object_or_404(Club, pk=club_id)
    with transaction.atomic():
        _, created = ClubMembership.objects.get_or_create(club=club, user=request.user)
        sync_club_chat_member(club, request.user)
    if created:
        messages.success(request, f"You joined {club.name}.")
    return redirect("club_detail", club_id=club.pk)


@login_required
@require_POST
def club_leave(request, club_id):
    club = get_object_or_404(Club, pk=club_id)
    membership = club.memberships.filter(user=request.user).first()
    if membership is None:
        return redirect("club_detail", club_id=club.pk)
    if is_last_officer(membership):
        messages.error(request, "You're the only officer. Make someone else an officer or delete the club before leaving.")
        return redirect("club_detail", club_id=club.pk)
    with transaction.atomic():
        membership.delete()
        sync_club_chat_member(club, request.user)
    messages.success(request, f"You left {club.name}.")
    return redirect("club_detail", club_id=club.pk)


@login_required
@require_POST
def club_member_role(request, club_id, user_id):
    club = officer_club(request.user, club_id)
    membership = get_object_or_404(ClubMembership, club=club, user_id=user_id)
    role = request.POST.get("role")
    if role not in ClubMembership.Role.values:
        return HttpResponseBadRequest("Choose a valid role.")
    if role == ClubMembership.Role.MEMBER and is_last_officer(membership):
        messages.error(request, "A club needs at least one officer. Make someone else an officer first.")
        return redirect("club_detail", club_id=club.pk)
    if membership.role != role:
        membership.role = role
        membership.save(update_fields=["role"])
        name = student_name(membership.user)
        messages.success(request, f"{name} is now an officer." if role == ClubMembership.Role.OFFICER else f"{name} is now a member.")
    return redirect("club_detail", club_id=club.pk)
