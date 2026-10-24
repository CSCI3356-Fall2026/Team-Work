# from django.contrib import admin
# from django.urls import include, path
# urlpatterns = [path("admin/", admin.site.urls), path("", include("social.urls"))]

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path


urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("social.urls")),
]

#serves loaded images (from posts) during local development DOES NOT STORE IMAGES IF DEPLOYED
if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )