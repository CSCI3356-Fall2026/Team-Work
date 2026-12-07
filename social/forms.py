from django import forms
from django.utils import timezone

from .models import Club, ClubMembership, Event, Listing, Message, Profile, Report
from .locations import (
    CUSTOM_PIN_MIN_DISTANCE_METERS,
    EVENT_LOCATIONS,
    LOCATION_ALIASES,
    is_within_campus_map,
    nearby_preset_location,
)


class MultipleImageInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    widget = MultipleImageInput

    def clean(self, data, initial=None):
        if not data:
            return []

        files = data if isinstance(data, (list, tuple)) else [data]

        if len(files) > 4:
            raise forms.ValidationError(
                "You can upload up to four images per post."
            )

        cleaned_files = []

        for uploaded_file in files:
            if uploaded_file.size > 5 * 1024 * 1024:
                raise forms.ValidationError(
                    "Each image must be 5 MB or smaller."
                )

            image = super().clean(uploaded_file, initial)

            if image.image.format not in {"JPEG", "PNG", "WEBP"}:
                raise forms.ValidationError(
                    "Use JPEG, PNG, or WebP images."
                )

            if image.image.width * image.image.height > 20_000_000:
                raise forms.ValidationError(
                    "Each image must be 20 megapixels or smaller."
                )

            cleaned_files.append(image)

        return cleaned_files


class PostForm(forms.Form):
    event = forms.ModelChoiceField(
        queryset=Event.objects.filter(organizer__is_active=True).order_by("-starts_at", "title"),
        required=False,
        empty_label="Choose a campus event (optional)",
        label="Campus event",
    )
    tags = forms.MultipleChoiceField(
        choices=[(interest, interest) for interest in Profile.INTERESTS],
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="Interest tags",
    )

    body = forms.CharField(
        required=False,
        max_length=3000,
        widget=forms.Textarea(
            attrs={
                "id": "post-body",
                "rows": 3,
                "placeholder": "Share something with your campus...",
            }
        ),
    )

    images = MultipleImageField(
        required=False,
        widget=MultipleImageInput(
            attrs={
                "accept": "image/jpeg,image/png,image/webp",
            }
        ),
    )

    def clean(self):
        cleaned_data = super().clean()

        # Do not add a misleading empty-post error when image
        # validation has already failed.
        if self.errors:
            return cleaned_data

        if not any(cleaned_data.get(field) for field in ("body", "images", "event")):
            raise forms.ValidationError(
                "Write something, add an image, or tag a campus event."
            )

        return cleaned_data


class CommentForm(forms.Form):
    body = forms.CharField(max_length=1000)


class ReportForm(forms.ModelForm):
    class Meta:
        model = Report
        fields = ["reason", "details"]
        labels = {"reason": "What's wrong?", "details": "Anything else we should know?"}
        widgets = {"details": forms.Textarea(attrs={"rows": 4, "maxlength": 1000})}
        help_texts = {"details": "Up to 1,000 characters. Required if you choose Something else."}

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("reason") == Report.Reason.OTHER and not cleaned.get("details", "").strip():
            if "details" not in self.errors:
                self.add_error("details", "Tell us what's wrong.")
        return cleaned


class ListingForm(forms.ModelForm):
    class Meta:
        model = Listing
        fields = ["title", "price", "category", "description", "photo"]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "e.g. Desk lamp", "autofocus": True}),
            "price": forms.NumberInput(attrs={"min": "0", "step": "0.01", "placeholder": "0.00"}),
            "description": forms.Textarea(attrs={"rows": 5, "placeholder": "Describe the item, its condition, and pickup details."}),
            "photo": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
        }
        help_texts = {"photo": "Upload a JPEG, PNG, or WebP photo (up to 5 MB)."}

    def clean_photo(self):
        return validate_photo(self.cleaned_data["photo"])


def validate_photo(photo):
    if not getattr(photo, "content_type", None):
        return photo  # Keep the existing photo when editing without a replacement.
    if photo.size > 5 * 1024 * 1024:
        raise forms.ValidationError("The photo must be 5 MB or smaller.")
    if photo.image.format not in {"JPEG", "PNG", "WEBP"}:
        raise forms.ValidationError("Use a JPEG, PNG, or WebP photo.")
    if photo.image.width * photo.image.height > 20_000_000:
        raise forms.ValidationError("The photo must be 20 megapixels or smaller.")
    return photo


class MessageReplyForm(forms.Form):
    body = forms.CharField(
        required=False,
        max_length=Message.MAX_BODY_LENGTH,
        widget=forms.Textarea(attrs={"id": "reply-body", "rows": 3}),
        error_messages={"max_length": "Messages must be 4,000 characters or fewer."},
    )
    latitude = forms.DecimalField(required=False, max_digits=9, decimal_places=6, widget=forms.HiddenInput)
    longitude = forms.DecimalField(required=False, max_digits=9, decimal_places=6, widget=forms.HiddenInput)

    def __init__(self, *args, allow_meetup_pin=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.allow_meetup_pin = allow_meetup_pin
        if not allow_meetup_pin:
            self.fields["body"].widget.attrs["required"] = True

    def clean(self):
        cleaned = super().clean()
        if "latitude" in self.errors or "longitude" in self.errors:
            return cleaned

        latitude, longitude = cleaned.get("latitude"), cleaned.get("longitude")
        if latitude is None and longitude is None:
            if not cleaned.get("body") and "body" not in self.errors:
                self.add_error("body", "Write a message before sending.")
            return cleaned

        if not self.allow_meetup_pin:
            self.add_error(None, "Meetup pins are available in marketplace conversations.")
        elif latitude is None or longitude is None or not is_within_campus_map(longitude, latitude):
            self.add_error(None, "Choose a pin within the campus map.")
        return cleaned


def class_year_choices():
    # The incoming first-year class graduates four years after the fall it starts.
    today = timezone.localdate()
    senior_year = today.year + (1 if today.month >= 8 else 0)
    return [(year, f"Class of {year}") for year in range(senior_year, senior_year + 4)]


class ProfileForm(forms.ModelForm):
    # Fields a draft may hold; the photo cannot be kept outside a real upload.
    DRAFT_FIELDS = ["class_year", "major", "second_major", "interests", "bio"]

    class_year = forms.TypedChoiceField(coerce=int, label="Class year")
    major = forms.ChoiceField(label="Major")
    second_major = forms.ChoiceField(label="Second major", required=False)
    interests = forms.MultipleChoiceField(
        choices=[(tag, tag) for tag in Profile.INTERESTS],
        widget=forms.CheckboxSelectMultiple,
        required=False,
        help_text="Optional. Pick up to six.",
    )
    remove_photo = forms.BooleanField(label="Remove my uploaded photo", required=False)

    class Meta:
        model = Profile
        fields = ["class_year", "major", "second_major", "interests", "bio", "photo"]
        labels = {"bio": "Short bio", "photo": "Profile photo"}
        widgets = {
            "bio": forms.Textarea(attrs={"rows": 3, "maxlength": 300, "placeholder": "A line or two about you, e.g. dorm, teams, what you're into."}),
            "photo": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
        }
        help_texts = {
            "bio": "Optional. Up to 300 characters.",
            "photo": "Optional. Your Google photo is used until you upload one. JPEG, PNG, or WebP up to 5 MB.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        majors = [(major, major) for major in Profile.MAJORS]
        self.fields["class_year"].choices = [("", "Select your class year")] + class_year_choices()
        self.fields["major"].choices = [("", "Select a major")] + majors
        self.fields["second_major"].choices = [("", "None")] + majors
        if not self.instance.photo:
            del self.fields["remove_photo"]

    def clean_photo(self):
        return validate_photo(self.cleaned_data["photo"])

    def clean_interests(self):
        interests = self.cleaned_data["interests"]
        if len(interests) > 6:
            raise forms.ValidationError("Pick up to six interests.")
        return interests

    def clean(self):
        cleaned_data = super().clean()
        major = cleaned_data.get("major")
        if major and major == cleaned_data.get("second_major"):
            self.add_error("second_major", "Choose a different second major, or None.")
        return cleaned_data

    def save(self, commit=True):
        profile = super().save(commit=False)
        if self.cleaned_data.get("remove_photo") and "photo" not in self.files:
            profile.photo = None
        profile.draft = {}
        profile.completed_at = profile.completed_at or timezone.now()
        if commit:
            profile.save()
        return profile

    def draft_data(self):
        """Raw input for the draftable fields, saved without validation."""
        return {
            name: self.data.getlist(name) if name == "interests" else self.data.get(name, "")
            for name in self.DRAFT_FIELDS
        }


class EventForm(forms.ModelForm):
    CUSTOM_LOCATION = "custom"
    location = forms.ChoiceField(
        choices=[("", "Select a location"), (CUSTOM_LOCATION, "Custom Location")]
        + [(name, name) for name in EVENT_LOCATIONS],
        help_text="Choose the meeting point that will appear on the campus map.",
    )
    custom_location_name = forms.CharField(label="Meeting point name", max_length=200, required=False)

    @property
    def reserved_location_names(self):
        return [label for _, label in self.fields["location"].choices] + list(LOCATION_ALIASES)

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        location = self.initial.get("location")
        if self.instance.latitude is not None and self.instance.longitude is not None:
            self.initial.update(location=self.CUSTOM_LOCATION, custom_location_name=location)
        elif location in LOCATION_ALIASES:
            self.initial["location"] = LOCATION_ALIASES[location]
        elif not location:
            self.initial["location"] = ""

        clubs = Club.objects.none()
        if user is not None and user.is_authenticated:
            clubs = Club.objects.filter(memberships__user=user, memberships__role=ClubMembership.Role.OFFICER)
        self.fields["club"].queryset = clubs
        self.fields["club"].empty_label = "No club"

        self.current_host_to_keep = None
        if self.instance.club_id and not clubs.filter(pk=self.instance.club_id).exists():
            self.current_host_to_keep = self.instance.club
            self.initial["club"] = None
            self.fields["club"].empty_label = f"Keep current host ({self.current_host_to_keep.name})"

    def clean_starts_at(self):
        starts_at = self.cleaned_data["starts_at"]
        # Details of an event that already happened can still be edited.
        original = self.instance.starts_at
        # The form works in whole minutes, so ignore any stored seconds.
        unchanged = original is not None and starts_at == original.replace(second=0, microsecond=0)
        if not unchanged and starts_at < timezone.now():
            raise forms.ValidationError("Choose a date and time in the future.")
        return starts_at

    def clean_club(self):
        return self.cleaned_data["club"] or self.current_host_to_keep

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("location") != self.CUSTOM_LOCATION:
            cleaned.update(latitude=None, longitude=None)
            return cleaned

        name = cleaned.get("custom_location_name")
        if not name and "custom_location_name" not in self.errors:
            self.add_error("custom_location_name", "Enter a name for the meeting point.")
        elif name and " ".join(name.split()).casefold() in {
            label.casefold() for label in self.reserved_location_names
        }:
            self.add_error("custom_location_name", "Choose a different name. This name is reserved for the location dropdown.")
        latitude, longitude = cleaned.get("latitude"), cleaned.get("longitude")
        if latitude is None or longitude is None:
            self.add_error("location", "Drop a pin on the campus map.")
        elif not is_within_campus_map(longitude, latitude):
            self.add_error("location", "Choose a pin within the campus map.")
        elif preset := nearby_preset_location(longitude, latitude):
            self.add_error(
                "location",
                f"Choose a pin at least {CUSTOM_PIN_MIN_DISTANCE_METERS} meters from {preset}, or select it from the dropdown.",
            )
        if "location" not in self.errors and "custom_location_name" not in self.errors:
            cleaned["location"] = name
        return cleaned

    tags = forms.MultipleChoiceField(
        choices=[(interest, interest) for interest in Profile.INTERESTS],
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="Interest tags",
        help_text="Optional. Students with any of these interests will see this event in Suggested.",
    )

    class Meta:
        model = Event
        fields = ["title", "starts_at", "location", "custom_location_name", "latitude", "longitude", "category", "club", "description", "tags"]
        labels = {"starts_at": "Date and time", "club": "Host club"}
        widgets = {
            "latitude": forms.HiddenInput(),
            "longitude": forms.HiddenInput(),
            "starts_at": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
            "description": forms.Textarea(attrs={"rows": 5}),
        }
        help_texts = {
            "starts_at": "Boston time (America/New_York).",
            "club": "Optional. You can select a club where you are an officer.",
            "description": "Tell students what to expect. Up to 2,000 characters. Add hashtags like #GoEagles to help students find your event.",
        }


class ClubForm(forms.ModelForm):
    tags = forms.MultipleChoiceField(
        choices=[(interest, interest) for interest in Profile.INTERESTS],
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="Interest tags",
        help_text="Optional. Pick up to six so students with these interests can find your club.",
    )

    class Meta:
        model = Club
        fields = ["name", "category", "description", "meeting_info", "contact_email", "tags", "banner"]
        labels = {"meeting_info": "When and where you meet", "contact_email": "Contact email", "banner": "Banner image"}
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. BC Hiking Club", "autofocus": True}),
            "description": forms.Textarea(attrs={"rows": 5, "placeholder": "What your club does and who should join."}),
            "meeting_info": forms.TextInput(attrs={"placeholder": "e.g. Tuesdays at 7 PM in Stokes 195"}),
            "banner": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
        }
        help_texts = {
            "description": "Up to 2,000 characters.",
            "meeting_info": "Optional.",
            "contact_email": "Optional. Shown on your club page.",
            "banner": "Optional. JPEG, PNG, or WebP up to 5 MB.",
        }

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        taken = Club.objects.filter(name__iexact=name).exclude(pk=self.instance.pk)
        if taken.exists():
            raise forms.ValidationError("A club with this name already exists.")
        return name

    def clean_tags(self):
        tags = self.cleaned_data["tags"]
        if len(tags) > 6:
            raise forms.ValidationError("Pick up to six interest tags.")
        return tags

    def clean_banner(self):
        banner = self.cleaned_data["banner"]
        return validate_photo(banner) if banner else banner
