from datetime import timedelta
from functools import partial
from math import ceil
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Case, Exists, F, Q, Value, When
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from .tags import extract_hashtags


def post_image_path(instance, filename):
    extension = filename.rsplit(".", 1)[-1].lower()
    return f"posts/{instance.post_id}/{uuid4().hex}.{extension}"


def profile_photo_path(instance, filename):
    extension = filename.rsplit(".", 1)[-1].lower()
    return f"profiles/{instance.user_id}/{uuid4().hex}.{extension}"


def profile_banner_path(instance, filename):
    extension = filename.rsplit(".", 1)[-1].lower()
    return f"profiles/{instance.user_id}/banners/{uuid4().hex}.{extension}"


class Profile(models.Model):
    MAJORS = [
        "Accounting", "Applied Psychology and Human Development", "Art History",
        "Biochemistry", "Biology", "Business Analytics", "Chemistry", "Classical Studies",
        "Communication", "Computer Science", "Economics", "Elementary Education",
        "English", "Environmental Geoscience", "Environmental Studies", "Film Studies",
        "Finance", "Geological Sciences", "History", "Human-Centered Engineering",
        "International Studies", "Linguistics", "Management and Leadership", "Marketing",
        "Mathematics", "Music", "Neuroscience", "Nursing", "Operations Management",
        "Philosophy", "Physics", "Political Science", "Psychology", "Romance Languages",
        "Secondary Education", "Sociology", "Studio Art", "Theatre", "Theology", "Undeclared",
    ]
    INTERESTS = [
        "Athletics", "Intramurals", "Fitness", "Outdoors", "Music", "Arts", "Film",
        "Gaming", "Tech", "Research", "Entrepreneurship", "Finance", "Politics",
        "Volunteering", "Faith and Service", "Food", "Travel", "Study Groups",
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    # Filled from Google on every sign-in; an uploaded photo takes priority.
    picture_url = models.URLField(max_length=1000, blank=True)
    photo = models.ImageField(upload_to=profile_photo_path, blank=True)
    banner = models.ImageField(upload_to=profile_banner_path, blank=True)
    class_year = models.PositiveSmallIntegerField(null=True, blank=True)
    major = models.CharField(max_length=100, blank=True)
    second_major = models.CharField(max_length=100, blank=True)
    interests = models.JSONField(default=list, blank=True)
    bio = models.TextField(max_length=300, blank=True)
    # Unsaved form input, kept so an interrupted session can resume.
    draft = models.JSONField(default=dict, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    events_seen_at = models.DateTimeField(null=True, blank=True)

    @property
    def is_complete(self):
        return self.completed_at is not None and bool(self.class_year and self.major)

    @property
    def avatar_url(self):
        return self.photo.url if self.photo else self.picture_url

    @property
    def majors(self):
        return [major for major in (self.major, self.second_major) if major]

    def __str__(self):
        return f"Profile for {self.user}"


@receiver(post_delete, sender=Profile)
def delete_profile_photo(sender, instance, using, **kwargs):
    for image in (instance.photo, instance.banner):
        if image.name:
            transaction.on_commit(
                partial(image.storage.delete, image.name), using=using
            )


class Post(models.Model):
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="posts",
    )
    body = models.TextField(max_length=3000, blank=True)
    tags = models.JSONField(default=list, blank=True)
    event = models.ForeignKey(
        "Event", on_delete=models.SET_NULL, null=True, blank=True, related_name="posts"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def hashtags(self):
        return extract_hashtags(self.body)

    class Meta:
        ordering = ["-created_at", "-pk"]

    @property
    def author_name(self):
        return (
            self.author.get_full_name().strip()
            or self.author.email.split("@")[0]
            or "Eagle"
        )

    @property
    def author_initials(self):
        return "".join(
            word[0] for word in self.author_name.split()[:2]
        ).upper()

    def __str__(self):
        return f"Post {self.pk} by {self.author}"


class PostImage(models.Model):
    post = models.ForeignKey(
        Post,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(upload_to=post_image_path)

    class Meta:
        ordering = ["pk"]


class Comment(models.Model):
    post = models.ForeignKey(
        Post,
        on_delete=models.CASCADE,
        related_name="comments",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="comments",
    )
    body = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

    @property
    def author_name(self):
        return (
            self.author.get_full_name().strip()
            or self.author.email.split("@")[0]
            or "Eagle"
        )

    def __str__(self):
        return f"Comment {self.pk} on post {self.post_id}"


class CommentReplyCooldown(models.Model):
    SECONDS = 15

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    last_submitted_at = models.DateTimeField()

    @classmethod
    def claim(cls, user):
        """Claim the interval inside the transaction that saves the submission."""
        now = timezone.now()
        if cls.objects.filter(
            user=user, last_submitted_at__lte=now - timedelta(seconds=cls.SECONDS),
        ).update(last_submitted_at=now):
            return True

        _, created = cls.objects.get_or_create(
            user=user, defaults={"last_submitted_at": now},
        )
        return created


class PostCooldown(models.Model):
    SECONDS = 60

    # Kept apart from Post so deleting a post does not reset the wait.
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    last_posted_at = models.DateTimeField()

    @classmethod
    def claim(cls, user):
        """Claim a post in the publishing transaction. Returns the seconds left to wait, or 0."""
        now = timezone.now()
        wait = timedelta(seconds=cls.SECONDS)
        # A conditional update means two simultaneous submissions cannot both succeed.
        if cls.objects.filter(user=user, last_posted_at__lte=now - wait).update(last_posted_at=now):
            return 0

        cooldown, created = cls.objects.get_or_create(user=user, defaults={"last_posted_at": now})
        if created:
            return 0
        return max(1, ceil((cooldown.last_posted_at + wait - now).total_seconds()))


@receiver(post_delete, sender=PostImage)
def delete_post_image_file(sender, instance, using, **kwargs):
    if instance.image.name:
        transaction.on_commit(
            partial(
                instance.image.storage.delete,
                instance.image.name,
            ),
            using=using,
        )


def listing_photo_path(instance, filename):
    extension = filename.rsplit(".", 1)[-1].lower()
    return f"listings/{instance.seller_id}/{uuid4().hex}.{extension}"


class Listing(models.Model):
    class Category(models.TextChoices):
        TEXTBOOKS = "textbooks", "Textbooks"
        DORM_DECOR = "dorm-decor", "Dorm Decor"
        APPAREL = "apparel", "BC Apparel"
        TICKETS = "tickets", "Event Tickets"
        ELECTRONICS = "electronics", "Electronics"
        OTHER = "other", "Other"

    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="listings"
    )
    title = models.CharField(max_length=150)
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    category = models.CharField(max_length=20, choices=Category.choices)
    description = models.TextField(max_length=5000)
    photo = models.ImageField(upload_to=listing_photo_path)
    is_sold = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    @property
    def seller_name(self):
        return self.seller.get_full_name().strip() or self.seller.email.split("@")[0] or self.seller.username

    def __str__(self):
        return self.title


class ListingPostingCooldown(models.Model):
    MINUTES = 5
    DAILY_LIMIT = 4
    COOLDOWN_ERROR = f"Wait {MINUTES} minutes between marketplace listings."
    DAILY_LIMIT_ERROR = f"You can post up to {DAILY_LIMIT} marketplace listings per day."

    seller = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    last_posted_at = models.DateTimeField()
    posting_date = models.DateField(null=True)
    daily_count = models.PositiveSmallIntegerField(default=0)

    @classmethod
    def claim(cls, seller):
        """Reserve a listing slot in the publishing transaction, or return an error."""
        now = timezone.now()
        today = timezone.localdate(now, timezone.get_default_timezone())
        cutoff = now - timedelta(minutes=cls.MINUTES)
        listings = Listing.objects.filter(seller=seller)
        recent_listings = listings.filter(created_at__gt=cutoff)
        cooldowns = cls.objects.filter(seller=seller)

        if cooldowns.filter(
            ~Exists(recent_listings), last_posted_at__lte=cutoff,
        ).exclude(posting_date=today, daily_count__gte=cls.DAILY_LIMIT).update(
            last_posted_at=now,
            posting_date=today,
            daily_count=Case(
                When(posting_date=today, then=F("daily_count") + 1),
                default=Value(1),
            ),
        ):
            return None

        cooldown = cooldowns.first()
        if cooldown is not None:
            if cooldown.posting_date == today and cooldown.daily_count >= cls.DAILY_LIMIT:
                return cls.DAILY_LIMIT_ERROR
            return cls.COOLDOWN_ERROR

        daily_count = listings.filter(created_at__date=today).count()
        if daily_count >= cls.DAILY_LIMIT:
            return cls.DAILY_LIMIT_ERROR
        if recent_listings.exists():
            return cls.COOLDOWN_ERROR

        _, created = cls.objects.get_or_create(
            seller=seller,
            defaults={"last_posted_at": now, "posting_date": today, "daily_count": daily_count + 1},
        )
        return None if created else cls.COOLDOWN_ERROR


@receiver(post_delete, sender=Listing)
def delete_listing_photo(sender, instance, using, **kwargs):
    if instance.photo.name:
        transaction.on_commit(
            partial(instance.photo.storage.delete, instance.photo.name), using=using
        )


class Conversation(models.Model):
    title = models.CharField(max_length=100, blank=True)
    # Set when a buyer starts the conversation from a marketplace listing.
    # Kept nullable so deleting a listing never deletes the conversation history.
    listing = models.ForeignKey(
        Listing,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations",
    )
    # True for conversations started from a marketplace listing. Stored separately from
    # `listing` so the thread stays in the Marketplace inbox tab after the listing is deleted.
    is_marketplace = models.BooleanField(default=False)
    # A club's group chat: every member is in it, and only officers can post.
    club = models.OneToOneField(
        "Club",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="conversation",
    )
    # An event's group chat: the host plus everyone who RSVPs going or interested.
    event = models.OneToOneField(
        "Event",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="conversation",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.title or f"Conversation {self.pk}"


class ConversationMember(models.Model):
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="conversation_memberships",
    )
    joined_at = models.DateTimeField(auto_now_add=True)
    last_read_message_id = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["conversation", "user"],
                name="unique_conversation_member",
            ),
        ]

    def __str__(self):
        return f"{self.user} in {self.conversation}"


class Message(models.Model):
    MAX_BODY_LENGTH = 4000

    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_messages",
    )
    body = models.CharField(max_length=MAX_BODY_LENGTH, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(latitude__isnull=True, longitude__isnull=True)
                    | Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name="message_has_both_pin_coordinates",
            ),
        ]

    @property
    def has_meetup_pin(self):
        return self.latitude is not None and self.longitude is not None

    def __str__(self):
        return f"Message from {self.sender} in {self.conversation}"


class Connection(models.Model):
    """A friend request; it becomes a connection once the recipient accepts it."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"

    from_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_connections",
    )
    to_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="received_connections",
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["from_user", "to_user"], name="unique_connection_request"),
            models.CheckConstraint(condition=~Q(from_user=F("to_user")), name="no_self_connection"),
        ]

    @classmethod
    def between(cls, user, other):
        """The request between two students in either direction, if any."""
        return cls.objects.filter(
            Q(from_user=user, to_user=other) | Q(from_user=other, to_user=user)
        ).first()

    @classmethod
    def connected_user_ids(cls, user):
        pairs = cls.objects.filter(
            Q(from_user=user) | Q(to_user=user), status=cls.Status.ACCEPTED
        ).values_list("from_user_id", "to_user_id")
        return {from_id if to_id == user.pk else to_id for from_id, to_id in pairs}

    def other_user(self, user):
        return self.to_user if self.from_user_id == user.pk else self.from_user

    def __str__(self):
        return f"{self.from_user} → {self.to_user} ({self.status})"


class Event(models.Model):
    class Category(models.TextChoices):
        SOCIAL = "social", "Social event"
        CLUB = "club", "Club event"
        PROFESSIONAL = "professional", "Professional event"
        ACADEMIC = "academic", "Academic event"
        ATHLETICS = "athletics", "Athletics event"
        SERVICE = "service", "Service event"
        OTHER = "other", "Other event"

    category = models.CharField(max_length=20, choices=Category.choices, blank=True)

    organizer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="events")
    club = models.ForeignKey("Club", on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    title = models.CharField(max_length=150)
    starts_at = models.DateTimeField()
    location = models.CharField(max_length=200)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    description = models.TextField(max_length=2000)
    tags = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["starts_at", "pk"]

    @property
    def hashtags(self):
        return extract_hashtags(f"{self.title} {self.description}")

    def __str__(self):
        return self.title


class EventRSVP(models.Model):
    class Status(models.TextChoices):
        GOING = "going", "Going"
        INTERESTED = "interested", "Interested"
        NOT_GOING = "not_going", "Not going"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="rsvps")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="event_rsvps")
    status = models.CharField(max_length=12, choices=Status.choices)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["event", "user"], name="unique_event_rsvp")]


# Clubs: any student can join; officers manage the club and its members.
def club_banner_path(instance, filename):
    extension = filename.rsplit(".", 1)[-1].lower()
    return f"clubs/{uuid4().hex}.{extension}"


class Club(models.Model):
    class Category(models.TextChoices):
        ACADEMIC = "academic", "Academic"
        ARTS = "arts", "Arts & Performance"
        CULTURAL = "cultural", "Cultural"
        PROFESSIONAL = "professional", "Professional"
        SERVICE = "service", "Service"
        SPORTS = "sports", "Sports & Recreation"
        RELIGIOUS = "religious", "Faith & Spirituality"
        OTHER = "other", "Other"

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(max_length=2000)
    category = models.CharField(max_length=20, choices=Category.choices)
    tags = models.JSONField(default=list, blank=True)
    meeting_info = models.CharField(max_length=200, blank=True)
    contact_email = models.EmailField(blank=True)
    banner = models.ImageField(upload_to=club_banner_path, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="clubs_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "pk"]

    def is_officer(self, user):
        return self.memberships.filter(user=user, role=ClubMembership.Role.OFFICER).exists()

    def __str__(self):
        return self.name


class ClubMembership(models.Model):
    class Role(models.TextChoices):
        MEMBER = "member", "Member"
        OFFICER = "officer", "Officer"

    club = models.ForeignKey(Club, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="club_memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["joined_at", "pk"]
        constraints = [models.UniqueConstraint(fields=["club", "user"], name="unique_club_membership")]

    def __str__(self):
        return f"{self.user} in {self.club} ({self.role})"


@receiver(post_delete, sender=Club)
def delete_club_banner(sender, instance, using, **kwargs):
    if instance.banner.name:
        transaction.on_commit(
            partial(instance.banner.storage.delete, instance.banner.name), using=using
        )


class Report(models.Model):
    """A student's report about content or another student, reviewed in the admin."""

    DAILY_LIMIT = 10

    class Target(models.TextChoices):
        POST = "post", "Post"
        COMMENT = "comment", "Comment"
        LISTING = "listing", "Listing"
        EVENT = "event", "Event"
        CLUB = "club", "Club"
        PERSON = "person", "Profile"
        MESSAGE = "message", "Message"

    class Reason(models.TextChoices):
        SPAM = "spam", "Spam or advertising"
        HARASSMENT = "harassment", "Harassment or bullying"
        HATE = "hate", "Hate speech"
        SCAM = "scam", "Scam or fraud"
        INAPPROPRIATE = "inappropriate", "Sexual or violent content"
        SAFETY = "safety", "Safety concern"
        IMPERSONATION = "impersonation", "Pretending to be someone else"
        OTHER = "other", "Something else"

    class Status(models.TextChoices):
        OPEN = "open", "Under review"
        RESOLVED = "resolved", "Action taken"
        DISMISSED = "dismissed", "No action needed"

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports_made"
    )
    # A type and id instead of a foreign key, so the report outlives deleted content.
    target_type = models.CharField(max_length=10, choices=Target.choices)
    target_id = models.PositiveBigIntegerField()
    reported_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="reports_received",
    )
    # What the content said when it was reported, in case the author edits or deletes it.
    snapshot = models.TextField(blank=True)
    reason = models.CharField(max_length=15, choices=Reason.choices)
    details = models.TextField(max_length=1000, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="reports_reviewed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["target_type", "target_id"], name="report_target")]
        constraints = [
            models.UniqueConstraint(
                fields=["reporter", "target_type", "target_id"],
                condition=Q(status="open"),
                name="one_open_report_per_target",
            ),
        ]

    @classmethod
    def target_model(cls, target_type):
        return {
            cls.Target.POST: Post,
            cls.Target.COMMENT: Comment,
            cls.Target.LISTING: Listing,
            cls.Target.EVENT: Event,
            cls.Target.CLUB: Club,
            cls.Target.PERSON: get_user_model(),
            cls.Target.MESSAGE: Message,
        }[target_type]

    @property
    def target(self):
        """The reported object, or None if it has been deleted."""
        return self.target_model(self.target_type).objects.filter(pk=self.target_id).first()

    def __str__(self):
        return f"{self.get_target_type_display()} {self.target_id}: {self.get_reason_display()}"
