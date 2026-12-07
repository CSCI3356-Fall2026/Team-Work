
from django.contrib import admin
from django.contrib import messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.contrib.admin.models import LogEntry, CHANGE
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.html import format_html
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
    Report,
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

    # Without these limits, anyone allowed to edit users could make themselves a
    # superuser or reset an administrator's password.
    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if request.user.is_superuser:
            return fields
        if obj is not None:
            # Google sign-in finds accounts by username, so a new one hands over the account.
            fields = (*fields, "username")
        return (*fields, "is_active", "is_staff", "is_superuser", "groups", "user_permissions")

    def can_manage_account(self, request, obj):
        return obj is None or request.user.is_superuser or not (obj.is_staff or obj.is_superuser)

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and self.can_manage_account(request, obj)

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and self.can_manage_account(request, obj)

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


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("id", "target_type", "reason", "reported_user", "preview", "status", "created_at")
    list_filter = ("status", "target_type", "reason", "created_at")
    search_fields = ("snapshot", "details", "reported_user__email", "reporter__email")
    list_select_related = ("reported_user",)
    actions = ["remove_content", "mark_resolved", "dismiss"]
    fields = (
        "target_type", "target_link", "reported_user", "snapshot", "reason", "details",
        "reporter", "created_at", "status", "reviewed_by", "reviewed_at",
    )
    # Reports are evidence, so moderators act on them without editing them.
    readonly_fields = fields

    def has_add_permission(self, request):
        return False

    @admin.display(description="Content")
    def preview(self, obj):
        return obj.snapshot[:80]

    @admin.display(description="Current content")
    def target_link(self, obj):
        target = obj.target
        if target is None:
            return "Deleted"
        try:
            url = reverse(f"admin:{target._meta.app_label}_{target._meta.model_name}_change", args=[target.pk])
        except NoReverseMatch:
            return str(target)  # Messages are private, so they have no admin page.
        return format_html('<a href="{}">{}</a>', url, target)

    def close(self, request, reports, status):
        """Close the open reports in a queryset and record who reviewed them."""
        open_reports = list(reports.filter(status=Report.Status.OPEN))
        Report.objects.filter(pk__in=[report.pk for report in open_reports]).update(
            status=status, reviewed_by=request.user, reviewed_at=timezone.now(),
        )
        for report in open_reports:
            self.log_change(request, report, f"Report closed: {Report.Status(status).label}")
        return len(open_reports)

    @admin.action(description="Dismiss: no action needed", permissions=["change"])
    def dismiss(self, request, queryset):
        count = self.close(request, queryset, Report.Status.DISMISSED)
        self.message_user(request, f"{count} report(s) dismissed.")

    @admin.action(description="Mark as action taken", permissions=["change"])
    def mark_resolved(self, request, queryset):
        count = self.close(request, queryset, Report.Status.RESOLVED)
        self.message_user(request, f"{count} report(s) resolved.")

    @admin.action(description="Remove the reported content", permissions=["change"])
    def remove_content(self, request, queryset):
        removed = 0
        # Several reports can be about the same content, so handle each target once.
        targets = set(
            queryset.filter(status=Report.Status.OPEN).values_list("target_type", "target_id")
        )
        for target_type, target_id in sorted(targets):
            if target_type == Report.Target.PERSON:
                self.message_user(
                    request, "Profiles can't be removed. Suspend the account from Users instead.", messages.WARNING
                )
                continue
            model = Report.target_model(target_type)
            if not request.user.has_perm(f"social.delete_{model._meta.model_name}"):
                self.message_user(
                    request, f"You don't have permission to remove a {model._meta.verbose_name}.", messages.ERROR
                )
                continue
            with transaction.atomic():
                target = model.objects.filter(pk=target_id).first()
                if target is not None:
                    target.delete()
                    removed += 1
                # Closes every open report about this content, including ones not selected.
                self.close(
                    request,
                    Report.objects.filter(target_type=target_type, target_id=target_id),
                    Report.Status.RESOLVED,
                )
        self.message_user(
            request, f"{removed} item(s) removed.", messages.SUCCESS if removed else messages.WARNING
        )
