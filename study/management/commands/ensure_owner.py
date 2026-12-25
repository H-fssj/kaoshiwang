from __future__ import annotations

import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "创建或检查唯一的访问账号，并确保其拥有管理后台权限。"

    def add_arguments(self, parser):
        parser.add_argument("--username", default=None, help="访问账号用户名，默认取 APP_USERNAME")
        parser.add_argument("--password", default=None, help="访问密码，默认取 APP_PASSWORD")
        parser.add_argument(
            "--reset-password",
            action="store_true",
            help="使用提供的密码重置已有访问账号的密码",
        )

    def handle(self, *args, **options):
        username = (options["username"] or settings.ACCESS_USERNAME).strip() or "owner"
        password = options["password"] or os.environ.get("APP_PASSWORD", "")
        user_model = get_user_model()
        user = user_model.objects.filter(username=username).first()

        if user is None:
            if not password:
                raise CommandError(
                    "尚未创建访问账号，且没有提供密码。请在部署环境中设置 APP_PASSWORD 后重试。"
                )
            self._validate_password(password, username)
            user_model.objects.create_superuser(username=username, email="", password=password)
            self.stdout.write(self.style.SUCCESS(f"已创建访问账号：{username}"))
            return

        changed_fields = []
        if not user.is_active:
            user.is_active = True
            changed_fields.append("is_active")
        if not user.is_superuser:
            user.is_superuser = True
            changed_fields.append("is_superuser")
        if not user.is_staff:
            user.is_staff = True
            changed_fields.append("is_staff")
        if options["reset_password"]:
            if not password:
                raise CommandError("使用了 --reset-password，但没有提供新密码。")
            self._validate_password(password, username)
            user.set_password(password)
            changed_fields.append("password")

        if changed_fields:
            if "password" in changed_fields:
                user.save()
            else:
                user.save(update_fields=changed_fields)
            self.stdout.write(self.style.SUCCESS(f"访问账号已更新：{username}"))
        else:
            self.stdout.write(f"访问账号已就绪：{username}（未修改密码）")

    @staticmethod
    def _validate_password(password: str, username: str) -> None:
        if password.startswith("replace-with"):
            raise CommandError("请把 APP_PASSWORD 的占位值替换为自己的强密码。")
        try:
            validate_password(password, user=None)
        except ValidationError as exc:
            raise CommandError("访问密码不符合安全要求：" + "；".join(exc.messages)) from exc
