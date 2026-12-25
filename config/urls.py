from django.contrib import admin
from django.urls import include, path

from study.views import auth

urlpatterns = [
    path("admin/login/", auth.admin_login_redirect, name="admin_login_redirect"),
    path("admin/", admin.site.urls),
    path("", include("study.urls")),
]
