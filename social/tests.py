import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO
from shutil import rmtree
from unittest.mock import patch

from PIL import Image
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forms import class_year_choices
from .models import (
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
    Profile,
)


def photo():
    stream = BytesIO()
    Image.new("RGB", (30, 30), "maroon").save(stream, format="PNG")
    return SimpleUploadedFile("lamp.png", stream.getvalue(), content_type="image/png")


def complete_profile(user):
    return Profile.objects.create(
        user=user, class_year=class_year_choices()[0][0], major="Biology", completed_at=timezone.now()
    )


class CommentReplyCooldownTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.author = users.create_user(username="author", email="author@bc.edu")
        self.other_user = users.create_user(username="other", email="other@bc.edu")
        complete_profile(self.author)
        complete_profile(self.other_user)
        self.post = Post.objects.create(author=self.other_user, body="Study group")
        conversation = Conversation.objects.create(title="Study group")
        for user in (self.author, self.other_user):
            ConversationMember.objects.create(conversation=conversation, user=user)
        self.comment_url = reverse("add_comment", args=[self.post.pk])
        self.reply_url = reverse("message_conversation", args=[conversation.pk])
        self.client.force_login(self.author)

    def test_comment_blocks_reply_until_the_cooldown_expires(self):
        self.client.post(self.comment_url, {"body": "Count me in"})
        original_time = CommentReplyCooldown.objects.get(user=self.author).last_submitted_at

        response = self.client.post(self.reply_url, {"body": "Where should we meet?"})

        self.assertContains(response, "Wait 15 seconds between comments and messages.")
        self.assertContains(response, "Where should we meet?</textarea>")
        self.assertFalse(Message.objects.exists())
        self.assertEqual(
            CommentReplyCooldown.objects.get(user=self.author).last_submitted_at,
            original_time,
        )

        CommentReplyCooldown.objects.filter(user=self.author).update(
            last_submitted_at=timezone.now() - timedelta(seconds=15),
        )
        response = self.client.post(self.reply_url, {"body": "Where should we meet?"})

        self.assertRedirects(response, self.reply_url)
        self.assertEqual(Message.objects.get().body, "Where should we meet?")

    def test_reply_blocks_comment_for_the_same_account(self):
        self.client.post(self.reply_url, {"body": "See you at the library"})

        response = self.client.post(self.comment_url, {"body": "See you there"})

        self.assertRedirects(response, reverse("home"), fetch_redirect_response=False)
        self.assertIn(
            "Wait 15 seconds between comments and messages.",
            [str(message) for message in get_messages(response.wsgi_request)],
        )
        self.assertFalse(Comment.objects.exists())

        self.client.force_login(self.other_user)
        self.client.post(self.comment_url, {"body": "Bring your notes"})
        self.assertEqual(Comment.objects.get().author, self.other_user)


class MarketplaceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.media = tempfile.mkdtemp()
        cls.settings_override = override_settings(MEDIA_ROOT=cls.media)
        cls.settings_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.settings_override.disable()
        rmtree(cls.media)
        super().tearDownClass()

    def setUp(self):
        self.seller = get_user_model().objects.create_user(username="seller", email="seller@bc.edu", first_name="Sam")
        self.buyer = get_user_model().objects.create_user(username="buyer", email="buyer@bc.edu")
        complete_profile(self.seller)
        complete_profile(self.buyer)
        self.client.force_login(self.seller)
        self.data = {"title": "Desk lamp", "price": "10.25", "category": "dorm-decor", "description": "Great for late night studying."}

    def listing(self, **kwargs):
        return Listing.objects.create(seller=self.seller, photo=photo(), **(self.data | kwargs))

    def test_required_fields_and_price_errors_preserve_text(self):
        response = self.client.post(reverse("listing_create"), self.data | {"price": "invalid"})
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], "price", "Enter a number.")
        self.assertFormError(response.context["form"], "photo", "This field is required.")
        self.assertContains(response, 'value="Desk lamp"')
        self.assertEqual(Listing.objects.count(), 0)
        response = self.client.post(reverse("listing_create"), {})
        self.assertEqual(set(response.context["form"].errors), set(self.data) | {"photo"})
        response = self.client.post(reverse("listing_create"), self.data | {"price": "-1", "photo": photo()})
        self.assertIn("price", response.context["form"].errors)

    def test_post_search_category_and_detail(self):
        response = self.client.post(reverse("listing_create"), self.data | {"photo": photo()})
        item = Listing.objects.get()
        self.assertRedirects(response, reverse("listing_detail", args=[item.pk]))
        self.assertEqual(item.seller, self.seller)
        self.client.force_login(self.buyer)
        response = self.client.get(reverse("marketplace"), {"q": "LAMP", "category": "dorm-decor"})
        self.assertContains(response, "Desk lamp")
        response = self.client.get(reverse("marketplace"), {"q": "lamp", "category": "textbooks"})
        self.assertContains(response, "No results")
        response = self.client.get(reverse("listing_detail", args=[item.pk]))
        for text in [item.photo.url, "$10.25", self.data["description"], "Sam"]:
            self.assertContains(response, text)
        self.assertNotContains(response, "Mark as sold")

    def test_listing_cooldown_survives_deletion_and_expires(self):
        create_url = reverse("listing_create")
        self.client.post(create_url, self.data | {"photo": photo()})
        item = Listing.objects.get()
        self.client.post(reverse("listing_delete", args=[item.pk]))

        response = self.client.post(create_url, self.data | {"photo": photo()})

        self.assertContains(response, "Wait 5 minutes between marketplace listings.")
        self.assertContains(response, 'value="Desk lamp"')
        self.assertFalse(Listing.objects.exists())

        ListingPostingCooldown.objects.filter(seller=self.seller).update(
            last_posted_at=timezone.now() - timedelta(minutes=5),
        )
        response = self.client.post(create_url, self.data | {"photo": photo()})

        self.assertRedirects(response, reverse("listing_detail", args=[Listing.objects.get().pk]))

    def test_existing_listing_limits_its_seller_but_can_be_edited(self):
        item = self.listing()
        create_url = reverse("listing_create")

        response = self.client.post(create_url, self.data | {"photo": photo()})

        self.assertContains(response, "Wait 5 minutes between marketplace listings.")
        self.assertEqual(Listing.objects.count(), 1)
        response = self.client.post(reverse("listing_edit", args=[item.pk]), self.data | {"title": "Updated lamp"})
        self.assertRedirects(response, reverse("listing_detail", args=[item.pk]))

        self.client.force_login(self.buyer)
        response = self.client.post(create_url, self.data | {"photo": photo()})
        new_listing = Listing.objects.get(seller=self.buyer)
        self.assertRedirects(response, reverse("listing_detail", args=[new_listing.pk]))

    def test_daily_listing_limit_resets_at_midnight(self):
        create_url = reverse("listing_create")
        start = timezone.make_aware(datetime(2026, 12, 4, 23, 42))

        with patch("social.models.timezone.now", return_value=start) as now:
            for minutes in (0, 5, 10, 15):
                now.return_value = start + timedelta(minutes=minutes)
                response = self.client.post(create_url, self.data | {"photo": photo()})
                self.assertEqual(response.status_code, 302)

            self.assertEqual(Listing.objects.filter(seller=self.seller).count(), 4)
            item = Listing.objects.filter(seller=self.seller).last()
            self.client.post(reverse("listing_delete", args=[item.pk]))

            now.return_value = start + timedelta(minutes=17)
            response = self.client.post(create_url, self.data | {"photo": photo()})
            self.assertContains(response, "You can post up to 4 marketplace listings per day.")

            now.return_value = start + timedelta(minutes=18)
            response = self.client.post(create_url, self.data | {"photo": photo()})
            self.assertContains(response, "Wait 5 minutes between marketplace listings.")

            now.return_value = start + timedelta(minutes=20)
            response = self.client.post(create_url, self.data | {"photo": photo()})
            self.assertEqual(response.status_code, 302)
            cooldown = ListingPostingCooldown.objects.get(seller=self.seller)
            self.assertEqual(cooldown.daily_count, 1)
            self.assertEqual(cooldown.posting_date, timezone.localdate(now.return_value))

    def test_newest_first_and_description_search(self):
        older = self.listing()
        newer = self.listing(title="Books", category="textbooks")
        response = self.client.get(reverse("marketplace"))
        self.assertEqual(list(response.context["listings"]), [newer, older])
        response = self.client.get(reverse("marketplace"), {"q": "studying"})
        self.assertEqual(response.context["listings"].paginator.count, 2)

    def test_only_seller_can_mutate_and_get_cannot_delete_or_sell(self):
        item = self.listing()
        for route in ["listing_sold", "listing_delete"]:
            self.assertEqual(self.client.get(reverse(route, args=[item.pk])).status_code, 405)
        self.client.force_login(self.buyer)
        for route in ["listing_edit", "listing_sold", "listing_delete"]:
            self.assertEqual(self.client.post(reverse(route, args=[item.pk]), self.data).status_code, 404)
        self.assertEqual(self.client.get(reverse("listing_edit", args=[item.pk])).status_code, 404)
        item.refresh_from_db()
        self.assertFalse(item.is_sold)

    def test_sold_hidden_from_browse_search_and_buyer_detail(self):
        item = self.listing()
        self.client.post(reverse("listing_sold", args=[item.pk]))
        item.refresh_from_db()
        self.assertTrue(item.is_sold)
        self.assertContains(self.client.get(reverse("listing_detail", args=[item.pk])), "Hidden from the marketplace")
        self.client.force_login(self.buyer)
        for query in [{}, {"q": "lamp"}, {"category": "dorm-decor"}]:
            self.assertNotContains(self.client.get(reverse("marketplace"), query), "Desk lamp")
        self.assertEqual(self.client.get(reverse("listing_detail", args=[item.pk])).status_code, 404)

    def test_edit_retains_photo_and_replacement_and_delete_remove_files(self):
        item = self.listing()
        old_name = item.photo.name
        storage = item.photo.storage
        self.client.post(reverse("listing_edit", args=[item.pk]), self.data | {"title": "Updated lamp"})
        item.refresh_from_db()
        self.assertEqual(item.title, "Updated lamp")
        self.assertEqual(item.photo.name, old_name)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("listing_edit", args=[item.pk]), self.data | {"photo": photo()})
        item.refresh_from_db()
        self.assertFalse(storage.exists(old_name))
        new_name = item.photo.name
        self.assertTrue(storage.exists(new_name))
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("listing_delete", args=[item.pk]))
        self.assertFalse(Listing.objects.exists())
        self.assertFalse(storage.exists(new_name))

    def test_invalid_upload_and_csrf_protection(self):
        invalid = SimpleUploadedFile("fake.png", b"not an image", content_type="image/png")
        response = self.client.post(reverse("listing_create"), self.data | {"photo": invalid})
        self.assertIn("photo", response.context["form"].errors)
        self.assertFalse(Listing.objects.exists())
        from django.test import Client
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.seller)
        item = self.listing()
        self.assertEqual(protected.post(reverse("listing_sold", args=[item.pk])).status_code, 403)

    def test_login_required(self):
        item = self.listing()
        self.client.logout()
        for route, args in [("marketplace", []), ("listing_create", []), ("listing_detail", [item.pk]), ("listing_edit", [item.pk])]:
            self.assertEqual(self.client.get(reverse(route, args=args)).status_code, 302)

    def test_pagination_keeps_filters(self):
        for _ in range(13):
            self.listing()
        response = self.client.get(reverse("marketplace"), {"q": "lamp", "category": "dorm-decor"})
        self.assertEqual(len(response.context["listings"]), 12)
        self.assertContains(response, "p=2&amp;q=lamp&amp;category=dorm-decor")
        response = self.client.get(reverse("marketplace"), {"q": "lamp", "category": "dorm-decor", "p": 2})
        self.assertEqual(len(response.context["listings"]), 1)

    def test_shared_pages_still_render(self):
        for route in ["home", "connections", "profile"]:
            self.assertEqual(self.client.get(reverse(route)).status_code, 200)


@override_settings(MEDIA_ROOT=tempfile.gettempdir())
class ProfileTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="eagle", email="eagle@bc.edu", first_name="Erin")
        self.client.force_login(self.user)
        self.year = class_year_choices()[1][0]
        self.data = {"class_year": self.year, "major": "Computer Science", "second_major": "Economics", "interests": ["Tech", "Music"]}

    def test_first_login_is_sent_to_setup_from_every_page(self):
        for name in ["home", "marketplace", "events", "profile", "listing_create"]:
            self.assertRedirects(self.client.get(reverse(name)), reverse("profile_edit"))
        response = self.client.get(reverse("profile_edit"))
        self.assertTemplateUsed(response, "social/profile_setup.html")

    def test_class_year_and_major_are_required(self):
        response = self.client.post(reverse("profile_edit"), {"bio": "Hi"})
        self.assertEqual(set(response.context["form"].errors), {"class_year", "major"})
        self.assertFalse(Profile.objects.get(user=self.user).is_complete)
        self.assertRedirects(self.client.get(reverse("home")), reverse("profile_edit"))

    def test_completing_setup_unlocks_feed_and_later_visits_skip_setup(self):
        response = self.client.post(reverse("profile_edit"), self.data)
        self.assertRedirects(response, reverse("home"))
        profile = Profile.objects.get(user=self.user)
        self.assertTrue(profile.is_complete)
        self.assertEqual(profile.majors, ["Computer Science", "Economics"])
        self.assertEqual(profile.interests, ["Tech", "Music"])
        self.assertEqual(self.client.get(reverse("home")).status_code, 200)
        response = self.client.get(reverse("profile"))
        self.assertContains(response, f"Class of {self.year}")
        self.assertContains(response, "Computer Science &amp; Economics")
        self.assertTemplateUsed(self.client.get(reverse("profile_edit")), "social/profile_edit.html")

    def test_edit_after_setup_returns_to_profile(self):
        self.client.post(reverse("profile_edit"), self.data)
        response = self.client.post(reverse("profile_edit"), self.data | {"second_major": "", "bio": "Go Eagles"})
        self.assertRedirects(response, reverse("profile"))
        profile = Profile.objects.get(user=self.user)
        self.assertEqual((profile.second_major, profile.bio), ("", "Go Eagles"))

    def test_invalid_choices_are_rejected(self):
        response = self.client.post(reverse("profile_edit"), self.data | {"second_major": "Computer Science"})
        self.assertIn("second_major", response.context["form"].errors)
        response = self.client.post(reverse("profile_edit"), self.data | {"interests": Profile.INTERESTS[:7]})
        self.assertIn("interests", response.context["form"].errors)
        response = self.client.post(reverse("profile_edit"), self.data | {"class_year": 1999})
        self.assertIn("class_year", response.context["form"].errors)

    def test_draft_survives_sign_out_and_is_cleared_on_finish(self):
        self.client.post(reverse("profile_edit"), {"major": "Nursing", "interests": ["Food"], "save_draft": ""})
        self.client.post(reverse("logout"))
        self.client.force_login(self.user)
        response = self.client.get(reverse("profile_edit"))
        self.assertContains(response, "restored the draft")
        self.assertEqual(response.context["form"]["major"].value(), "Nursing")
        self.assertFalse(Profile.objects.get(user=self.user).is_complete)
        self.client.post(reverse("profile_edit"), self.data)
        self.assertEqual(Profile.objects.get(user=self.user).draft, {})

    @override_settings(DEBUG=False)
    def test_uploaded_photo_replaces_google_picture(self):
        Profile.objects.create(user=self.user, picture_url="https://example.com/google.jpg")
        self.client.post(reverse("profile_edit"), self.data | {"photo": photo()})
        profile = Profile.objects.get(user=self.user)
        self.assertTrue(profile.avatar_url.startswith("/media/profiles/"))
        with profile.photo.open("rb") as saved_photo:
            expected_bytes = saved_photo.read()
        response = self.client.get(profile.avatar_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(b"".join(response.streaming_content), expected_bytes)
        self.client.logout()
        self.assertEqual(self.client.get(profile.avatar_url).status_code, 302)
        self.client.force_login(self.user)
        self.client.post(reverse("profile_edit"), self.data | {"remove_photo": "on"})
        profile.refresh_from_db()
        self.assertEqual(profile.avatar_url, "https://example.com/google.jpg")




class MessagingTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.sender = user_model.objects.create_user(
            username="sender",
            email="sender@bc.edu",
            password="password",
        )
        self.recipient = user_model.objects.create_user(
            username="recipient",
            email="recipient@bc.edu",
            password="password",
        )
        self.other_member = user_model.objects.create_user(
            username="other",
            email="other@bc.edu",
            password="password",
        )
        self.outsider = user_model.objects.create_user(
            username="outsider",
            email="outsider@bc.edu",
            password="password",
        )
        for user in (self.sender, self.recipient, self.other_member, self.outsider):
            complete_profile(user)

    def test_creates_group_conversation_and_initial_message(self):
        self.client.force_login(self.sender)

        response = self.client.post(
            reverse("new_conversation"),
            {
                "recipients": "RECIPIENT@BC.EDU, other@bc.edu",
                "title": "Biology study group",
                "body": "Are you free to study?",
            },
        )

        conversation = Conversation.objects.get(title="Biology study group")
        self.assertRedirects(
            response,
            reverse("message_conversation", args=[conversation.pk]),
        )
        self.assertSetEqual(
            set(conversation.memberships.values_list("user_id", flat=True)),
            {self.sender.pk, self.recipient.pk, self.other_member.pk},
        )
        self.assertEqual(conversation.messages.get().body, "Are you free to study?")

    def test_user_cannot_create_conversation_with_themselves(self):
        self.client.force_login(self.sender)

        response = self.client.post(
            reverse("new_conversation"),
            {
                "recipients": "sender@bc.edu",
                "title": "",
                "body": "Hello",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You cannot add yourself as a recipient.")
        self.assertFalse(Conversation.objects.exists())

    def test_inbox_search_matches_message_text(self):
        conversation = Conversation.objects.create(title="Study group")
        ConversationMember.objects.create(conversation=conversation, user=self.sender)
        ConversationMember.objects.create(conversation=conversation, user=self.recipient)
        Message.objects.create(
            conversation=conversation,
            sender=self.recipient,
            body="Meet at the library after class",
        )
        self.client.force_login(self.sender)

        response = self.client.get(reverse("message_inbox"), {"q": "library"})

        self.assertContains(response, "Study group")
        self.assertContains(response, "Meet at the library")

    def test_non_member_cannot_open_conversation(self):
        conversation = Conversation.objects.create(title="Private conversation")
        ConversationMember.objects.create(conversation=conversation, user=self.sender)
        ConversationMember.objects.create(conversation=conversation, user=self.recipient)
        self.client.force_login(self.outsider)

        response = self.client.get(
            reverse("message_conversation", args=[conversation.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_non_member_cannot_find_conversation_in_search(self):
        conversation = Conversation.objects.create(title="Private conversation")
        ConversationMember.objects.create(conversation=conversation, user=self.sender)
        ConversationMember.objects.create(conversation=conversation, user=self.recipient)
        Message.objects.create(
            conversation=conversation,
            sender=self.sender,
            body="Confidential library plans",
        )
        self.client.force_login(self.outsider)

        response = self.client.get(reverse("message_inbox"), {"q": "Confidential"})

        self.assertNotContains(response, "Private conversation")
        self.assertNotContains(response, "Confidential library plans")

    def test_member_can_reply_to_conversation(self):
        conversation = Conversation.objects.create(title="Study group")
        ConversationMember.objects.create(conversation=conversation, user=self.sender)
        ConversationMember.objects.create(conversation=conversation, user=self.recipient)
        self.client.force_login(self.sender)

        response = self.client.post(
            reverse("message_conversation", args=[conversation.pk]),
            {"body": "See you there"},
        )

        self.assertRedirects(
            response,
            reverse("message_conversation", args=[conversation.pk]),
        )
        self.assertEqual(
            conversation.messages.get().body,
            "See you there",
        )


class MarketplaceMessagingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.media = tempfile.mkdtemp()
        cls.settings_override = override_settings(MEDIA_ROOT=cls.media)
        cls.settings_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.settings_override.disable()
        rmtree(cls.media)
        super().tearDownClass()

    def setUp(self):
        users = get_user_model().objects
        self.seller = users.create_user(username="seller", email="seller@bc.edu", first_name="Sam", last_name="Seller")
        self.buyer = users.create_user(username="buyer", email="buyer@bc.edu", first_name="Bea", last_name="Buyer")
        self.other_buyer = users.create_user(username="other", email="other@bc.edu")
        for user in (self.seller, self.buyer, self.other_buyer):
            complete_profile(user)
        self.listing = Listing.objects.create(
            seller=self.seller, photo=photo(), title="Desk lamp", price="10.25",
            category="dorm-decor", description="Great for late night studying.",
        )
        self.url = reverse("listing_message", args=[self.listing.pk])

    def test_buyer_sees_message_seller_on_browse_and_detail(self):
        self.client.force_login(self.buyer)
        browse = self.client.get(reverse("marketplace"))
        self.assertContains(browse, "Message seller")
        self.assertContains(browse, reverse("listing_detail", args=[self.listing.pk]) + "#contact")
        detail = self.client.get(reverse("listing_detail", args=[self.listing.pk]))
        self.assertContains(detail, "Message Sam Seller")
        self.assertContains(detail, f'action="{self.url}"')
        self.assertContains(detail, "is your “Desk lamp” still available?")

    def test_seller_does_not_see_message_form_on_own_listing(self):
        self.client.force_login(self.seller)
        self.assertNotContains(self.client.get(reverse("marketplace")), "Message seller")
        detail = self.client.get(reverse("listing_detail", args=[self.listing.pk]))
        self.assertNotContains(detail, f'action="{self.url}"')
        self.assertContains(detail, "will appear in")

    def test_buyer_message_creates_private_listing_conversation(self):
        self.client.force_login(self.buyer)
        response = self.client.post(self.url, {"body": "  Is it still available?  "})
        conversation = Conversation.objects.get()
        self.assertRedirects(response, reverse("message_conversation", args=[conversation.pk]))
        self.assertEqual(conversation.listing, self.listing)
        self.assertSetEqual(
            set(conversation.memberships.values_list("user_id", flat=True)),
            {self.buyer.pk, self.seller.pk},
        )
        message = conversation.messages.get()
        self.assertEqual((message.sender, message.body), (self.buyer, "Is it still available?"))

    def test_repeat_messages_reuse_the_same_thread_per_buyer(self):
        self.client.force_login(self.buyer)
        self.client.post(self.url, {"body": "First"})
        CommentReplyCooldown.objects.all().delete()
        self.client.post(self.url, {"body": "Second"})
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual(Message.objects.count(), 2)
        detail = self.client.get(reverse("listing_detail", args=[self.listing.pk]))
        self.assertContains(detail, "Open conversation")

        self.client.force_login(self.other_buyer)
        self.client.post(self.url, {"body": "Me too"})
        self.assertEqual(Conversation.objects.count(), 2)

    def test_seller_sees_and_replies_in_inbox(self):
        self.client.force_login(self.buyer)
        self.client.post(self.url, {"body": "Can I pick it up today?"})
        conversation = Conversation.objects.get()

        self.client.force_login(self.seller)
        inbox = self.client.get(reverse("message_inbox"), {"tab": "marketplace"})
        self.assertContains(inbox, "Bea Buyer")
        self.assertContains(inbox, "Desk lamp")
        self.assertContains(inbox, "Can I pick it up today?")
        detail = self.client.get(reverse("listing_detail", args=[self.listing.pk]))
        self.assertContains(detail, "1 buyer messaged you")

        thread_url = reverse("message_conversation", args=[conversation.pk])
        thread = self.client.get(thread_url)
        self.assertContains(thread, "MARKETPLACE LISTING")
        self.assertContains(thread, "$10.25")
        self.client.post(thread_url, {"body": "Sure, 5pm at Gasson?"})
        self.assertEqual(conversation.messages.last().sender, self.seller)

    def test_buyer_can_share_a_meetup_pin_and_seller_can_open_it(self):
        self.client.force_login(self.buyer)
        self.client.post(self.url, {"body": "Can I pick it up today?"})
        conversation = Conversation.objects.get()
        thread_url = reverse("message_conversation", args=[conversation.pk])
        pin = {"latitude": "42.335796", "longitude": "-71.170446"}

        CommentReplyCooldown.objects.all().delete()
        response = self.client.post(thread_url, pin)

        self.assertRedirects(response, thread_url)
        message = conversation.messages.last()
        self.assertEqual((message.sender, message.body), (self.buyer, ""))
        self.assertEqual(message.latitude, Decimal("42.335796"))
        self.assertEqual(message.longitude, Decimal("-71.170446"))

        self.client.force_login(self.seller)
        inbox = self.client.get(reverse("message_inbox"), {"tab": "marketplace"})
        self.assertContains(inbox, "Shared a meetup pin")
        self.assertContains(inbox, "2 unread")
        thread = self.client.get(thread_url)
        self.assertContains(thread, "View meetup pin")
        self.assertContains(thread, 'data-longitude="-71.170446"')
        self.assertContains(thread, "Add meetup pin")

        response = self.client.post(thread_url, pin | {"body": "Meet here at 5."})
        self.assertRedirects(response, thread_url)
        self.assertEqual(conversation.messages.last().body, "Meet here at 5.")

        self.client.force_login(self.other_buyer)
        self.assertEqual(self.client.get(thread_url).status_code, 404)
        self.assertEqual(self.client.post(thread_url, pin).status_code, 404)

    def test_meetup_pin_requires_valid_campus_coordinates(self):
        self.client.force_login(self.buyer)
        self.client.post(self.url, {"body": "Still available?"})
        conversation = Conversation.objects.get()
        thread_url = reverse("message_conversation", args=[conversation.pk])

        for pin in (
            {"latitude": "42.335796"},
            {"latitude": "40.700000", "longitude": "-71.170446"},
        ):
            with self.subTest(pin=pin):
                response = self.client.post(thread_url, pin | {"body": "Meet here."})
                self.assertContains(response, "Choose a pin within the campus map.")
        self.assertEqual(conversation.messages.count(), 1)

    def test_direct_conversation_cannot_send_a_meetup_pin(self):
        self.client.force_login(self.buyer)
        conversation = Conversation.objects.create(title="Direct conversation")
        ConversationMember.objects.create(conversation=conversation, user=self.buyer)
        ConversationMember.objects.create(conversation=conversation, user=self.seller)
        thread_url = reverse("message_conversation", args=[conversation.pk])

        self.assertNotContains(self.client.get(thread_url), "Add meetup pin")
        response = self.client.post(thread_url, {"latitude": "42.335796", "longitude": "-71.170446"})
        self.assertContains(response, "Meetup pins are available in marketplace conversations.")
        self.assertFalse(conversation.messages.exists())

    def test_seller_cannot_message_themselves(self):
        self.client.force_login(self.seller)
        response = self.client.post(self.url, {"body": "Hello me"})
        self.assertRedirects(response, reverse("listing_detail", args=[self.listing.pk]))
        self.assertFalse(Conversation.objects.exists())

    def test_empty_and_overlong_messages_are_rejected(self):
        self.client.force_login(self.buyer)
        self.client.post(self.url, {"body": "   "})
        self.client.post(self.url, {"body": "x" * 4001})
        self.assertFalse(Conversation.objects.exists())

    def test_sold_listing_cannot_be_messaged_but_thread_survives(self):
        self.client.force_login(self.buyer)
        self.client.post(self.url, {"body": "Interested!"})
        self.listing.is_sold = True
        self.listing.save()
        self.assertEqual(self.client.post(self.url, {"body": "Still there?"}).status_code, 404)
        conversation = Conversation.objects.get()
        thread = self.client.get(reverse("message_conversation", args=[conversation.pk]))
        self.assertContains(thread, "SOLD")
        self.assertNotContains(thread, reverse("listing_detail", args=[self.listing.pk]))

    def test_deleting_listing_keeps_conversation(self):
        self.client.force_login(self.buyer)
        self.client.post(self.url, {"body": "Interested!"})
        self.listing.delete()
        conversation = Conversation.objects.get()
        self.assertIsNone(conversation.listing)
        self.assertEqual(conversation.messages.count(), 1)
        # It stays a marketplace conversation even without its listing.
        self.assertTrue(conversation.is_marketplace)
        inbox = self.client.get(reverse("message_inbox"), {"tab": "marketplace"})
        self.assertEqual([row["conversation"] for row in inbox.context["conversation_rows"]], [conversation])
        self.assertContains(inbox, "Listing removed")
        self.assertEqual(self.client.get(reverse("message_inbox")).context["conversation_rows"], [])

    def test_inbox_tabs_separate_direct_and_marketplace_conversations(self):
        self.client.force_login(self.buyer)
        self.client.post(self.url, {"body": "Is the lamp available?"})
        listing_conversation = Conversation.objects.get()
        direct = Conversation.objects.create(title="Study group")
        for user in (self.buyer, self.seller):
            ConversationMember.objects.create(conversation=direct, user=user)
        Message.objects.create(conversation=direct, sender=self.buyer, body="See you at O'Neill")

        self.client.force_login(self.seller)
        default = self.client.get(reverse("message_inbox"))
        self.assertEqual(default.context["tab"], "messages")
        self.assertEqual([row["conversation"] for row in default.context["conversation_rows"]], [direct])
        self.assertContains(default, 'aria-label="Inbox sections"')
        self.assertContains(default, "?tab=marketplace")
        self.assertNotContains(default, "Is the lamp available?")

        market = self.client.get(reverse("message_inbox"), {"tab": "marketplace"})
        self.assertEqual(
            [row["conversation"] for row in market.context["conversation_rows"]], [listing_conversation]
        )
        self.assertNotContains(market, "See you at O&#x27;Neill")
        self.assertEqual(
            {item["key"]: item["unread"] for item in market.context["tabs"]},
            {"messages": 1, "clubs": 0, "events": 0, "marketplace": 1},
        )

        # Search stays within the selected tab.
        searched = self.client.get(reverse("message_inbox"), {"tab": "marketplace", "q": "Neill"})
        self.assertEqual(searched.context["conversation_rows"], [])
        self.assertContains(searched, 'name="tab" value="marketplace"')

        # Unknown tab values fall back to direct messages; threads link back to their tab.
        self.assertEqual(self.client.get(reverse("message_inbox"), {"tab": "bogus"}).context["tab"], "messages")
        thread = self.client.get(reverse("message_conversation", args=[listing_conversation.pk]))
        self.assertContains(thread, reverse("message_inbox") + "?tab=marketplace")

    def test_get_and_anonymous_requests_are_refused(self):
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {"body": "hi"}).status_code, 302)
        self.assertFalse(Conversation.objects.exists())

    def test_outsider_cannot_read_listing_conversation(self):
        self.client.force_login(self.buyer)
        self.client.post(self.url, {"body": "Private question"})
        conversation = Conversation.objects.get()
        self.client.force_login(self.other_buyer)
        response = self.client.get(reverse("message_conversation", args=[conversation.pk]))
        self.assertEqual(response.status_code, 404)



class ConnectionTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.alex = users.create_user(username="alex", email="alex@bc.edu", first_name="Alex", last_name="Kim")
        self.bea = users.create_user(username="bea", email="bea@bc.edu", first_name="Bea", last_name="Lopez")
        self.cal = users.create_user(username="cal", email="cal@bc.edu", first_name="Cal")
        for user in (self.alex, self.bea, self.cal):
            complete_profile(user)
        Profile.objects.filter(user=self.bea).update(bio="Secret bio", interests=["Music"])
        self.client.force_login(self.alex)

    def request(self, user):
        return self.client.post(reverse("connection_request", args=[user.pk]))

    def test_send_and_accept(self):
        self.assertRedirects(self.request(self.bea), reverse("connections"))
        connection = Connection.objects.get()
        self.assertEqual((connection.from_user, connection.to_user, connection.status), (self.alex, self.bea, "pending"))
        self.client.force_login(self.bea)
        self.assertContains(self.client.get(reverse("connections")), 'class="h-nav-badge"')
        self.client.post(reverse("connection_accept", args=[connection.pk]))
        connection.refresh_from_db()
        self.assertEqual(connection.status, "accepted")
        self.assertEqual(Connection.connected_user_ids(self.alex), {self.bea.pk})

    def test_decline_and_cancel_allow_a_new_request(self):
        self.request(self.bea)
        self.client.force_login(self.bea)
        self.client.post(reverse("connection_decline", args=[Connection.objects.get().pk]))
        self.assertFalse(Connection.objects.exists())
        self.client.force_login(self.alex)
        self.request(self.bea)
        self.client.post(reverse("connection_remove", args=[self.bea.pk]))
        self.assertFalse(Connection.objects.exists())
        self.request(self.bea)
        self.assertEqual(Connection.objects.count(), 1)

    def test_remove_connection(self):
        Connection.objects.create(from_user=self.bea, to_user=self.alex, status="accepted")
        self.client.post(reverse("connection_remove", args=[self.bea.pk]))
        self.assertFalse(Connection.objects.exists())

    def test_requesting_back_accepts_and_duplicates_are_ignored(self):
        Connection.objects.create(from_user=self.bea, to_user=self.alex)
        self.request(self.bea)
        self.request(self.bea)
        self.assertEqual(list(Connection.objects.values_list("status", flat=True)), ["accepted"])

    def test_only_recipient_can_respond_and_recipient_cannot_cancel(self):
        connection = Connection.objects.create(from_user=self.bea, to_user=self.cal)
        self.assertEqual(self.client.post(reverse("connection_accept", args=[connection.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("connection_decline", args=[connection.pk])).status_code, 404)
        self.client.force_login(self.cal)
        self.client.post(reverse("connection_remove", args=[self.bea.pk]))
        self.assertEqual(Connection.objects.get().status, "pending")

    def test_cannot_connect_with_self_or_unfinished_profiles_and_get_is_rejected(self):
        self.assertEqual(self.request(self.alex).status_code, 404)
        newcomer = get_user_model().objects.create_user(username="new", email="new@bc.edu")
        self.assertEqual(self.request(newcomer).status_code, 404)
        self.assertEqual(self.client.get(reverse("connection_request", args=[self.bea.pk])).status_code, 405)
        self.assertFalse(Connection.objects.exists())

    def test_private_details_hidden_until_connected(self):
        url = reverse("person_profile", args=[self.bea.pk])
        response = self.client.get(url)
        self.assertContains(response, "Bea Lopez")
        self.assertContains(response, "Connect to see more")
        for private in ("bea@bc.edu", "Secret bio", "Music"):
            self.assertNotContains(response, private)
        Connection.objects.create(from_user=self.alex, to_user=self.bea)
        self.assertNotContains(self.client.get(url), "Secret bio")
        Connection.objects.update(status="accepted")
        response = self.client.get(url)
        for private in ("bea@bc.edu", "Secret bio", "Music"):
            self.assertContains(response, private)
        self.assertRedirects(self.client.get(reverse("person_profile", args=[self.alex.pk])), reverse("profile"))

    def test_search_and_suggestions(self):
        response = self.client.get(reverse("connections"), {"q": "bea lop"})
        self.assertEqual([person.pk for person in response.context["results"]], [self.bea.pk])
        suggested = {person.pk for person in self.client.get(reverse("connections")).context["results"]}
        self.assertEqual(suggested, {self.bea.pk, self.cal.pk})
        Connection.objects.create(from_user=self.alex, to_user=self.bea, status="accepted")
        response = self.client.get(reverse("connections"))
        self.assertEqual({person.pk for person in response.context["results"]}, {self.cal.pk})
        self.assertEqual([person.pk for person in response.context["friends"]], [self.bea.pk])

    def test_next_must_stay_on_site(self):
        response = self.client.post(reverse("connection_request", args=[self.bea.pk]), {"next": "https://evil.example/"})
        self.assertRedirects(response, reverse("connections"))
        response = self.client.post(reverse("connection_remove", args=[self.bea.pk]), {"next": reverse("person_profile", args=[self.bea.pk])})
        self.assertRedirects(response, reverse("person_profile", args=[self.bea.pk]))


class EventTests(TestCase):
    def setUp(self):
        from datetime import timedelta
        from .models import Event
        self.host = get_user_model().objects.create_user(username="host", email="host@bc.edu", first_name="Host")
        self.student = get_user_model().objects.create_user(username="guest", email="guest@bc.edu", first_name="Guest")
        complete_profile(self.host)
        complete_profile(self.student)
        self.client.force_login(self.host)
        self.data = {"title": "Campus picnic", "starts_at": timezone.localtime(timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"), "location": "Stokes Lawn", "description": "Meet other Eagles."}
        self.event = Event.objects.create(organizer=self.host, **(self.data | {"starts_at": timezone.now() + timedelta(days=2)}))
        self.event.refresh_from_db()
        self.data["starts_at"] = timezone.localtime(self.event.starts_at).strftime("%Y-%m-%dT%H:%M")

    def test_location_dropdown_rejects_unlisted_locations(self):
        response = self.client.get(reverse("event_create"))
        self.assertContains(response, '<select name="location"', html=False)
        response = self.client.post(reverse("event_create"), self.data | {"location": "Unlisted place"})
        self.assertIn("location", response.context["form"].errors)

    def test_custom_pin_requires_campus_coordinates_and_can_be_edited(self):
        from .models import Event

        create = reverse("event_create")
        response = self.client.get(create)
        self.assertEqual(
            response.context["form"].fields["location"].choices[:2],
            [("", "Select a location"), ("custom", "Custom Location")],
        )
        custom = self.data | {
            "title": "Custom meetup",
            "location": "custom",
            "custom_location_name": "South steps",
            "latitude": "42.335500",
            "longitude": "-71.168500",
        }
        for reserved in ("  gASSON   Hall  ", "Gasson"):
            response = self.client.post(create, custom | {"custom_location_name": reserved})
            self.assertFormError(
                response.context["form"], "custom_location_name",
                "Choose a different name. This name is reserved for the location dropdown.",
            )
        for latitude in ("42.335796", "42.335896"):
            response = self.client.post(create, custom | {"latitude": latitude, "longitude": "-71.170446"})
            self.assertFormError(
                response.context["form"], "location",
                "Choose a pin at least 25 meters from Gasson Hall, or select it from the dropdown.",
            )
        for invalid in (
            {"latitude": ""},
            {"longitude": "-72.000000"},
            {"custom_location_name": ""},
        ):
            response = self.client.post(create, custom | invalid)
            self.assertTrue(response.context["form"].errors)
            self.assertFalse(Event.objects.filter(title=custom["title"]).exists())

        response = self.client.post(create, custom)
        event = Event.objects.get(title=custom["title"])
        self.assertRedirects(response, reverse("event_detail", args=[event.pk]))
        self.assertEqual(event.location, "South steps")
        response = self.client.get(reverse("events"), {"scope": "upcoming", "q": event.title})
        self.assertEqual(response.context["map_events"][0]["coordinates"], [-71.1685, 42.3355])

        edit = reverse("event_edit", args=[event.pk])
        form = self.client.get(edit).context["form"]
        self.assertEqual(form["location"].value(), "custom")
        self.assertEqual(form["custom_location_name"].value(), "South steps")
        self.assertRedirects(self.client.post(edit, custom | {"longitude": "-71.169000"}), reverse("event_detail", args=[event.pk]))
        event.refresh_from_db()
        self.assertEqual(float(event.longitude), -71.169)
        self.assertRedirects(self.client.post(edit, custom | {"location": "Gasson Hall"}), reverse("event_detail", args=[event.pk]))
        event.refresh_from_db()
        self.assertEqual((event.location, event.latitude, event.longitude), ("Gasson Hall", None, None))

    def test_map_points_follow_event_locations_and_filters(self):
        from datetime import timedelta
        from urllib.parse import urlencode

        from .locations import EVENT_LOCATIONS
        from .models import Club, ClubMembership, Event, EventRSVP

        response = self.client.get(reverse("events"), {"scope": "upcoming"})
        point = response.context["map_events"][0]
        self.assertEqual(point["description"], self.event.description)
        self.assertIsNone(point["club_name"])
        self.assertEqual(point["coordinates"], EVENT_LOCATIONS["Stokes Lawn"])
        self.assertEqual(point["url"], reverse("event_detail", args=[self.event.pk]))
        self.assertContains(response, 'id="campus-map-events"')
        club = Club.objects.create(name="Campus Outdoors Club", category=Club.Category.SPORTS)
        self.event.club = club
        self.event.tags = ["Tech"]
        self.event.save(update_fields=["club", "tags"])
        self.host.profile.interests = ["Tech"]
        self.host.profile.save(update_fields=["interests"])
        ClubMembership.objects.create(club=club, user=self.host)
        EventRSVP.objects.create(event=self.event, user=self.host, status="interested")
        other = Event.objects.create(
            organizer=self.student, title="Other meetup", location="Stokes Lawn",
            starts_at=self.event.starts_at, description="Another upcoming event.",
        )
        past = Event.objects.create(
            organizer=self.student, title="Past meetup", location="Stokes Lawn",
            starts_at=timezone.now() - timedelta(days=2), description="A past event.",
        )
        home_url = reverse("home")
        home = self.client.get(home_url, {"q": "unrelated feed search"})
        self.assertEqual(home.context["map_events"][0]["title"], self.event.title)
        self.assertEqual(home.context["map_events"][0]["club_name"], club.name)
        self.assertContains(home, 'aria-current="page">Upcoming</a>')
        expected = {
            "suggested": [self.event.title], "upcoming": [self.event.title, other.title],
            "mine": [self.event.title], "rsvped": [self.event.title],
            "clubs": [self.event.title], "past": [past.title],
        }
        for scope, titles in expected.items():
            with self.subTest(scope=scope):
                query = urlencode({"q": "unrelated feed search", "map_scope": scope})
                self.assertContains(home, f'href="?{query.replace("&", "&amp;")}"')
                filtered_home = self.client.get(f"{home_url}?{query}")
                filtered_events = self.client.get(reverse("events"), {"scope": scope})
                self.assertEqual(filtered_home.context["map_scope"], scope)
                self.assertEqual([point["title"] for point in filtered_home.context["map_events"]], titles)
                self.assertEqual(filtered_home.context["map_events"], filtered_events.context["map_events"])
                self.assertEqual(filtered_home.context["feed_query"], "unrelated feed search")
        hosted = self.client.get(reverse("events"), {"scope": "upcoming"})
        self.assertEqual(hosted.context["map_events"][0]["club_name"], club.name)
        filtered = self.client.get(reverse("events"), {"scope": "upcoming", "q": "no matching event"})
        self.assertEqual(filtered.context["map_events"], [])
        self.client.post(reverse("event_edit", args=[self.event.pk]), self.data | {"location": "Cleveland Circle"})
        updated = self.client.get(reverse("events"), {"scope": "upcoming"})
        self.assertEqual(updated.context["map_events"][0]["coordinates"], EVENT_LOCATIONS["Cleveland Circle"])

    def test_club_events_scope_includes_member_and_officer_clubs(self):
        from .models import Club, ClubMembership, Event

        for name, role in (
            ("Member Club", ClubMembership.Role.MEMBER),
            ("Officer Club", ClubMembership.Role.OFFICER),
            ("Other Club", None),
        ):
            club = Club.objects.create(name=name, category=Club.Category.SPORTS)
            if role:
                ClubMembership.objects.create(club=club, user=self.host, role=role)
            Event.objects.create(
                organizer=self.student, club=club, title=name, starts_at=self.event.starts_at,
                location=self.event.location, description="Club meetup.",
            )

        url = reverse("events")
        response = self.client.get(url, {"scope": "clubs"})
        expected = ["Member Club", "Officer Club"]
        self.assertContains(response, 'aria-current="page">My club events</a>')
        self.assertEqual([event.title for event in response.context["events"]], expected)
        self.assertEqual([point["title"] for point in response.context["map_events"]], expected)

        searched = self.client.get(url, {"scope": "clubs", "q": "Officer"})
        self.assertEqual([event.title for event in searched.context["events"]], ["Officer Club"])

    def test_create_read_update_delete_and_feed(self):
        from .models import Event, EventRSVP
        response = self.client.post(reverse("event_create"), self.data | {"title": "Study night"})
        created = Event.objects.get(title="Study night")
        self.assertRedirects(response, reverse("event_detail", args=[created.pk]))
        self.assertContains(self.client.get(reverse("home")), "Study night")
        self.assertContains(self.client.get(reverse("events"), {"scope": "upcoming"}), "Study night")
        detail = self.client.get(reverse("event_detail", args=[created.pk]))
        self.assertContains(detail, "Edit event")
        self.assertContains(detail, "Delete event")
        EventRSVP.objects.create(event=created, user=self.student, status="going")
        self.client.post(reverse("event_edit", args=[created.pk]), self.data | {"title": "Updated study night"})
        created.refresh_from_db()
        self.assertEqual(created.title, "Updated study night")
        self.assertEqual(created.rsvps.count(), 1)
        self.assertContains(self.client.get(reverse("event_delete", args=[created.pk])), "Yes, delete event")
        self.assertTrue(Event.objects.filter(pk=created.pk).exists())
        self.client.post(reverse("event_delete", args=[created.pk]))
        self.assertFalse(Event.objects.filter(pk=created.pk).exists())
        self.assertFalse(EventRSVP.objects.filter(event_id=created.pk).exists())
        self.assertNotContains(self.client.get(reverse("home")), "Updated study night")

    def test_permissions_and_login(self):
        self.client.force_login(self.student)
        for route in ["event_edit", "event_delete"]:
            url = reverse(route, args=[self.event.pk])
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, self.data).status_code, 404)
        detail = self.client.get(reverse("event_detail", args=[self.event.pk]))
        self.assertContains(detail, "Save RSVP")
        self.assertNotContains(detail, "Edit event")
        self.client.logout()
        for route, args in [("events", []), ("event_create", []), ("event_detail", [self.event.pk]), ("event_edit", [self.event.pk]), ("event_delete", [self.event.pk]), ("event_rsvp", [self.event.pk])]:
            self.assertEqual(self.client.get(reverse(route, args=args)).status_code, 302)

    def test_required_fields_and_timezone_roundtrip(self):
        from .models import Event
        response = self.client.post(reverse("event_create"), {})
        self.assertEqual(set(response.context["form"].errors), set(self.data))
        self.assertEqual(Event.objects.count(), 1)
        response = self.client.post(reverse("event_create"), self.data | {"starts_at": "bad"})
        self.assertIn("starts_at", response.context["form"].errors)
        response = self.client.get(reverse("event_edit", args=[self.event.pk]))
        self.assertContains(response, f'value="{self.data["starts_at"]}"')
        self.assertEqual(timezone.localtime(self.event.starts_at).strftime("%Y-%m-%dT%H:%M"), self.data["starts_at"])

    def test_rsvp_create_update_remove_and_invalid_status(self):
        from .models import EventRSVP
        self.client.force_login(self.student)
        url = reverse("event_rsvp", args=[self.event.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url, {"status": "going", "user": self.host.pk})
        self.client.post(url, {"status": "going"})
        self.assertEqual(self.event.rsvps.count(), 1)
        rsvp = self.event.rsvps.get()
        self.assertEqual(rsvp.user, self.student)
        response = self.client.get(reverse("event_detail", args=[self.event.pk]))
        self.assertEqual(response.context["event"].going_count, 1)
        self.assertContains(response, "Guest")
        for status in ["interested", "not_going"]:
            self.client.post(url, {"status": status})
            rsvp.refresh_from_db()
            self.assertEqual(rsvp.status, status)
        self.assertEqual(self.client.post(url, {"status": "invalid"}).status_code, 400)
        self.assertEqual(EventRSVP.objects.count(), 1)
        self.client.post(url, {"status": "remove"})
        self.assertEqual(EventRSVP.objects.count(), 0)
        self.client.post(url, {"status": "remove"})
        self.assertEqual(EventRSVP.objects.count(), 0)

    def test_filters_search_and_csrf(self):
        from datetime import timedelta
        from django.test import Client
        from .models import Event, EventRSVP
        Event.objects.create(organizer=self.student, title="Old gathering", starts_at=timezone.now() - timedelta(days=2), location="Library", description="Past event")
        self.assertNotContains(self.client.get(reverse("events"), {"scope": "upcoming"}), "Old gathering")
        self.assertContains(self.client.get(reverse("events"), {"scope": "past"}), "Old gathering")
        self.assertNotContains(self.client.get(reverse("events"), {"scope": "mine"}), "Old gathering")
        self.assertContains(self.client.get(reverse("events"), {"scope": "upcoming", "q": "Stokes"}), "Campus picnic")
        self.assertNotContains(self.client.get(reverse("events"), {"scope": "upcoming", "q": "absent"}), "Campus picnic")
        EventRSVP.objects.create(event=self.event, user=self.host, status="interested")
        self.assertContains(self.client.get(reverse("events"), {"scope": "rsvped"}), "Campus picnic")
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.host)
        self.assertEqual(csrf_client.post(reverse("event_delete", args=[self.event.pk])).status_code, 403)
        self.assertEqual(csrf_client.post(reverse("event_rsvp", args=[self.event.pk]), {"status": "going"}).status_code, 403)


class SuggestedEventTests(TestCase):
    def setUp(self):
        from datetime import timedelta
        from .models import Event
        self.user = get_user_model().objects.create_user(username="interest_student", email="interest@bc.edu")
        profile = complete_profile(self.user)
        profile.interests = ["Tech", "Food"]
        profile.save()
        self.client.force_login(self.user)
        self.Event = Event
        self.data = {"organizer": self.user, "starts_at": timezone.now() + timedelta(days=2), "location": "Gasson", "description": "Meet on campus"}

    def test_suggested_matches_any_tag_and_excludes_other_untagged_and_past_events(self):
        from datetime import timedelta
        self.Event.objects.create(**self.data, title="Tech meetup", tags=["Tech", "Gaming"])
        self.Event.objects.create(**self.data, title="Food meetup", tags=["Food"])
        self.Event.objects.create(**self.data, title="Music meetup", tags=["Music"])
        self.Event.objects.create(**self.data, title="Untagged meetup")
        self.Event.objects.create(**(self.data | {"starts_at": timezone.now() - timedelta(days=1)}), title="Old tech meetup", tags=["Tech"])
        response = self.client.get(reverse("events"))
        self.assertEqual(response.context["scope"], "suggested")
        self.assertEqual({e.title for e in response.context["events"]}, {"Tech meetup", "Food meetup"})
        self.assertNotContains(response, "Music meetup")
        self.assertContains(self.client.get(reverse("events"), {"scope": "upcoming"}), "Music meetup")
        response = self.client.get(reverse("events"), {"q": "Food"})
        self.assertEqual([e.title for e in response.context["events"]], ["Food meetup"])
        profile = self.user.profile
        profile.interests = ["Music"]
        profile.save()
        self.assertEqual([e.title for e in self.client.get(reverse("events")).context["events"]], ["Music meetup"])

    def test_no_interests_shows_empty_suggestions_with_profile_link(self):
        profile = self.user.profile
        profile.interests = []
        profile.save()
        self.Event.objects.create(**self.data, title="Tech meetup", tags=["Tech"])
        response = self.client.get(reverse("events"))
        self.assertEqual(len(response.context["events"]), 0)
        self.assertContains(response, "Add interests to your profile")

    def test_tag_choices_save_edit_clear_and_reject_unknown_values(self):
        data = {"title": "Tagged event", "starts_at": timezone.localtime(self.data["starts_at"]).strftime("%Y-%m-%dT%H:%M"), "location": "O'Neill Library", "description": "Campus meetup", "tags": ["Tech", "Food"]}
        self.client.post(reverse("event_create"), data)
        event = self.Event.objects.get()
        self.assertEqual(event.tags, ["Tech", "Food"])
        self.assertContains(self.client.get(reverse("event_detail", args=[event.pk])), "Tech")
        response = self.client.post(reverse("event_edit", args=[event.pk]), data | {"tags": ["Invented tag"]})
        self.assertIn("tags", response.context["form"].errors)
        self.client.post(reverse("event_edit", args=[event.pk]), data | {"tags": []})
        event.refresh_from_db()
        self.assertEqual(event.tags, [])


class UnreadMessageTests(TestCase):
    def setUp(self):
        self.reader = get_user_model().objects.create_user(username="reader", email="reader@bc.edu")
        self.sender = get_user_model().objects.create_user(username="writer", email="writer@bc.edu")
        self.outsider = get_user_model().objects.create_user(username="outsider2", email="outsider2@bc.edu")
        for user in [self.reader, self.sender, self.outsider]:
            complete_profile(user)
        self.conversation = Conversation.objects.create(title="Unread test")
        for user in [self.reader, self.sender]:
            ConversationMember.objects.create(conversation=self.conversation, user=user)
        self.client.force_login(self.reader)

    def test_header_combines_sidebar_counts_and_links_to_each_source(self):
        from .models import Event, EventRSVP

        Connection.objects.create(from_user=self.sender, to_user=self.reader, status="pending")
        for body in ("First incoming", "Second incoming"):
            Message.objects.create(conversation=self.conversation, sender=self.sender, body=body)
        event = Event.objects.create(
            organizer=self.reader, title="Meetup", starts_at=timezone.now(), location="Campus",
        )
        for user in (self.reader, self.sender):
            EventRSVP.objects.create(event=event, user=user, status="going")

        response = self.client.get(reverse("message_inbox"))
        self.assertContains(response, 'aria-label="Notifications (4)"')
        panel = response.content.decode().split('aria-label="Notification sources">', 1)[1].split("</nav>", 1)[0]
        for route, count_label in (
            ("connections", "1 pending requests"),
            ("message_inbox", "2 unread messages"),
            ("events", "1 new people going to your events"),
        ):
            self.assertIn(f'href="{reverse(route)}"', panel)
            self.assertIn(f'aria-label="{count_label}"', panel)

        self.client.force_login(self.outsider)
        response = self.client.get(reverse("message_inbox"))
        self.assertContains(response, 'aria-label="Notifications (0)"')
        self.assertContains(response, "No new notifications")

    def test_badge_counts_incoming_only_and_opening_marks_only_this_member_read(self):
        from .views import unread_messages
        Message.objects.create(conversation=self.conversation, sender=self.sender, body="First incoming")
        Message.objects.create(conversation=self.conversation, sender=self.sender, body="Second incoming")
        Message.objects.create(conversation=self.conversation, sender=self.reader, body="Own message")
        response = self.client.get(reverse("message_inbox"))
        self.assertContains(response, "2 unread messages")
        self.assertEqual(response.context["conversation_rows"][0]["unread_count"], 2)
        self.assertEqual(unread_messages(self.reader).count(), 2)
        self.client.get(reverse("message_conversation", args=[self.conversation.pk]))
        self.assertEqual(unread_messages(self.reader).count(), 0)
        self.assertEqual(unread_messages(self.sender).count(), 1)
        Message.objects.create(conversation=self.conversation, sender=self.sender, body="New after reading")
        self.assertEqual(unread_messages(self.reader).count(), 1)

    def test_other_conversations_and_nonmembers_are_not_marked_read(self):
        from .views import unread_messages
        other = Conversation.objects.create(title="Another thread")
        for user in [self.reader, self.sender]:
            ConversationMember.objects.create(conversation=other, user=user)
        Message.objects.create(conversation=other, sender=self.sender, body="Unread elsewhere")
        Message.objects.create(conversation=self.conversation, sender=self.sender, body="Read here")
        self.client.get(reverse("message_conversation", args=[self.conversation.pk]))
        self.assertEqual(unread_messages(self.reader).count(), 1)
        self.assertEqual(unread_messages(self.outsider).count(), 0)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("message_conversation", args=[other.pk])).status_code, 404)
        self.assertEqual(unread_messages(self.reader).count(), 1)


class EventBadgeTests(TestCase):
    def test_counts_distinct_other_people_at_shared_going_events_and_resets(self):
        from datetime import timedelta
        from .models import Event, EventRSVP
        from .views import new_going_people_count
        reader = get_user_model().objects.create_user(username="event_reader", email="reader@bc.edu")
        other = get_user_model().objects.create_user(username="event_other", email="other@bc.edu")
        complete_profile(reader)
        complete_profile(other)
        data = {"organizer": reader, "starts_at": timezone.now() + timedelta(days=1), "location": "Campus", "description": "Meetup"}
        first = Event.objects.create(title="First", **data)
        second = Event.objects.create(title="Second", **data)
        unrelated = Event.objects.create(title="Unrelated", **data)
        for event in [first, second]:
            EventRSVP.objects.create(event=event, user=reader, status="going")
            EventRSVP.objects.create(event=event, user=other, status="going")
        EventRSVP.objects.create(event=unrelated, user=other, status="going")
        self.assertEqual(new_going_people_count(reader), 1)
        self.client.force_login(reader)
        response = self.client.get(reverse("home"))
        self.assertContains(response, "1 new people going to your events")
        self.client.get(reverse("event_detail", args=[first.pk]))
        reader.refresh_from_db()
        self.assertEqual(new_going_people_count(reader), 1)
        self.client.get(reverse("events"))
        reader.refresh_from_db()
        self.assertEqual(new_going_people_count(reader), 0)
        self.client.force_login(other)
        # Re-saving Going must not create another notification.
        self.client.post(reverse("event_rsvp", args=[first.pk]), {"status": "going"})
        self.assertEqual(new_going_people_count(reader), 0)
        self.client.post(reverse("event_rsvp", args=[first.pk]), {"status": "interested"})
        self.assertEqual(new_going_people_count(reader), 0)
        self.client.post(reverse("event_rsvp", args=[first.pk]), {"status": "going"})
        self.assertEqual(new_going_people_count(reader), 1)
        self.client.force_login(reader)
        self.client.post(reverse("event_rsvp", args=[first.pk]), {"status": "not_going"})
        reader.refresh_from_db()
        self.assertEqual(new_going_people_count(reader), 0)


class FeedDiscoveryTests(TestCase):
    def setUp(self):
        from datetime import timedelta
        from unittest.mock import patch
        from .models import Event, Post

        for name in ("get_dining_updates", "get_routes"):
            patcher = patch(f"social.views.{name}", return_value=[])
            patcher.start()
            self.addCleanup(patcher.stop)
        self.user = get_user_model().objects.create_user(username="feed_student", email="feed@bc.edu")
        complete_profile(self.user)
        self.client.force_login(self.user)
        self.event = Event.objects.create(
            organizer=self.user, title="Career meetup", description="Meet alumni #EagleCareers",
            location="Gasson Hall", starts_at=timezone.now() + timedelta(days=1),
            category="professional", tags=["Tech"],
        )
        self.post = Post.objects.create(
            author=self.user, body="Join us #GoEagles #GOEAGLES", tags=["Music"], event=self.event,
        )
        self.other = Post.objects.create(author=self.user, body="Lunch #GoEaglesExtra", tags=["Food"])

    def items(self, **params):
        return list(self.client.get(reverse("home"), params).context["posts"])

    def test_search_posts_events_and_attached_event_information(self):
        self.assertEqual(set(self.items(q="career")), {self.post, self.event})
        self.assertEqual(self.items(q="lunch"), [self.other])
        self.assertEqual(set(self.items(q="gasson tech")), {self.post, self.event})
        self.assertEqual(self.items(q="no match"), [])
        self.assertEqual(self.items(q="feed_student"), [])
        self.assertEqual(set(self.items(q="  CAREER  ")), {self.post, self.event})

    def test_exact_hashtags_interest_category_and_combined_filters(self):
        self.assertEqual(self.post.hashtags, ["goeagles"])
        self.assertEqual(self.items(tag="#GOEAGLES"), [self.post])
        self.assertEqual(self.items(q="#GoEagles"), [self.post])
        self.assertEqual(set(self.items(tag="Tech")), {self.post, self.event})
        self.assertEqual(self.items(tag="Music"), [self.post])
        self.assertEqual(set(self.items(category="professional")), {self.post, self.event})
        self.assertEqual(self.items(category="social"), [])
        self.assertEqual(self.items(q="alumni", tag="Music", category="professional"), [self.post])
        self.assertEqual(self.items(q="alumni", tag="Food"), [])
        response = self.client.get(reverse("home"), {"q": "absent"})
        self.assertContains(response, "No matching posts or events")
        self.assertContains(self.client.get(reverse("home")), '?tag=%23goeagles')

    def test_composer_saves_event_and_interests_and_validates_choices(self):
        from .models import Post
        response = self.client.post(reverse("create_post"), {
            "body": "Hello #campus", "event": self.event.pk, "tags": ["Tech", "Music"],
        })
        self.assertRedirects(response, reverse("home"))
        post = Post.objects.get(body="Hello #campus")
        self.assertEqual(post.event, self.event)
        self.assertEqual(post.tags, ["Tech", "Music"])
        response = self.client.post(reverse("create_post"), {"body": "Bad tags", "tags": ["Unknown"]})
        self.assertIn("tags", response.context["post_form"].errors)
        response = self.client.post(reverse("create_post"), {"body": "Bad event", "event": 999999})
        self.assertIn("event", response.context["post_form"].errors)
        PostCooldown.objects.all().delete()
        self.client.post(reverse("create_post"), {"event": self.event.pk})
        self.assertTrue(Post.objects.filter(body="", event=self.event).exists())
        self.event.delete()
        post.refresh_from_db()
        self.assertIsNone(post.event)

    def test_event_category_validation_and_pagination_preserves_filters(self):
        from .forms import EventForm
        from .models import Post
        data = {
            "title": "Social night", "description": "Welcome #campus", "location": "Stokes Lawn",
            "starts_at": timezone.localtime(self.event.starts_at).strftime("%Y-%m-%dT%H:%M"),
            "category": "social",
        }
        form = EventForm(data)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["category"], "social")
        self.assertFalse(EventForm(data | {"category": "invalid"}).is_valid())
        for index in range(22):
            Post.objects.create(author=self.user, body=f"Career {index} #pagination", tags=["Tech"], event=self.event)
        response = self.client.get(reverse("home"), {
            "q": "Career", "tag": "Tech", "category": "professional", "feed_page": 1,
        })
        self.assertContains(response, "q=Career&amp;tag=Tech&amp;category=professional&amp;feed_page=2")
        self.assertEqual(len(response.context["posts"]), 20)
        self.assertTrue(self.items(q="Career", tag="Tech", category="professional", feed_page=2))


# --- Clubs ---
class ClubTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.media = tempfile.mkdtemp()
        cls.settings_override = override_settings(MEDIA_ROOT=cls.media)
        cls.settings_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.settings_override.disable()
        rmtree(cls.media)
        super().tearDownClass()

    def setUp(self):
        from .models import Club, ClubMembership
        users = get_user_model().objects
        self.officer = users.create_user(username="ofc", email="ofc@bc.edu", first_name="Olive", last_name="Officer")
        self.student = users.create_user(username="stu", email="stu@bc.edu", first_name="Stu", last_name="Dent")
        for user in (self.officer, self.student):
            complete_profile(user)
        self.club = Club.objects.create(name="Hiking Club", category="sports", description="We hike.", created_by=self.officer)
        ClubMembership.objects.create(club=self.club, user=self.officer, role="officer")
        self.data = {"name": "Chess Club", "category": "academic", "description": "Weekly games.", "tags": ["Gaming"]}
        self.client.force_login(self.officer)

    def url(self, name, *args):
        return reverse(name, args=args or [self.club.pk])

    def test_directory_lists_counts_and_combines_filters(self):
        from .models import Club, ClubMembership
        music = Club.objects.create(name="Chamber Music", category="arts", description="We play outdoors.")
        other_sports = Club.objects.create(name="Trail Runners", category="sports", description="We run outdoors.")
        ClubMembership.objects.create(club=music, user=self.officer)
        ClubMembership.objects.create(club=self.club, user=self.student)
        self.club.tags = ["Outdoors"]
        self.club.save(update_fields=["tags"])

        directory = reverse("communities")
        response = self.client.get(directory)
        self.assertTemplateUsed(response, "social/clubs_base.html")
        self.assertContains(response, f'href="{reverse("club_create")}"')
        self.assertContains(response, f'href="{self.url("club_detail")}"')
        self.assertContains(response, "2 members")
        self.assertEqual(list(response.context["clubs"]), [music, self.club, other_sports])

        narrowed = self.client.get(directory, {"q": "outdoors", "category": "sports", "scope": "mine"})
        self.assertEqual(list(narrowed.context["clubs"]), [self.club])
        self.assertContains(narrowed, "2 members")
        self.assertContains(narrowed, 'aria-current="page">My clubs')

        self.client.logout()
        self.assertRedirects(self.client.get(directory), f'{reverse("landing")}?next={directory}')

    def test_club_directory_pagination_preserves_filters(self):
        from .models import Club, ClubMembership
        for number in range(13):
            club = Club.objects.create(name=f"Hiking Group {number:02}", category="sports")
            ClubMembership.objects.create(club=club, user=self.officer)
        filters = {"q": "Hiking", "category": "sports", "scope": "mine"}
        directory = reverse("communities")
        first_page = self.client.get(directory, filters)
        self.assertEqual(len(first_page.context["clubs"]), 12)
        self.assertContains(first_page, 'q=Hiking&amp;category=sports&amp;scope=mine&amp;p=2')
        second_page = self.client.get(directory, filters | {"p": "2"})
        self.assertEqual([club.name for club in second_page.context["clubs"]], ["Hiking Group 11", "Hiking Group 12"])
        self.assertContains(second_page, "Page 2 of 2")

    def test_clubs_and_officer_labels_appear_on_self_and_person_profiles(self):
        from .models import Club, ClubMembership
        chess = Club.objects.create(**self.data)
        ClubMembership.objects.create(club=chess, user=self.officer)
        for route, args in (("profile", []), ("person_profile", [self.officer.pk])):
            if args:
                self.client.force_login(self.student)
            response = self.client.get(reverse(route, args=args))
            self.assertContains(response, f'href="{self.url("club_detail")}"')
            self.assertContains(response, f'href="{self.url("club_detail", chess.pk)}"')
            self.assertContains(response, "<strong>Hiking Club</strong><small>Officer</small>", html=True)
            self.assertContains(response, "<strong>Chess Club</strong>", html=True)
            self.assertNotContains(response, "<strong>Chess Club</strong><small>Officer</small>", html=True)
        self.assertNotContains(response, self.officer.email)

    def test_event_host_choices_enforce_officer_role_and_render_link(self):
        from .models import Club, ClubMembership, Event
        chess = Club.objects.create(**self.data)
        ClubMembership.objects.create(club=chess, user=self.officer)
        ClubMembership.objects.create(club=self.club, user=self.student)
        data = {
            "title": "Sunset hike", "location": "Stokes Lawn", "description": "Meet on campus.",
            "starts_at": timezone.localtime(timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
        }
        create = reverse("event_create")
        response = self.client.get(create)
        self.assertContains(response, 'name="club"')
        self.assertQuerySetEqual(response.context["form"].fields["club"].queryset, [self.club])
        self.assertIn("club", self.client.post(create, data | {"club": chess.pk}).context["form"].errors)
        self.client.force_login(self.student)
        self.assertIn("club", self.client.post(create, data | {"club": self.club.pk}).context["form"].errors)
        self.assertFalse(Event.objects.exists())

        self.client.force_login(self.officer)
        response = self.client.post(create, data | {"club": self.club.pk})
        event = Event.objects.get()
        self.assertEqual(event.club, self.club)
        detail = reverse("event_detail", args=[event.pk])
        self.assertRedirects(response, detail)
        host_link = f'<a href="{self.url("club_detail")}">Hiking Club</a>'
        self.assertContains(self.client.get(detail), f"<dd>{host_link}</dd>", html=True)
        self.assertContains(self.client.get(reverse("events"), {"scope": "upcoming"}), f"Hosted by {host_link}")

        edit = reverse("event_edit", args=[event.pk])
        self.assertEqual(self.client.get(edit).context["form"]["club"].value(), self.club.pk)
        self.club.memberships.filter(user=self.officer).update(role=ClubMembership.Role.MEMBER)
        self.assertContains(self.client.get(edit), "Keep current host (Hiking Club)")
        self.assertIn("club", self.client.post(edit, data | {"club": self.club.pk}).context["form"].errors)
        self.assertRedirects(self.client.post(edit, data | {"club": ""}), detail)
        event.refresh_from_db()
        self.assertEqual(event.club, self.club)

        self.club.memberships.filter(user=self.officer).update(role=ClubMembership.Role.OFFICER)
        self.assertRedirects(self.client.post(edit, data | {"club": ""}), detail)
        event.refresh_from_db()
        self.assertIsNone(event.club)
        self.assertContains(self.client.get(detail), "<dd>Olive Officer</dd>", html=True)

    def test_create_makes_creator_officer(self):
        from .models import Club
        response = self.client.post(reverse("club_create"), self.data | {"banner": photo()})
        club = Club.objects.get(name="Chess Club")
        self.assertRedirects(response, self.url("club_detail", club.pk))
        self.assertEqual(club.created_by, self.officer)
        self.assertEqual(club.tags, ["Gaming"])
        self.assertTrue(club.banner)
        self.assertTrue(club.is_officer(self.officer))

    def test_required_fields_duplicate_name_and_tag_limit(self):
        from .models import Club, Profile
        response = self.client.post(reverse("club_create"), {})
        self.assertEqual(set(response.context["form"].errors), {"name", "category", "description"})
        response = self.client.post(reverse("club_create"), self.data | {"name": "  hiking   club "})
        self.assertIn("name", response.context["form"].errors)
        response = self.client.post(reverse("club_create"), self.data | {"tags": Profile.INTERESTS[:7]})
        self.assertIn("tags", response.context["form"].errors)
        self.assertEqual(Club.objects.count(), 1)

    def test_detail_shows_club_and_officer_controls(self):
        response = self.client.get(self.url("club_detail"))
        self.assertContains(response, "Hiking Club")
        self.assertContains(response, "Edit club")
        self.assertContains(response, "Olive Officer")
        self.client.force_login(self.student)
        response = self.client.get(self.url("club_detail"))
        self.assertContains(response, "Join club")
        self.assertNotContains(response, "Edit club")
        self.assertNotContains(response, "Make officer")

    def test_edit_keeps_name_and_replaces_banner(self):
        self.client.post(self.url("club_edit"), {"name": "Hiking Club", "category": "sports", "description": "New.", "banner": photo()})
        self.club.refresh_from_db()
        first = self.club.banner.name
        self.assertEqual(self.club.description, "New.")
        self.client.post(self.url("club_edit"), {"name": "Hiking Club", "category": "sports", "description": "New."})
        self.club.refresh_from_db()
        self.assertEqual(self.club.banner.name, first)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url("club_edit"), {"name": "Hiking Club", "category": "sports", "description": "New.", "banner": photo()})
        self.club.refresh_from_db()
        self.assertNotEqual(self.club.banner.name, first)
        self.assertFalse(self.club.banner.storage.exists(first))

    def test_delete_keeps_events_but_unlinks_them(self):
        from datetime import timedelta
        from .models import Club, ClubMembership, Event
        event = Event.objects.create(
            organizer=self.officer, club=self.club, title="Blue Hills hike",
            starts_at=timezone.now() + timedelta(days=3), location="Stokes Lawn", description="Bring water.",
        )
        self.assertContains(self.client.get(self.url("club_detail")), "Blue Hills hike")
        self.assertContains(self.client.get(self.url("club_delete")), "Yes, delete club")
        self.assertRedirects(self.client.post(self.url("club_delete")), reverse("communities"))
        self.assertFalse(Club.objects.exists())
        self.assertFalse(ClubMembership.objects.exists())
        event.refresh_from_db()
        self.assertIsNone(event.club)

    def test_non_officers_cannot_manage(self):
        from .models import ClubMembership
        ClubMembership.objects.create(club=self.club, user=self.student)
        self.client.force_login(self.student)
        for name in ["club_edit", "club_delete"]:
            self.assertEqual(self.client.get(self.url(name)).status_code, 404)
            self.assertEqual(self.client.post(self.url(name), self.data).status_code, 404)
        role_url = self.url("club_member_role", self.club.pk, self.student.pk)
        self.assertEqual(self.client.post(role_url, {"role": "officer"}).status_code, 404)
        self.assertFalse(self.club.is_officer(self.student))

    def test_join_and_leave(self):
        self.client.force_login(self.student)
        self.client.post(self.url("club_join"))
        self.client.post(self.url("club_join"))
        self.assertEqual(self.club.memberships.filter(user=self.student).count(), 1)
        self.assertContains(self.client.get(self.url("club_detail")), "Leave club")
        self.client.post(self.url("club_leave"))
        self.assertFalse(self.club.memberships.filter(user=self.student).exists())
        self.client.post(self.url("club_leave"))

    def test_last_officer_cannot_leave_or_step_down(self):
        self.client.post(self.url("club_leave"))
        self.assertTrue(self.club.is_officer(self.officer))
        own_role = self.url("club_member_role", self.club.pk, self.officer.pk)
        self.client.post(own_role, {"role": "member"})
        self.assertTrue(self.club.is_officer(self.officer))
        self.client.force_login(self.student)
        self.client.post(self.url("club_join"))
        self.client.force_login(self.officer)
        self.client.post(self.url("club_member_role", self.club.pk, self.student.pk), {"role": "officer"})
        self.assertTrue(self.club.is_officer(self.student))
        self.client.post(self.url("club_leave"))
        self.assertFalse(self.club.memberships.filter(user=self.officer).exists())

    def test_role_changes_validate_role_and_membership(self):
        url = self.url("club_member_role", self.club.pk, self.student.pk)
        self.assertEqual(self.client.post(url, {"role": "officer"}).status_code, 404)
        self.client.force_login(self.student)
        self.client.post(self.url("club_join"))
        self.client.force_login(self.officer)
        self.assertEqual(self.client.post(url, {"role": "president"}).status_code, 400)
        self.client.post(url, {"role": "officer"})
        self.client.post(url, {"role": "member"})
        self.assertFalse(self.club.is_officer(self.student))

    def test_login_post_only_and_csrf(self):
        from django.test import Client
        for name in ["club_join", "club_leave"]:
            self.assertEqual(self.client.get(self.url(name)).status_code, 405)
        self.assertEqual(self.client.get(self.url("club_member_role", self.club.pk, self.officer.pk)).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.officer)
        self.assertEqual(csrf_client.post(self.url("club_delete")).status_code, 403)
        self.client.logout()
        for name, args in [("club_create", []), ("club_detail", [self.club.pk]), ("club_edit", [self.club.pk]), ("club_delete", [self.club.pk])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 302)
        self.assertEqual(self.client.post(self.url("club_join")).status_code, 302)


class GroupChatTests(TestCase):
    """Club chats (officers post to every member) and event chats (host + RSVPs)."""

    def setUp(self):
        from datetime import timedelta
        from .models import Club, ClubMembership, Event

        user_model = get_user_model()
        self.officer = user_model.objects.create_user(username="officer", email="officer@bc.edu", first_name="Olivia", last_name="Officer")
        self.member = user_model.objects.create_user(username="member", email="member@bc.edu")
        self.outsider = user_model.objects.create_user(username="outsider", email="outsider@bc.edu")
        for user in (self.officer, self.member, self.outsider):
            complete_profile(user)
        self.club = Club.objects.create(name="Chess Club", description="Chess.", category="academic", created_by=self.officer)
        ClubMembership.objects.create(club=self.club, user=self.officer, role=ClubMembership.Role.OFFICER)
        self.event_data = {
            "title": "Bonfire",
            "starts_at": timezone.localtime(timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
            "location": "Stokes Lawn",
            "description": "Bring marshmallows.",
        }

    def chat_members(self, conversation):
        return set(conversation.memberships.values_list("user_id", flat=True))

    # --- Club chats ---

    def test_joining_and_leaving_club_updates_its_chat(self):
        self.client.force_login(self.member)
        self.client.post(reverse("club_join", args=[self.club.pk]))
        chat = Conversation.objects.get(club=self.club)
        self.assertIn(self.member.pk, self.chat_members(chat))
        self.client.post(reverse("club_leave", args=[self.club.pk]))
        self.assertNotIn(self.member.pk, self.chat_members(chat))

    def test_new_club_creates_chat_with_founder(self):
        self.client.force_login(self.outsider)
        self.client.post(reverse("club_create"), {"name": "Ski Club", "description": "Skiing.", "category": "sports"})
        chat = Conversation.objects.get(club__name="Ski Club")
        self.assertEqual(self.chat_members(chat), {self.outsider.pk})

    def test_officer_posts_reach_members_and_members_cannot_post(self):
        self.client.force_login(self.member)
        self.client.post(reverse("club_join", args=[self.club.pk]))
        chat = Conversation.objects.get(club=self.club)
        ConversationMember.objects.get_or_create(conversation=chat, user=self.officer)

        self.client.force_login(self.officer)
        self.client.post(reverse("message_conversation", args=[chat.pk]), {"body": "Meeting moved to Friday"})
        self.assertEqual(chat.messages.get().body, "Meeting moved to Friday")

        self.client.force_login(self.member)
        response = self.client.get(reverse("message_inbox") + "?tab=clubs")
        self.assertContains(response, "Chess Club")
        self.assertContains(response, "1 unread")
        response = self.client.get(reverse("message_conversation", args=[chat.pk]))
        self.assertContains(response, "Meeting moved to Friday")
        self.assertContains(response, "Only club officers can post")
        self.assertNotContains(response, 'name="body"')
        self.client.post(reverse("message_conversation", args=[chat.pk]), {"body": "Can I post?"})
        self.assertEqual(chat.messages.count(), 1)

    def test_club_chats_stay_out_of_other_tabs(self):
        self.client.force_login(self.member)
        self.client.post(reverse("club_join", args=[self.club.pk]))
        for tab in ("messages", "events", "marketplace"):
            response = self.client.get(reverse("message_inbox") + f"?tab={tab}")
            self.assertEqual(response.context["conversation_rows"], [])
        response = self.client.get(reverse("message_inbox") + "?tab=clubs")
        self.assertEqual([row["title"] for row in response.context["conversation_rows"]], ["Chess Club"])

    def test_outsider_cannot_open_club_chat(self):
        self.client.force_login(self.member)
        self.client.post(reverse("club_join", args=[self.club.pk]))
        chat = Conversation.objects.get(club=self.club)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("message_conversation", args=[chat.pk])).status_code, 404)

    # --- Event chats ---

    def create_event(self):
        from .models import Event

        self.client.force_login(self.officer)
        self.client.post(reverse("event_create"), self.event_data)
        return Event.objects.get(title="Bonfire")

    def test_creating_event_adds_host_to_its_chat(self):
        event = self.create_event()
        chat = Conversation.objects.get(event=event)
        self.assertEqual(self.chat_members(chat), {self.officer.pk})
        response = self.client.get(reverse("message_inbox") + "?tab=events")
        self.assertContains(response, "Bonfire")
        self.assertEqual(response.context["tabs"][2]["label"], "Events")

    def test_rsvp_adds_and_removes_from_event_chat(self):
        event = self.create_event()
        chat = Conversation.objects.get(event=event)
        self.client.force_login(self.member)
        self.client.post(reverse("event_rsvp", args=[event.pk]), {"status": "going"})
        self.assertIn(self.member.pk, self.chat_members(chat))
        self.client.post(reverse("event_rsvp", args=[event.pk]), {"status": "interested"})
        self.assertIn(self.member.pk, self.chat_members(chat))
        self.client.post(reverse("event_rsvp", args=[event.pk]), {"status": "not_going"})
        self.assertNotIn(self.member.pk, self.chat_members(chat))
        self.client.post(reverse("event_rsvp", args=[event.pk]), {"status": "going"})
        self.client.post(reverse("event_rsvp", args=[event.pk]), {"status": "remove"})
        self.assertNotIn(self.member.pk, self.chat_members(chat))

    def test_host_stays_in_chat_whatever_their_rsvp(self):
        event = self.create_event()
        chat = Conversation.objects.get(event=event)
        self.client.post(reverse("event_rsvp", args=[event.pk]), {"status": "not_going"})
        self.assertIn(self.officer.pk, self.chat_members(chat))

    def test_host_label_shows_on_host_messages_only(self):
        event = self.create_event()
        chat = Conversation.objects.get(event=event)
        self.client.post(reverse("message_conversation", args=[chat.pk]), {"body": "See you there!"})
        self.client.force_login(self.member)
        self.client.post(reverse("event_rsvp", args=[event.pk]), {"status": "going"})
        self.client.post(reverse("message_conversation", args=[chat.pk]), {"body": "Cannot wait"})
        response = self.client.get(reverse("message_conversation", args=[chat.pk]))
        self.assertContains(response, "See you there!")
        self.assertContains(response, "Cannot wait")
        self.assertContains(response, '<span class="h-host-badge">Host</span>', count=1)

    def test_event_detail_links_to_chat_only_for_people_in_it(self):
        event = self.create_event()
        chat = Conversation.objects.get(event=event)
        chat_url = reverse("message_conversation", args=[chat.pk])
        self.assertContains(self.client.get(reverse("event_detail", args=[event.pk])), chat_url)
        self.client.force_login(self.outsider)
        self.assertNotContains(self.client.get(reverse("event_detail", args=[event.pk])), chat_url)
