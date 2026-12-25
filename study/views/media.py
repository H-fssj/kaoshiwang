from __future__ import annotations

import logging

from django.conf import settings
from django.contrib.auth.decorators import login_not_required, login_required
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.views.static import serve as static_serve

from study.services.images import ImageUploadError, save_uploaded_image

logger = logging.getLogger(__name__)


@login_required
def serve_media(request, path):
    response = static_serve(request, path, document_root=settings.MEDIA_ROOT)
    response["Cache-Control"] = "private, max-age=3600"
    return response


@login_required
@require_POST
def upload_image(request):
    if not request.user.is_staff:
        return JsonResponse({"error": "没有权限。"}, status=403)
    uploaded = request.FILES.get("image")
    if uploaded is None:
        return JsonResponse({"error": "请选择图片。"}, status=400)
    try:
        url = save_uploaded_image(uploaded, folder="questions", max_dimension=4096)
    except ImageUploadError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse({"url": url, "markdown": f"![图片]({url})"})


@login_not_required
def healthz(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        logger.exception("Health check failed")
        return JsonResponse({"status": "error"}, status=503)
    return JsonResponse({"status": "ok", "version": settings.APP_VERSION})


@login_not_required
def robots_txt(request):
    from django.http import HttpResponse

    return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")
