from __future__ import annotations

from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse

from study.models import LoginThrottle

pytestmark = pytest.mark.django_db


def test_anonymous_requests_are_redirected_to_login(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response.url.startswith("/login/?next=/")
    assert client.get("/practice/").status_code == 302
    assert client.get("/admin/").status_code == 302
    assert client.get("/healthz/").status_code == 200
    assert client.get("/robots.txt").content.decode().startswith("User-agent: *")
    assert client.get("/login/").status_code == 200


def test_login_with_correct_password(client, owner):
    response = client.post("/login/", {"password": "TestPass123!"})
    assert response.status_code == 302
    assert response.url == "/"
    home = client.get("/")
    assert home.status_code == 200
    assert "退出登录" in home.content.decode()


def test_wrong_password_is_rejected(client, owner):
    response = client.post("/login/", {"password": "wrong-password"})
    assert response.status_code == 200
    assert "访问密码不正确" in response.content.decode()
    assert client.get("/").status_code == 302


def test_login_throttle(client, owner, settings):
    settings.LOGIN_FAILURE_LIMIT = 3
    settings.LOGIN_LOCKOUT_SECONDS = 120
    for _ in range(3):
        response = client.post("/login/", {"password": "bad-password"})
        assert response.status_code == 200
    blocked = client.post("/login/", {"password": "TestPass123!"})
    assert blocked.status_code == 429
    assert "尝试次数过多" in blocked.content.decode()
    record = LoginThrottle.objects.get()
    assert record.is_locked()


def test_login_redirects_to_safe_next(client, owner):
    response = client.post(
        "/login/",
        {"password": "TestPass123!", "next": "/practice/"},
    )
    assert response.status_code == 302
    assert response.url == "/practice/"


def test_login_ignores_external_next(client, owner):
    response = client.post(
        "/login/",
        {"password": "TestPass123!", "next": "https://evil.example.com"},
    )
    assert response.status_code == 302
    assert response.url == "/"


def test_admin_accessible_after_login(client, owner):
    client.force_login(owner)
    response = client.get("/admin/")
    assert response.status_code == 200


def test_admin_login_path_redirects_to_site_login(client, owner):
    anonymous = client.get("/admin/login/")
    assert anonymous.status_code == 302
    assert anonymous.url.startswith("/login/?next=/admin/")

    client.force_login(owner)
    authenticated = client.get("/admin/login/")
    assert authenticated.status_code == 302
    assert authenticated.url == "/admin/"


def test_media_requires_login(client, logged_client, settings):
    media_dir = Path(settings.MEDIA_ROOT) / "answers"
    media_dir.mkdir(parents=True, exist_ok=True)
    (media_dir / "secret.png").write_bytes(b"not-a-real-image")

    anonymous = client.get("/media/answers/secret.png")
    assert anonymous.status_code == 302

    logged_in = logged_client.get("/media/answers/secret.png")
    assert logged_in.status_code == 200
    assert b"".join(logged_in.streaming_content) == b"not-a-real-image"


def test_ensure_owner_creates_account_without_existing_user(db, monkeypatch, settings):
    settings.ACCESS_USERNAME = "owner"
    monkeypatch.setenv("APP_PASSWORD", "VeryStrongPassword-2026")
    call_command("ensure_owner", verbosity=0)
    user_model = get_user_model()
    user = user_model.objects.get(username="owner")
    assert user.is_superuser and user.is_staff and user.is_active
    assert user.check_password("VeryStrongPassword-2026")


def test_ensure_owner_does_not_reset_existing_password(db, monkeypatch, owner, settings):
    settings.ACCESS_USERNAME = "owner"
    monkeypatch.setenv("APP_PASSWORD", "DifferentPassword-2026")
    call_command("ensure_owner", verbosity=0)
    owner.refresh_from_db()
    assert owner.check_password("TestPass123!") is True
    assert owner.check_password("DifferentPassword-2026") is False


def test_logout_requires_post_and_logs_out(logged_client):
    response = logged_client.post(reverse("logout"))
    assert response.status_code == 302
    assert response.url == reverse("login")
    assert logged_client.get("/").status_code == 302


def test_logout_view_available_to_anonymous_is_redirected(client):
    response = client.post(reverse("logout"))
    assert response.status_code == 302
    assert response.url.startswith("/login/")


def test_ensure_owner_rejects_placeholder_password(db, monkeypatch, settings):
    monkeypatch.setenv("APP_PASSWORD", "replace-with-a-strong-access-password")
    with pytest.raises(CommandError, match="占位值"):
        call_command("ensure_owner")


def test_django_settings_has_login_required_middleware():
    assert "django.contrib.auth.middleware.LoginRequiredMiddleware" in django_settings.MIDDLEWARE
