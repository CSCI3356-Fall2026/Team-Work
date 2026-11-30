
from django.contrib import admin
from django.contrib import messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.contrib.admin.models import LogEntry, CHANGE
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from .models import (
    Club,
    ClubMembership,
    Profile,
    Post,
    PostImage,
    Comment,
    Listing,
    Event,
    EventRSVP,
    Connection,
)


admin.site.site_header = "Eagle Net Administration"
admin.site.site_title = "Eagle Net Admin"
admin.site.index_title = "Platform Management"


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "class_year", "major", "completed_at")
    search_fields = ("user__username", "user__email", "major")
    list_filter = ("class_year", "major")
    readonly_fields = ("completed_at",)


class PostImageInline(admin.TabularInline):
    model = PostImage
    extra = 0


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = ("id", "author", "body_preview", "created_at")
    search_fields = ("body", "author__email")
    list_filter = ("created_at",)
    readonly_fields = ("created_at",)
    inlines = [PostImageInline]

    @admin.display(description="Post")
    def body_preview(self, obj):
        return obj.body[:80]


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("id", "author", "post", "body_preview", "created_at")
    search_fields = ("body", "author__email")
    list_filter = ("created_at",)
    readonly_fields = ("created_at",)

    @admin.display(description="Comment")
    def body_preview(self, obj):
        return obj.body[:80]


@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = ("title", "seller", "price", "category", "is_sold", "created_at")
    search_fields = ("title", "description", "seller__email")
    list_filter = ("category", "is_sold", "created_at")
    readonly_fields = ("created_at",)


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("title", "organizer", "category", "starts_at", "location")
    search_fields = ("title", "description", "organizer__email")
    list_filter = ("category", "starts_at")
    readonly_fields = ("created_at", "updated_at")


@admin.register(EventRSVP)
class EventRSVPAdmin(admin.ModelAdmin):
    list_display = ("event", "user", "status", "updated_at")
    search_fields = ("event__title", "user__email")
    list_filter = ("status",)
    readonly_fields = ("updated_at",)


@admin.register(Connection)
class ConnectionAdmin(admin.ModelAdmin):
    list_display = ("from_user", "to_user", "status", "created_at")
    search_fields = ("from_user__email", "to_user__email")
    list_filter = ("status",)
    readonly_fields = ("created_at", "accepted_at")


class EagleNetUserAdmin(UserAdmin):
    actions = [
        "suspend_users",
        "reactivate_users",
    ]

    def has_manage_accounts_permission(self, request):
        return (
            request.user.is_active
            and request.user.is_staff
            and (
                request.user.is_superuser
                or request.user.groups.filter(
                    name="Campus Administrator"
                ).exists()
            )
        )

    def update_account_status(self, request, queryset, active):
        if not self.has_manage_accounts_permission(request):
            raise PermissionDenied

        eligible_users = queryset.filter(
            is_staff=False,
            is_superuser=False,
            is_active=not active,
        ).exclude(
            pk=request.user.pk
        ).exclude(
            groups__name__in=[
                "Moderator",
                "Campus Administrator",
            ]
        ).distinct()

        updated = 0

        for user in eligible_users:
            user.is_active = active
            user.save(update_fields=["is_active"])

            LogEntry.objects.create(
                user_id=request.user.pk,
                content_type=ContentType.objects.get_for_model(User),
                object_id=str(user.pk),
                object_repr=str(user),
                action_flag=CHANGE,
                change_message=(
                    "Account reactivated"
                    if active
                    else "Account suspended"
                ),
            )

            updated += 1

        status = "reactivated" if active else "suspended"

        self.message_user(
            request,
            f"{updated} student account(s) {status}.",
            messages.SUCCESS if updated else messages.WARNING,
        )

    @admin.action(
        description="Suspend selected student accounts",
        permissions=["manage_accounts"],
    )
    def suspend_users(self, request, queryset):
        self.update_account_status(request, queryset, False)

    @admin.action(
        description="Reactivate selected student accounts",
        permissions=["manage_accounts"],
    )
    def reactivate_users(self, request, queryset):
        self.update_account_status(request, queryset, True)


admin.site.unregister(User)
admin.site.register(User, EagleNetUserAdmin)


class ClubMembershipInline(admin.TabularInline):
    model = ClubMembership
    extra = 0
    readonly_fields = ("joined_at",)


@admin.register(Club)
class ClubAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "created_by", "created_at")
    search_fields = ("name", "description", "created_by__email")
    list_filter = ("category",)
    readonly_fields = ("created_at", "updated_at")
    inlines = [ClubMembershipInline]
