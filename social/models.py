from functools import partial
from uuid import uuid4

from django.conf import settings
from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver


def post_image_path(instance, filename):
    extension = filename.rsplit(".", 1)[-1].lower()
    return f"posts/{instance.post_id}/{uuid4().hex}.{extension}"


class Profile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    picture_url = models.URLField(max_length=1000, blank=True)

    def __str__(self):
        return f"Profile for {self.user}"


class Post(models.Model):
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="posts",
    )
    body = models.TextField(max_length=3000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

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