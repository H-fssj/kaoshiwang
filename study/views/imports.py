from __future__ import annotations

import logging
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from study.models import ImportBatch
from study.services.imports import (
    ImportPackageError,
    build_template_csv,
    build_template_xlsx,
    cleanup_stale_previews,
    find_source_file,
    import_parsed,
    parse_import,
    remove_staging,
    stage_upload,
    staging_dir_for,
)

logger = logging.getLogger(__name__)


def _get_batch(request, batch_id):
    return get_object_or_404(ImportBatch, pk=batch_id, user=request.user)


def _recent_batches(request, limit: int = 10):
    return ImportBatch.objects.filter(user=request.user).order_by("-created_at")[:limit]


@require_http_methods(["GET", "POST"])
def upload(request):
    cleanup_stale_previews(request.user)
    if request.method == "POST":
        uploaded = request.FILES.get("file")
        if uploaded is None:
            messages.error(request, "请选择要导入的文件。")
            return redirect("import_upload")

        filename = Path(uploaded.name or "import").name[:255]
        batch = ImportBatch.objects.create(user=request.user, filename=filename)
        try:
            staging_dir = stage_upload(uploaded, batch.id)
            parsed = parse_import(staging_dir)
        except ImportPackageError as exc:
            batch.status = ImportBatch.Status.FAILED
            batch.errors = [{"row": 0, "message": str(exc)}]
            batch.error_count = 1
            batch.save(update_fields=["status", "errors", "error_count"])
            remove_staging(batch.id)
            return redirect("import_preview", batch_id=batch.id)
        except Exception:  # noqa: BLE001
            logger.exception("Unexpected import upload error")
            batch.status = ImportBatch.Status.FAILED
            batch.errors = [{"row": 0, "message": "导入文件无法处理，请检查文件格式后重试。"}]
            batch.error_count = 1
            batch.save(update_fields=["status", "errors", "error_count"])
            remove_staging(batch.id)
            return redirect("import_preview", batch_id=batch.id)

        batch.total_rows = parsed.total_rows
        batch.error_count = parsed.error_count
        batch.errors = parsed.errors
        batch.summary = parsed.summary
        batch.status = ImportBatch.Status.FAILED if parsed.errors else ImportBatch.Status.PREVIEW
        batch.save(
            update_fields=["total_rows", "error_count", "errors", "summary", "status"]
        )
        if parsed.errors:
            remove_staging(batch.id)
        return redirect("import_preview", batch_id=batch.id)

    return render(
        request,
        "study/imports/upload.html",
        {
            "batches": _recent_batches(request),
            "max_upload_mb": settings.IMPORT_MAX_UPLOAD_SIZE // (1024 * 1024),
            "max_rows": settings.IMPORT_MAX_ROWS,
            "max_errors": 200,
        },
    )


def preview(request, batch_id):
    batch = _get_batch(request, batch_id)
    if batch.status == ImportBatch.Status.PREVIEW:
        staging = staging_dir_for(batch.id)
        if not staging.exists():
            batch.status = ImportBatch.Status.FAILED
            batch.errors = [{"row": 0, "message": "暂存文件已过期或丢失，请重新上传。"}]
            batch.error_count = 1
            batch.save(update_fields=["status", "errors", "error_count"])
        else:
            try:
                find_source_file(staging)
            except ImportPackageError as exc:
                batch.status = ImportBatch.Status.FAILED
                batch.errors = [{"row": 0, "message": str(exc)}]
                batch.error_count = 1
                batch.save(update_fields=["status", "errors", "error_count"])
    return render(
        request,
        "study/imports/preview.html",
        {
            "batch": batch,
            "can_confirm": batch.status == ImportBatch.Status.PREVIEW and batch.error_count == 0,
        },
    )


@require_POST
def confirm(request, batch_id):
    try:
        with transaction.atomic():
            batch = get_object_or_404(
                ImportBatch.objects.select_for_update(),
                pk=batch_id,
                user=request.user,
            )
            if batch.status != ImportBatch.Status.PREVIEW:
                messages.error(request, "这个导入批次不能再确认。")
                return redirect("import_preview", batch_id=batch.id)
            staging = staging_dir_for(batch.id)
            if not staging.exists():
                batch.status = ImportBatch.Status.FAILED
                batch.errors = [{"row": 0, "message": "暂存文件已过期或丢失，请重新上传。"}]
                batch.error_count = 1
                batch.save(update_fields=["status", "errors", "error_count"])
                return redirect("import_preview", batch_id=batch.id)

            try:
                parsed = parse_import(staging)
            except ImportPackageError as exc:
                batch.status = ImportBatch.Status.FAILED
                batch.errors = [{"row": 0, "message": str(exc)}]
                batch.error_count = 1
                batch.save(update_fields=["status", "errors", "error_count"])
                remove_staging(batch.id)
                return redirect("import_preview", batch_id=batch.id)

            if parsed.errors:
                batch.status = ImportBatch.Status.FAILED
                batch.total_rows = parsed.total_rows
                batch.error_count = parsed.error_count
                batch.errors = parsed.errors
                batch.summary = parsed.summary
                batch.save(
                    update_fields=[
                        "status",
                        "total_rows",
                        "error_count",
                        "errors",
                        "summary",
                    ]
                )
                remove_staging(batch.id)
                return redirect("import_preview", batch_id=batch.id)

            imported_count = import_parsed(parsed)
            batch.status = ImportBatch.Status.IMPORTED
            batch.total_rows = parsed.total_rows
            batch.imported_count = imported_count
            batch.error_count = 0
            batch.errors = []
            batch.summary = parsed.summary
            batch.imported_at = timezone.now()
            batch.save()
    except Exception as exc:  # noqa: BLE001
        logger.exception("Import confirmation failed")
        failed = ImportBatch.objects.filter(pk=batch_id, user=request.user).first()
        if failed is not None:
            failed.status = ImportBatch.Status.FAILED
            failed.errors = [{"row": 0, "message": f"导入失败：{exc}"}]
            failed.error_count = 1
            failed.save(update_fields=["status", "errors", "error_count"])
        remove_staging(batch_id)
        messages.error(request, "导入失败，没有写入任何题目。")
        return redirect("import_preview", batch_id=batch_id)

    remove_staging(batch.id)
    messages.success(request, f"已导入 {batch.imported_count} 道题目。")
    return redirect("import_upload")


@require_POST
def cancel(request, batch_id):
    batch = _get_batch(request, batch_id)
    if batch.status == ImportBatch.Status.PREVIEW:
        batch.status = ImportBatch.Status.CANCELLED
        batch.save(update_fields=["status"])
        remove_staging(batch.id)
        messages.info(request, "已取消本次导入。")
    return redirect("import_upload")


def template_download(request):
    template_format = request.GET.get("format", "xlsx").lower()
    if template_format == "csv":
        content = build_template_csv()
        response = HttpResponse(content, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="shuati-import-template.csv"'
    else:
        content = build_template_xlsx()
        response = HttpResponse(
            content,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="shuati-import-template.xlsx"'
    response["Cache-Control"] = "no-store"
    return response
