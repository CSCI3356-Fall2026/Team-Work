from django import forms

from .models import Listing
#for creating posts on main page
#Posts currently don't have a size limit, this should be changed later in development
#Future features to implement:
    #tags, likes, change time posts from "__ days ago" to "posts on [date at]"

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

        if not cleaned_data.get("body") and not cleaned_data.get("images"):
            raise forms.ValidationError(
                "Write something or add at least one image."
            )

        return cleaned_data


class CommentForm(forms.Form):
    body = forms.CharField(max_length=1000)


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
        photo = self.cleaned_data["photo"]
        if not getattr(photo, "content_type", None):
            return photo  # Keep the existing photo when editing without a replacement.
        if photo.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The photo must be 5 MB or smaller.")
        if photo.image.format not in {"JPEG", "PNG", "WEBP"}:
            raise forms.ValidationError("Use a JPEG, PNG, or WebP photo.")
        if photo.image.width * photo.image.height > 20_000_000:
            raise forms.ValidationError("The photo must be 20 megapixels or smaller.")
        return photo
