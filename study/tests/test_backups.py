from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from study.services import backups as backup_service
from study.services.backups import (
    BackupError,
    create_backup,
    list_backups,
    prune_backups,
    restore_backup,
)


def make_fake_database(path: Path, value: str = "original") -> None:
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS django_migrations (id INTEGER PRIMARY KEY, app TEXT, name TEXT, applied TEXT)"
    )
    connection.execute("CREATE TABLE IF NOT EXISTS sample (value TEXT)")
    connection.execute("DELETE FROM sample")
    connection.execute("INSERT INTO sample (value) VALUES (?)", (value,))
    connection.commit()
    connection.close()


def test_backup_zip_contains_database_media_and_manifest(settings, tmp_path, monkeypatch):
    settings.BACKUP_ROOT = tmp_path / "backups"
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.MEDIA_ROOT.mkdir()
    (settings.MEDIA_ROOT / "images").mkdir()
    (settings.MEDIA_ROOT / "images" / "figure.txt").write_text("media", encoding="utf-8")

    fake_db = tmp_path / "db.sqlite3"
    make_fake_database(fake_db)
    monkeypatch.setitem(settings.DATABASES["default"], "NAME", str(fake_db))

    backup_path = create_backup()
    assert backup_path.is_file()
    assert backup_path.name.startswith("backup-")
    with zipfile.ZipFile(backup_path) as archive:
        names = set(archive.namelist())
        assert "manifest.json" in names
        assert "db.sqlite3" in names
        assert "media/images/figure.txt" in names
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        assert manifest["format"] == 1

        extracted_db = tmp_path / "extracted.sqlite3"
        extracted_db.write_bytes(archive.read("db.sqlite3"))
        connection = sqlite3.connect(extracted_db)
        assert connection.execute("SELECT value FROM sample").fetchone()[0] == "original"
        connection.close()

    assert len(list_backups()) == 1


def test_prune_keeps_requested_number(settings, tmp_path, monkeypatch):
    settings.BACKUP_ROOT = tmp_path / "backups"
    fake_db = tmp_path / "db.sqlite3"
    make_fake_database(fake_db)
    monkeypatch.setitem(settings.DATABASES["default"], "NAME", str(fake_db))

    for _ in range(3):
        create_backup()
    assert len(list_backups()) == 3
    prune_backups(keep=2)
    assert len(list_backups()) == 2


def test_restore_replaces_database_and_media(settings, tmp_path, monkeypatch):
    settings.BACKUP_ROOT = tmp_path / "backups"
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.MEDIA_ROOT.mkdir()
    (settings.MEDIA_ROOT / "old.txt").write_text("old-media", encoding="utf-8")

    fake_db = tmp_path / "db.sqlite3"
    make_fake_database(fake_db, value="from-backup")
    monkeypatch.setitem(settings.DATABASES["default"], "NAME", str(fake_db))
    backup_path = create_backup()

    make_fake_database(fake_db, value="current")
    (settings.MEDIA_ROOT / "new.txt").write_text("new-media", encoding="utf-8")

    class DummyConnections:
        @staticmethod
        def close_all():
            return None

    monkeypatch.setattr(backup_service, "connections", DummyConnections())
    safety_path = restore_backup(backup_path)

    assert safety_path is not None and safety_path.is_file()
    connection = sqlite3.connect(fake_db)
    assert connection.execute("SELECT value FROM sample").fetchone()[0] == "from-backup"
    connection.close()
    assert (settings.MEDIA_ROOT / "old.txt").read_text(encoding="utf-8") == "old-media"
    assert not (settings.MEDIA_ROOT / "new.txt").exists()


def test_restore_rejects_missing_manifest(tmp_path):
    bad_backup = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_backup, "w") as archive:
        archive.writestr("db.sqlite3", b"not-sqlite")
    with pytest.raises(BackupError, match="manifest"):
        restore_backup(bad_backup, create_safety_copy=False)


def test_restore_requires_valid_sqlite_database(tmp_path):
    backup_path = tmp_path / "bad.zip"
    with zipfile.ZipFile(backup_path, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"format": 1}))
        archive.writestr("db.sqlite3", b"not-sqlite")
    with pytest.raises(BackupError):
        restore_backup(backup_path, create_safety_copy=False)
