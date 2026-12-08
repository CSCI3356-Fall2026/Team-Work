from pathlib import PurePosixPath

from django.contrib import admin
from django.contrib.auth.decorators import login_required
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import FileSystemStorage
from django.http import FileResponse, Http404
from django.urls import include, path
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_safe


IMAGE_CONTENT_TYPES = {
    ".apng": "image/png",
    ".jfif": "image/jpeg",
    ".jpe": "image/jpeg",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


@login_required
@require_safe
@cache_control(private=True, no_cache=True)
def uploaded_image(request, name):
    suffix = PurePosixPath(name).suffix.lower()
    content_type = IMAGE_CONTENT_TYPES.get(suffix)
    if content_type is None:
        raise Http404
    try:
        image = FileSystemStorage().open(name, "rb")
    except (FileNotFoundError, IsADirectoryError, SuspiciousFileOperation) as error:
        raise Http404 from error
    return FileResponse(image, content_type=content_type)


urlpatterns = [
    path("admin/", admin.site.urls),
    path("media/<path:name>", uploaded_image, name="uploaded_image"),
    path("", include("social.urls")),
]
