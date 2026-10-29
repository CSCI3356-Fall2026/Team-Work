import tempfile
from io import BytesIO
from shutil import rmtree

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forms import class_year_choices
from .models import Conversation, ConversationMember, Listing, Message, Profile


def photo():
    stream = BytesIO()
    Image.new("RGB", (30, 30), "maroon").save(stream, format="PNG")
    return SimpleUploadedFile("lamp.png", stream.getvalue(), content_type="image/png")


def complete_profile(user):
    return Profile.objects.create(
        user=user, class_year=class_year_choices()[0][0], major="Biology", completed_at=timezone.now()
    )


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

    def test_uploaded_photo_replaces_google_picture(self):
        Profile.objects.create(user=self.user, picture_url="https://example.com/google.jpg")
        self.client.post(reverse("profile_edit"), self.data | {"photo": photo()})
        profile = Profile.objects.get(user=self.user)
        self.assertTrue(profile.avatar_url.startswith("/media/profiles/"))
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
        inbox = self.client.get(reverse("message_inbox"))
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

