from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from study.services.backups import BackupError, create_backup, list_backups


def settings_page(request):
    form = PasswordChangeForm(request.user)
    if request.method == "POST":
        form = PasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            form.save()
            update_session_auth_hash(request, form.user)
            messages.success(request, "访问密码已更新。")
            return redirect("settings")
    return render(
        request,
        "study/settings.html",
        {
            "form": form,
            "backups": list_backups(),
            "data_dir": settings.DATA_DIR,
            "backup_root": settings.BACKUP_ROOT,
        },
    )


@require_POST
def backup_download(request):
    try:
        backup_path = create_backup()
    except BackupError as exc:
        messages.error(request, str(exc))
        return redirect("settings")
    return FileResponse(
        backup_path.open("rb"),
        as_attachment=True,
        filename=backup_path.name,
        content_type="application/zip",
    )


def backup_file_download(request, name: str):
    if Path(name).name != name or not name.endswith(".zip"):
        raise Http404
    backup_root = settings.BACKUP_ROOT.resolve()
    candidate = (backup_root / name).resolve()
    if not candidate.is_relative_to(backup_root) or not candidate.is_file():
        raise Http404
    return FileResponse(
        candidate.open("rb"),
        as_attachment=True,
        filename=candidate.name,
        content_type="application/zip",
    )
