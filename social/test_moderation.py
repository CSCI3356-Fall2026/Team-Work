"""Tests for cooldowns, reports, the moderation admin, and account security."""

import time
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .forms import EventForm
from .models import (
    Club,
    Comment,
    Conversation,
    ConversationMember,
    Event,
    Listing,
    Message,
    Post,
    PostCooldown,
    Report,
)
from .tests import complete_profile


class ModerationTestCase(TestCase):
    """Two students, with the campus services behind the feed switched off."""

    def setUp(self):
        for name in ("get_dining_updates", "get_routes"):
            patcher = patch(f"social.views.{name}", return_value=[])
            patcher.start()
            self.addCleanup(patcher.stop)
        self.student = self.make_user("student")
        self.author = self.make_user("author")
        self.client.force_login(self.student)

    def make_user(self, name, **kwargs):
        user = get_user_model().objects.create_user(
            username=name, email=f"{name}@bc.edu", first_name=name.title(), **kwargs
        )
        complete_profile(user)
        return user

    def make_staff(self, name, *permissions):
        user = self.make_user(name, is_staff=True)
        found = Permission.objects.filter(codename__in=permissions)
        self.assertEqual(found.count(), len(permissions))
        user.user_permissions.set(found)
        return user

    def make_event(self, **kwargs):
        return Event.objects.create(**{
            "organizer": self.author, "title": "Picnic", "description": "Free food",
            "location": "Gasson Hall", "starts_at": timezone.now() + timedelta(days=1),
        } | kwargs)

    def make_listing(self):
        return Listing.objects.create(
            seller=self.author, title="Lamp", price=5, category="other", description="Bright", photo="lamp.png"
        )


class PostCooldownTests(ModerationTestCase):
    url = "/posts/create/"

    def test_second_post_is_blocked_and_keeps_its_text(self):
        self.assertRedirects(self.client.post(self.url, {"body": "First"}), reverse("home"))
        response = self.client.post(self.url, {"body": "Second"})
        self.assertContains(response, "posting too quickly")
        self.assertContains(response, "Second</textarea>")
        self.assertEqual(Post.objects.get().body, "First")

    def test_blocked_post_does_not_hold_the_database_lock(self):
        self.client.post(self.url, {"body": "First"})
        # TestCase itself wraps each test in transactions, so compare the nesting.
        depth = len(connection.savepoint_ids)
        depths = []

        def dining():
            depths.append(len(connection.savepoint_ids))
            return []

        with patch("social.views.get_dining_updates", side_effect=dining):
            self.client.post(self.url, {"body": "Second"})
        self.assertEqual(depths, [depth])

    def test_wait_counts_down_then_expires(self):
        now = timezone.now()
        with patch("social.models.timezone.now", return_value=now) as clock:
            self.assertEqual(PostCooldown.claim(self.student), 0)
            clock.return_value = now + timedelta(seconds=20)
            self.assertEqual(PostCooldown.claim(self.student), 40)
            clock.return_value = now + timedelta(seconds=59.5)
            self.assertEqual(PostCooldown.claim(self.student), 1)
            clock.return_value = now + timedelta(seconds=60)
            self.assertEqual(PostCooldown.claim(self.student), 0)

    def test_deleting_a_post_does_not_reset_the_wait(self):
        self.client.post(self.url, {"body": "First"})
        self.client.post(reverse("delete_post", args=[Post.objects.get().pk]))
        self.client.post(self.url, {"body": "Second"})
        self.assertFalse(Post.objects.exists())

    def test_invalid_posts_and_other_students_do_not_use_up_a_turn(self):
        self.client.post(self.url, {"body": ""})
        self.client.post(self.url, {"body": "Valid"})
        self.client.force_login(self.author)
        self.client.post(self.url, {"body": "Also valid"})
        self.assertEqual(Post.objects.count(), 2)


class MessageCooldownTests(ModerationTestCase):
    def test_new_conversations_are_limited(self):
        data = {"recipients": self.author.email, "body": "Hello"}
        self.client.post(reverse("new_conversation"), data)
        response = self.client.post(reverse("new_conversation"), data)
        self.assertContains(response, "Wait 15 seconds")
        self.assertEqual(Conversation.objects.count(), 1)

    def test_seller_messages_are_limited(self):
        url = reverse("listing_message", args=[self.make_listing().pk])
        self.client.post(url, {"body": "Available?"})
        response = self.client.post(url, {"body": "Second question"})
        self.assertContains(response, "Wait 15 seconds between comments and messages.")
        self.assertContains(response, "Second question</textarea>")
        self.assertEqual(Message.objects.count(), 1)


class ReportTests(ModerationTestCase):
    def setUp(self):
        super().setUp()
        self.post = Post.objects.create(author=self.author, body="Buy followers now")
        self.url = self.report_url("post", self.post)
        self.data = {"reason": "spam", "details": ""}

    def report_url(self, target_type, target):
        return reverse("report_create", args=[target_type, target.pk])

    def test_student_reports_a_post(self):
        self.assertContains(self.client.get(self.url), "Buy followers now")
        self.assertRedirects(self.client.post(self.url, self.data), reverse("my_reports"))
        report = Report.objects.get()
        self.assertEqual((report.reporter, report.reported_user), (self.student, self.author))
        self.assertEqual((report.snapshot, report.status), ("Buy followers now", Report.Status.OPEN))
        self.assertEqual(report.target, self.post)

    def test_report_outlives_the_content(self):
        self.client.post(self.url, self.data)
        self.post.delete()
        report = Report.objects.get()
        self.assertIsNone(report.target)
        self.assertEqual(report.snapshot, "Buy followers now")

    def test_report_keeps_the_whole_text(self):
        self.post.body = "a" * 2990 + "threat"
        self.post.save()
        self.client.post(self.url, self.data)
        self.assertEqual(Report.objects.get().snapshot, self.post.body)

    def test_every_type_can_be_reported(self):
        conversation = Conversation.objects.create()
        for user in (self.student, self.author):
            ConversationMember.objects.create(conversation=conversation, user=user)
        targets = {
            "post": self.post,
            "comment": Comment.objects.create(post=self.post, author=self.author, body="Rude"),
            "listing": self.make_listing(),
            "event": self.make_event(),
            "club": Club.objects.create(name="Club", description="Hi", category="other", created_by=self.author),
            "person": self.author,
            "message": Message.objects.create(conversation=conversation, sender=self.author, body="Hey"),
        }
        self.assertEqual(set(targets), set(Report.Target.values))
        for target_type, target in targets.items():
            with self.subTest(target_type):
                self.client.post(self.report_url(target_type, target), self.data)
                report = Report.objects.get(target_type=target_type)
                self.assertEqual((report.target, report.reported_user), (target, self.author))

        pages = {
            "post": reverse("home"),
            "comment": reverse("home"),
            "listing": reverse("listing_detail", args=[targets["listing"].pk]),
            "event": reverse("event_detail", args=[targets["event"].pk]),
            "club": reverse("club_detail", args=[targets["club"].pk]),
            "person": reverse("person_profile", args=[self.author.pk]),
            "message": reverse("message_conversation", args=[conversation.pk]),
        }
        for target_type, page in pages.items():
            link = self.report_url(target_type, targets[target_type])
            with self.subTest(f"{target_type} link"):
                self.client.force_login(self.student)
                self.assertContains(self.client.get(page), link)
                if target_type != "person":
                    self.client.force_login(self.author)
                    self.assertNotContains(self.client.get(page), link)

    def test_reason_is_required_and_other_needs_details(self):
        for data in ({}, {"reason": "unknown"}, {"reason": "other", "details": "  "}):
            with self.subTest(data):
                self.assertTrue(self.client.post(self.url, data).context["form"].errors)
        self.client.post(self.url, {"reason": "other", "details": "Wrong building"})
        self.assertEqual(Report.objects.get().details, "Wrong building")

    def test_one_open_report_per_item(self):
        for _ in range(2):
            self.client.post(self.url, self.data)
        self.assertEqual(Report.objects.count(), 1)
        Report.objects.update(status=Report.Status.DISMISSED)
        self.client.post(self.url, self.data)
        self.assertEqual(Report.objects.count(), 2)

    def test_database_refuses_duplicate_open_reports(self):
        values = {"reporter": self.student, "target_type": "post", "target_id": self.post.pk, "reason": "spam"}
        Report.objects.create(**values)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Report.objects.create(**values)

    def test_daily_limit(self):
        for number in range(Report.DAILY_LIMIT):
            Report.objects.create(reporter=self.student, target_type="post", target_id=1000 + number, reason="spam")
        self.assertContains(self.client.post(self.url, self.data), "up to 10 reports per day")
        Report.objects.update(created_at=timezone.now() - timedelta(days=2))
        self.assertRedirects(self.client.post(self.url, self.data), reverse("my_reports"))

    def test_own_content_and_unknown_targets_are_refused(self):
        self.client.force_login(self.author)
        self.client.post(self.url, self.data)
        for args in (["post", 99999], ["unknown", self.post.pk]):
            self.assertEqual(self.client.post(reverse("report_create", args=args), self.data).status_code, 404)
        self.assertFalse(Report.objects.exists())

    def test_private_content_stays_private(self):
        conversation = Conversation.objects.create()
        ConversationMember.objects.create(conversation=conversation, user=self.author)
        message = Message.objects.create(conversation=conversation, sender=self.author, body="Secret")
        sold = self.make_listing()
        sold.is_sold = True
        sold.save()
        self.assertEqual(self.client.get(self.report_url("message", message)).status_code, 404)
        self.assertEqual(self.client.get(self.report_url("listing", sold)).status_code, 404)
        self.author.profile.bio = "Connections only"
        self.author.profile.save()
        self.assertNotContains(self.client.get(self.report_url("person", self.author)), "Connections only")

    def test_my_reports_shows_only_mine(self):
        self.client.post(self.url, self.data)
        self.assertContains(self.client.get(reverse("my_reports")), "Under review")
        self.client.force_login(self.author)
        response = self.client.get(reverse("my_reports"))
        self.assertNotContains(response, "Buy followers now")
        self.assertContains(response, "You haven't reported anything.", html=False)

    def test_login_required(self):
        self.client.logout()
        for url in (self.url, reverse("my_reports")):
            self.assertRedirects(self.client.get(url), f"{reverse('landing')}?next={url}")


class ReportAdminTests(ModerationTestCase):
    url = "/admin/social/report/"

    def setUp(self):
        super().setUp()
        self.post = Post.objects.create(author=self.author, body="Spam")
        self.report = self.make_report(self.student)
        self.moderator = self.make_staff("moderator", "view_report", "change_report", "delete_post")
        self.client.force_login(self.moderator)

    def make_report(self, reporter, target_type="post", target=None):
        return Report.objects.create(
            reporter=reporter, target_type=target_type, target_id=(target or self.post).pk,
            reported_user=self.author, snapshot="Spam", reason="spam",
        )

    def run_action(self, action):
        return self.client.post(self.url, {"action": action, "_selected_action": [self.report.pk]}, follow=True)

    def assert_status(self, status):
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, status)

    def test_pages_render_and_reports_are_read_only(self):
        self.assertContains(self.client.get(self.url), "Spam")
        change = f"{self.url}{self.report.pk}/change/"
        self.assertContains(self.client.get(change), f"/admin/social/post/{self.post.pk}/change/")
        self.client.post(change, {"status": "dismissed", "snapshot": "Edited"})
        self.assert_status(Report.Status.OPEN)
        self.assertEqual(self.report.snapshot, "Spam")
        self.assertEqual(self.client.get(f"{self.url}add/").status_code, 403)

    def test_dismiss_keeps_content_and_records_reviewer(self):
        self.run_action("dismiss")
        self.assert_status(Report.Status.DISMISSED)
        self.assertEqual(self.report.reviewed_by, self.moderator)
        self.assertIsNotNone(self.report.reviewed_at)
        self.assertTrue(Post.objects.exists())

    def test_closed_reports_are_not_changed_again(self):
        self.run_action("dismiss")
        self.run_action("mark_resolved")
        self.run_action("remove_content")
        self.assert_status(Report.Status.DISMISSED)
        self.assertTrue(Post.objects.exists())

    def test_remove_deletes_content_and_closes_every_report_about_it(self):
        other = self.make_report(self.make_user("second"))
        unrelated = Report.objects.create(
            reporter=self.student, target_type="comment", target_id=self.post.pk, reason="spam"
        )
        self.run_action("remove_content")
        self.assertFalse(Post.objects.exists())
        self.assert_status(Report.Status.RESOLVED)
        other.refresh_from_db()
        unrelated.refresh_from_db()
        self.assertEqual((other.status, unrelated.status), ("resolved", "open"))

    def test_remove_needs_delete_permission(self):
        self.client.force_login(self.make_staff("limited", "view_report", "change_report"))
        self.assertContains(self.run_action("remove_content"), "have permission to remove a post")
        self.assertTrue(Post.objects.exists())
        self.assert_status(Report.Status.OPEN)

    def test_remove_never_deletes_accounts(self):
        self.report = self.make_report(self.student, "person", self.author)
        self.client.force_login(get_user_model().objects.create_superuser("root"))
        self.run_action("remove_content")
        self.author.refresh_from_db()
        self.assert_status(Report.Status.OPEN)

    def test_students_and_viewers_cannot_act(self):
        for user in (self.student, self.make_staff("viewer", "view_report")):
            self.client.force_login(user)
            for action in ("dismiss", "mark_resolved", "remove_content"):
                self.run_action(action)
                self.assert_status(Report.Status.OPEN)


class SuspendedAccountTests(ModerationTestCase):
    def test_content_is_hidden_until_reactivated(self):
        post = Post.objects.create(author=self.author, body="Suspended post")
        mine = Post.objects.create(author=self.student, body="My post")
        Comment.objects.create(post=mine, author=self.author, body="Suspended comment")
        listing = self.make_listing()
        detail = reverse("listing_detail", args=[listing.pk])
        event = self.make_event(title="Suspended event")
        mine.event = event
        mine.save()
        self.client.post(reverse("listing_message", args=[listing.pk]), {"body": "Hi"})
        thread = reverse("message_conversation", args=[listing.conversations.get().pk])
        self.assertContains(self.client.get(thread), f'href="{detail}"')

        self.author.is_active = False
        self.author.save()
        home = self.client.get(reverse("home"))
        self.assertNotContains(home, "Suspended post")
        self.assertNotContains(home, "Suspended comment")
        self.assertEqual(len(self.client.get(reverse("marketplace")).context["listings"]), 0)
        self.assertNotContains(home, reverse("event_detail", args=[event.pk]))
        hidden = [detail, reverse("event_detail", args=[event.pk])]
        for target_type, target in (("post", post), ("event", event), ("listing", listing)):
            hidden.append(reverse("report_create", args=[target_type, target.pk]))
        for url in hidden:
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 404)
        comment = self.client.post(reverse("add_comment", args=[post.pk]), {"body": "Hi"})
        self.assertEqual(comment.status_code, 404)
        self.assertNotContains(self.client.get(thread), f'href="{detail}"')

        self.author.is_active = True
        self.author.save()
        home = self.client.get(reverse("home"))
        self.assertContains(home, "Suspended post")
        self.assertContains(home, "Suspended comment")
        self.assertEqual(self.client.get(detail).status_code, 200)

    def test_cannot_be_messaged(self):
        self.author.is_active = False
        self.author.save()
        self.client.post(reverse("new_conversation"), {"recipients": self.author.email, "body": "Hi"})
        self.client.post(reverse("listing_message", args=[self.make_listing().pk]), {"body": "Hi"})
        self.assertFalse(Message.objects.exists())


class AccountAdminTests(ModerationTestCase):
    def setUp(self):
        super().setUp()
        self.staff = self.make_staff("staff", "view_user", "change_user", "delete_user", "delete_profile")
        self.root = get_user_model().objects.create_superuser("root", password="original")
        self.client.force_login(self.staff)

    def change(self, user, **data):
        url = reverse("admin:auth_user_change", args=[user.pk])
        response = self.client.post(url, {
            "username": user.username, "email": user.email,
            "date_joined_0": "2026-01-01", "date_joined_1": "12:00:00",
        } | data)
        user.refresh_from_db()
        return response

    def test_staff_cannot_grant_permissions(self):
        response = self.change(self.student, first_name="Renamed", is_staff="on", is_superuser="on", is_active="on")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.student.first_name, "Renamed")
        self.assertFalse(self.student.is_staff or self.student.is_superuser)
        self.change(self.student, username="google_attacker")
        self.assertEqual(self.student.username, "student")
        self.change(self.staff, is_superuser="on")
        self.assertFalse(self.staff.is_superuser)

    def test_staff_cannot_take_over_or_delete_administrators(self):
        self.assertEqual(self.change(self.root, first_name="Hacked").status_code, 403)
        password = reverse("admin:auth_user_password_change", args=[self.root.pk])
        self.assertEqual(self.client.post(password, {"password1": "new", "password2": "new"}).status_code, 403)
        delete = reverse("admin:auth_user_delete", args=[self.root.pk])
        self.assertEqual(self.client.post(delete, {"post": "yes"}).status_code, 403)
        self.client.post(reverse("admin:auth_user_changelist"), {
            "action": "delete_selected", "_selected_action": [self.root.pk], "post": "yes",
        })
        self.root.refresh_from_db()
        self.assertTrue(self.root.check_password("original"))

    def test_superusers_keep_full_control(self):
        self.client.force_login(self.root)
        self.change(self.student, is_active="on", is_staff="on")
        self.assertTrue(self.student.is_staff)


class SignInTests(TestCase):
    def test_unusual_state_is_rejected_without_crashing(self):
        session = self.client.session
        session["google_oauth"] = {"state": "abc", "nonce": "n", "verifier": "v", "created": time.time()}
        session.save()
        response = self.client.get(reverse("google_callback"), {"state": "é", "code": "x"})
        self.assertRedirects(response, reverse("landing"))


class EventDateTests(ModerationTestCase):
    def form(self, starts_at, instance=None):
        return EventForm({
            "title": "Picnic", "description": "Free food", "location": "Gasson Hall", "category": "social",
            "starts_at": timezone.localtime(starts_at).strftime("%Y-%m-%dT%H:%M"),
        }, instance=instance, user=self.author)

    def test_events_must_start_in_the_future(self):
        now = timezone.now()
        self.assertIn("starts_at", self.form(now - timedelta(days=1)).errors)
        self.assertNotIn("starts_at", self.form(now + timedelta(days=1)).errors)

    def test_past_events_can_be_edited_but_not_moved_to_another_past_date(self):
        past = timezone.now() - timedelta(days=1)
        event = self.make_event(starts_at=past)
        self.assertNotIn("starts_at", self.form(past, event).errors)
        self.assertIn("starts_at", self.form(past - timedelta(days=1), event).errors)
