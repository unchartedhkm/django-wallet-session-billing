from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("apps.accounts.urls")),
    path("api/wallet/", include("apps.wallets.urls")),
    path("api/sessions/", include("apps.consultations.urls")),
]
