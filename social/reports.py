"""Student reports. Moderators review them in the Django admin (see admin.py)."""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from .forms import ReportForm
from .models import Club, Comment, Event, Listing, Message, Post, Report
from .views import app_context, student_name, students

DAILY_LIMIT_ERROR = f"You can send up to {Report.DAILY_LIMIT} reports per day."

# The sidebar item to highlight while reporting each kind of content.
TARGET_PAGES = {
    Report.Target.POST: "home",
    Report.Target.COMMENT: "home",
    Report.Target.LISTING: "marketplace",
    Report.Target.EVENT: "events",
    Report.Target.CLUB: "communities",
    Report.Target.PERSON: "connections",
    Report.Target.MESSAGE: "message_inbox",
}


def visible_targets(user, target_type):
    """Content of this type the student can see, so reporting never reveals anything hidden."""
    Target = Report.Target
    if target_type == Target.POST:
        return Post.objects.filter(author__is_active=True)
    if target_type == Target.COMMENT:
        return Comment.objects.filter(author__is_active=True, post__author__is_active=True)
    if target_type == Target.LISTING:
        return Listing.objects.filter(Q(is_sold=False, seller__is_active=True) | Q(seller=user))
    if target_type == Target.EVENT:
        return Event.objects.filter(organizer__is_active=True)
    if target_type == Target.CLUB:
        return Club.objects.all()
    if target_type == Target.PERSON:
        return students(user)
    if target_type == Target.MESSAGE:
        return Message.objects.filter(conversation__memberships__user=user)
    raise Http404("Unknown report type.")


def describe_target(target_type, target):
    """Return the person responsible for the content and the text a moderator needs to see."""
    Target = Report.Target
    if target_type == Target.POST:
        return target.author, target.body or "(no text)"
    if target_type == Target.COMMENT:
        return target.author, target.body
    if target_type == Target.LISTING:
        return target.seller, f"{target.title}\n{target.description}"
    if target_type == Target.EVENT:
        return target.organizer, f"{target.title}\n{target.description}"
    if target_type == Target.CLUB:
        return target.created_by, f"{target.name}\n{target.description}"
    if target_type == Target.MESSAGE:
        return target.sender, target.body or "(meetup pin)"
    # Bios are private to connections, so only the name is copied into the report.
    return target, student_name(target)


@login_required
@require_http_methods(["GET", "POST"])
def report_create(request, target_type, target_id):
    target = get_object_or_404(visible_targets(request.user, target_type), pk=target_id)
    owner, snapshot = describe_target(target_type, target)
    label = Report.Target(target_type).label.lower()
    mine = Report.objects.filter(reporter=request.user)
    already_reported = f"You already reported this {label}. It's still under review."

    if owner == request.user:
        messages.error(request, f"You can't report your own {label}.")
        return redirect("my_reports")
    if mine.filter(target_type=target_type, target_id=target_id, status=Report.Status.OPEN).exists():
        messages.info(request, already_reported)
        return redirect("my_reports")

    form = ReportForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        if mine.filter(created_at__gt=timezone.now() - timedelta(days=1)).count() >= Report.DAILY_LIMIT:
            form.add_error(None, DAILY_LIMIT_ERROR)
        else:
            report = form.save(commit=False)
            report.reporter = request.user
            report.target_type = target_type
            report.target_id = target_id
            report.reported_user = owner
            report.snapshot = snapshot
            try:
                with transaction.atomic():
                    report.save()
            except IntegrityError:
                # A double-clicked submit button: the first request already saved it.
                messages.info(request, already_reported)
            else:
                messages.success(request, "Thanks for speaking up. A moderator will review your report.")
            return redirect("my_reports")

    context = app_context(request, TARGET_PAGES[target_type])
    context.update({
        "title": f"Report {label}",
        "form": form,
        "label": label,
        "snapshot": snapshot,
    })
    return render(request, "social/report_form.html", context)


@login_required
@require_GET
def my_reports(request):
    reports = Report.objects.filter(reporter=request.user)
    context = app_context(request, "profile")
    context.update({
        "title": "My reports",
        "reports": Paginator(reports, 10).get_page(request.GET.get("p")),
    })
    return render(request, "social/my_reports.html", context)
