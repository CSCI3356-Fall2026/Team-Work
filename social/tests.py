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
from .models import Listing, Profile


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
