from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from study.services.backups import BackupError, restore_backup


class Command(BaseCommand):
    help = "从备份 zip 恢复数据库和图片。执行前请先停止网站服务。"

    def add_arguments(self, parser):
        parser.add_argument("backup", help="备份 zip 文件路径")
        parser.add_argument(
            "--yes",
            action="store_true",
            help="确认执行恢复；没有这个参数时只做校验并显示提示。",
        )
        parser.add_argument(
            "--no-safety",
            action="store_true",
            help="恢复前不自动备份当前数据（不推荐）。",
        )

    def handle(self, *args, **options):
        backup_path = Path(options["backup"])
        if not backup_path.is_file():
            raise CommandError(f"找不到备份文件：{backup_path}")
        if not options["yes"]:
            self.stdout.write("恢复会替换当前数据库和图片，且需要先停止网站服务。")
            self.stdout.write("请先停止服务，例如：docker compose stop app")
            self.stdout.write("然后重新执行本命令并加上 --yes。")
            self.stdout.write("建议先执行 python manage.py backup 创建一份当前数据的备份。")
            return

        self.stdout.write(self.style.WARNING("正在恢复，请确保网站服务已经停止。"))
        try:
            safety_path = restore_backup(
                backup_path,
                create_safety_copy=not options["no_safety"],
            )
        except BackupError as exc:
            raise CommandError(str(exc)) from exc

        if safety_path:
            self.stdout.write(self.style.SUCCESS(f"恢复前的安全备份：{safety_path}"))
        self.stdout.write(self.style.SUCCESS("恢复完成。"))
        self.stdout.write(
            "请重新启动服务；启动时会自动执行数据库迁移：docker compose up -d app"
        )
        self.stdout.write(f"完成时间：{timezone.localtime():%Y-%m-%d %H:%M:%S}")
