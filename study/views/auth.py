from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LogoutView
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from study.models import LoginThrottle

logger = logging.getLogger(__name__)


def _client_key(request) -> str:
    """Identify the client for login throttling.

    Behind Caddy, the last X-Forwarded-For entry is the address Caddy saw.
    Only trust that header when explicitly configured; otherwise use
    REMOTE_ADDR. The app container should never be exposed directly when this
    option is enabled.
    """
    if settings.TRUST_X_FORWARDED_FOR:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            return parts[-1][:128]
    return (request.META.get("REMOTE_ADDR") or "unknown")[:128]


def _safe_next(request, candidate: str | None) -> str:
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return reverse("home")


def _record_failure(client_key: str) -> None:
    now = timezone.now()
    with transaction.atomic():
        record, _ = LoginThrottle.objects.select_for_update().get_or_create(client_key=client_key)
        if record.locked_until and record.locked_until <= now:
            record.locked_until = None
            record.failures = 0
        if record.last_failure_at and (
            now - record.last_failure_at
        ).total_seconds() > settings.LOGIN_FAILURE_WINDOW_SECONDS:
            record.failures = 0
        record.failures += 1
        record.last_failure_at = now
        if record.failures >= settings.LOGIN_FAILURE_LIMIT:
            record.locked_until = now + timedelta(seconds=settings.LOGIN_LOCKOUT_SECONDS)
        record.save(update_fields=["failures", "last_failure_at", "locked_until"])


@login_not_required
def login_view(request):
    next_url = request.POST.get("next") or request.GET.get("next") or ""
    if request.user.is_authenticated:
        return redirect(_safe_next(request, next_url))

    if request.method == "POST":
        client_key = _client_key(request)
        now = timezone.now()
        record = LoginThrottle.objects.filter(client_key=client_key).first()
        if record is not None and record.is_locked(now):
            seconds = record.remaining_lock_seconds(now)
            messages.error(request, f"尝试次数过多，请约 {max(1, (seconds + 59) // 60)} 分钟后再试。")
            return render(
                request,
                "study/auth/login.html",
                {"next": next_url},
                status=429,
            )

        password = request.POST.get("password", "")
        user = authenticate(
            request,
            username=settings.ACCESS_USERNAME,
            password=password,
        )
        if user is not None and user.is_active:
            LoginThrottle.objects.filter(client_key=client_key).delete()
            login(request, user)
            return redirect(_safe_next(request, next_url))

        _record_failure(client_key)
        logger.warning("Failed login attempt from %s", client_key)
        messages.error(request, "访问密码不正确。")
        return render(request, "study/auth/login.html", {"next": next_url})

    return render(request, "study/auth/login.html", {"next": next_url})


@login_not_required
def admin_login_redirect(request):
    if request.user.is_authenticated and request.user.is_staff:
        return redirect(reverse("admin:index"))
    return redirect(f"{reverse('login')}?next={reverse('admin:index')}")


logout_view = LogoutView.as_view(next_page="login")
