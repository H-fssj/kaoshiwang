from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.db import connections
from django.utils import timezone


class BackupError(ValueError):
    """Raised when a backup cannot be created or restored."""


def _configured_database_path() -> Path:
    name = settings.DATABASES["default"]["NAME"]
    if str(name) == ":memory:":
        raise BackupError("当前数据库不是 SQLite 文件。")
    return Path(name)


def _database_path() -> Path:
    path = _configured_database_path()
    if not path.exists():
        raise BackupError("当前数据库不是可备份的 SQLite 文件。")
    return path


def _unique_backup_path() -> Path:
    now = timezone.localtime()
    base = f"backup-{now:%Y%m%d-%H%M%S}-{now.microsecond:06d}"
    candidate = settings.BACKUP_ROOT / f"{base}.zip"
    counter = 1
    while candidate.exists():
        candidate = settings.BACKUP_ROOT / f"{base}-{counter}.zip"
        counter += 1
    return candidate


def prune_backups(keep: int | None = None) -> int:
    keep = settings.BACKUP_KEEP if keep is None else keep
    keep = max(1, int(keep))
    backups = sorted(
        settings.BACKUP_ROOT.glob("backup-*.zip"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    removed = 0
    for path in backups[keep:]:
        try:
            path.unlink()
            removed += 1
        except OSError:
            continue
    return removed


def create_backup(*, keep: int | None = None) -> Path:
    """Create a zip containing a consistent SQLite snapshot and the media tree."""
    db_path = _database_path()
    settings.BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    destination = _unique_backup_path()

    try:
        with tempfile.TemporaryDirectory(prefix="shuati-backup-") as temp_dir:
            snapshot_path = Path(temp_dir) / "db.sqlite3"
            source = sqlite3.connect(str(db_path), timeout=30)
            target = sqlite3.connect(str(snapshot_path))
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()

            manifest = {
                "format": 1,
                "app_version": settings.APP_VERSION,
                "created_at": timezone.now().isoformat(),
                "contains": ["db.sqlite3", "media/"],
            }
            with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.write(snapshot_path, arcname="db.sqlite3")
                media_root = settings.MEDIA_ROOT
                if media_root.exists():
                    for directory, _dirnames, filenames in os.walk(media_root):
                        for filename in filenames:
                            file_path = Path(directory) / filename
                            if file_path.is_symlink() or not file_path.is_file():
                                continue
                            relative = file_path.relative_to(media_root)
                            archive.write(
                                file_path,
                                arcname=f"media/{relative.as_posix()}",
                            )
                archive.writestr(
                    "manifest.json",
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                )
    except Exception as exc:
        destination.unlink(missing_ok=True)
        if isinstance(exc, BackupError):
            raise
        raise BackupError("创建备份失败，请检查数据目录权限和磁盘空间。") from exc

    prune_backups(keep=keep)
    return destination


def list_backups() -> list[dict]:
    if not settings.BACKUP_ROOT.exists():
        return []
    items = []
    for path in settings.BACKUP_ROOT.glob("backup-*.zip"):
        try:
            stat = path.stat()
        except OSError:
            continue
        items.append(
            {
                "name": path.name,
                "size_mb": round(stat.st_size / (1024 * 1024), 2),
                "modified_at": timezone.localtime(
                    datetime.fromtimestamp(stat.st_mtime, tz=timezone.get_current_timezone())
                ),
            }
        )
    items.sort(key=lambda item: item["modified_at"], reverse=True)
    return items


def _extract_restore_package(backup_path: Path, destination: Path) -> None:
    with zipfile.ZipFile(backup_path) as archive:
        infos = archive.infolist()
        if len(infos) > 100_000:
            raise BackupError("备份文件包含过多文件。")
        for info in infos:
            if info.is_dir():
                continue
            if info.flag_bits & 0x1:
                raise BackupError("备份文件包含加密内容，无法恢复。")
            raw_name = info.filename.replace("\\", "/")
            parts = [part for part in raw_name.split("/") if part not in {"", "."}]
            if not parts or any(part == ".." or ":" in part for part in parts):
                raise BackupError("备份文件包含不安全的路径。")
            if parts[0] not in {"db.sqlite3", "manifest.json", "media"}:
                continue
            target = destination.joinpath(*parts).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise BackupError("备份文件包含不安全的路径。")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target.open("wb") as target_file:
                shutil.copyfileobj(source, target_file)


def _validate_restore_database(database_path: Path) -> None:
    if not database_path.is_file():
        raise BackupError("备份文件缺少 db.sqlite3。")
    try:
        connection = sqlite3.connect(str(database_path))
        try:
            result = connection.execute("PRAGMA integrity_check").fetchone()
            if not result or str(result[0]).lower() != "ok":
                raise BackupError("备份中的数据库未通过完整性检查。")
            table = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='django_migrations'"
            ).fetchone()
            if table is None:
                raise BackupError("备份中的数据库不是本站的 SQLite 数据库。")
        finally:
            connection.close()
    except sqlite3.DatabaseError as exc:
        raise BackupError("备份中的 db.sqlite3 不是有效的 SQLite 数据库。") from exc


def _move_if_exists(source: Path, target: Path) -> None:
    if source.exists():
        source.replace(target)


def _remove_path(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists():
        path.unlink(missing_ok=True)


def restore_backup(backup_path: Path, *, create_safety_copy: bool = True) -> Path | None:
    """Replace the current database and media tree from a backup zip.

    The website should be stopped while this runs. A safety backup of the
    current data is created by default before anything is replaced.
    """
    backup_path = Path(backup_path)
    if not backup_path.is_file():
        raise BackupError("找不到备份文件。")
    if backup_path.suffix.lower() != ".zip":
        raise BackupError("备份文件必须是 zip 格式。")

    with tempfile.TemporaryDirectory(prefix="shuati-restore-") as temp_dir:
        temporary = Path(temp_dir)
        try:
            _extract_restore_package(backup_path, temporary)
        except zipfile.BadZipFile as exc:
            raise BackupError("备份文件不是有效的 zip 文件。") from exc

        manifest_path = temporary / "manifest.json"
        if not manifest_path.is_file():
            raise BackupError("备份文件缺少 manifest.json。")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise BackupError("备份文件的 manifest.json 无法读取。") from exc
        if manifest.get("format") != 1:
            raise BackupError("不支持的备份格式版本。")

        restored_db = temporary / "db.sqlite3"
        _validate_restore_database(restored_db)

        safety_path: Path | None = None
        current_database = _configured_database_path()
        if create_safety_copy and current_database.exists():
            safety_path = create_backup()

        database_path = current_database
        database_path.parent.mkdir(parents=True, exist_ok=True)
        media_root = settings.MEDIA_ROOT
        media_root.parent.mkdir(parents=True, exist_ok=True)
        stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S-%f")
        old_db = database_path.with_name(f"{database_path.name}.restore-old-{stamp}")
        old_media = media_root.with_name(f"{media_root.name}.restore-old-{stamp}")
        old_sidecars: list[tuple[Path, Path]] = []

        connections.close_all()
        try:
            for suffix in ("", "-wal", "-shm"):
                source_sidecar = Path(f"{database_path}{suffix}")
                target_sidecar = Path(f"{old_db}{suffix}")
                if source_sidecar.exists():
                    source_sidecar.replace(target_sidecar)
                    old_sidecars.append((target_sidecar, source_sidecar))

            if media_root.exists():
                media_root.replace(old_media)
            media_root.mkdir(parents=True, exist_ok=True)
            extracted_media = temporary / "media"
            if extracted_media.exists():
                shutil.copytree(extracted_media, media_root, dirs_exist_ok=True)
            shutil.copy2(restored_db, database_path)
        except Exception as exc:
            # Try to put the old data back before surfacing the error.
            try:
                _remove_path(media_root)
                if old_media.exists():
                    old_media.replace(media_root)
                _remove_path(database_path)
                for backup_sidecar, original_sidecar in old_sidecars:
                    if backup_sidecar.exists():
                        backup_sidecar.replace(original_sidecar)
            except OSError:
                pass
            raise BackupError("恢复失败，旧数据可能已部分恢复；请使用安全备份重试。") from exc

        for backup_sidecar, _original in old_sidecars:
            _remove_path(backup_sidecar)
        _remove_path(old_db)
        _remove_path(old_media)
        return safety_path
