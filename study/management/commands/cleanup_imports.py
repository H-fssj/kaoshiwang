from __future__ import annotations

from django.core.management.base import BaseCommand

from study.models import ImportBatch
from study.services.imports import cleanup_stale_previews, remove_staging


class Command(BaseCommand):
    help = "清理过期的导入预览和已结束批次的暂存文件。"

    def handle(self, *args, **options):
        stale = cleanup_stale_previews()
        for batch in ImportBatch.objects.exclude(status=ImportBatch.Status.PREVIEW).only("id"):
            remove_staging(batch.id)
        self.stdout.write(self.style.SUCCESS(f"已清理 {stale} 个过期预览批次。"))
