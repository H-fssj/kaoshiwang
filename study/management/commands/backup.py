from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from study.services.backups import BackupError, create_backup


class Command(BaseCommand):
    help = "创建包含 SQLite 数据库和全部图片的完整备份。"

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep",
            type=int,
            default=None,
            help="保留最近多少份备份（默认取 BACKUP_KEEP）。",
        )

    def handle(self, *args, **options):
        try:
            path = create_backup(keep=options["keep"])
        except BackupError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"备份已创建：{path}"))
        size_mb = path.stat().st_size / (1024 * 1024)
        self.stdout.write(f"大小：{size_mb:.2f} MB")
        self.stdout.write(f"时间：{timezone.localtime():%Y-%m-%d %H:%M:%S}")
