from __future__ import annotations

import csv
import io
import zipfile
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from study.models import (
    Category,
    ImportBatch,
    Question,
    QuestionType,
)
from study.services.imports import HEADER_NAMES, cleanup_stale_previews
from study.tests.helpers import png_bytes

pytestmark = pytest.mark.django_db


def make_row(**values) -> list[str]:
    return [values.get(name, "") for name in HEADER_NAMES]


def xlsx_bytes(rows: list[list], headers: list[str] | None = None) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "题目"
    sheet.append(headers or HEADER_NAMES)
    for row in rows:
        sheet.append(row)
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def csv_bytes(rows: list[list], encoding: str = "utf-8-sig") -> bytes:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(HEADER_NAMES)
    for row in rows:
        writer.writerow(row)
    return output.getvalue().encode(encoding)


def zip_bytes(files: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


def upload(logged_client, *, name: str, content: bytes):
    return logged_client.post(
        reverse("import_upload"),
        {"file": SimpleUploadedFile(name, content)},
    )


def test_import_all_question_types_from_xlsx(logged_client):
    rows = [
        make_row(
            题型="单选题",
            题干="单选题题干",
            选项A="选项甲",
            选项B="选项乙",
            选项C="选项丙",
            答案="A",
            解析="单选解析",
            分类="Python 基础",
            标签="Python,基础",
        ),
        make_row(
            题型="多选题",
            题干="多选题题干",
            选项A="甲",
            选项B="乙",
            选项C="丙",
            答案="AB",
            分类="Python 基础",
        ),
        make_row(题型="判断题", 题干="判断题题干", 答案="对", 分类="Python 基础"),
        make_row(
            题型="填空题",
            题干="____ 和 ____",
            答案="北京|Beijing||上海",
            分类="地理",
        ),
        make_row(
            题型="简答题",
            题干="简答题题干",
            参考答案="简答参考答案",
            分析="不该出现的列",
            解析="简答解析",
            分类="Python 基础",
        ),
    ]
    response = upload(logged_client, name="questions.xlsx", content=xlsx_bytes(rows))
    assert response.status_code == 302
    preview = logged_client.get(response.url)
    assert preview.status_code == 200
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.PREVIEW
    assert batch.total_rows == 5
    assert batch.error_count == 0
    assert "校验通过" in preview.content.decode()

    confirm = logged_client.post(
        reverse("import_confirm", args=[batch.pk]),
        follow=True,
    )
    assert "已导入 5 道题目" in confirm.content.decode()
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.IMPORTED
    assert batch.imported_count == 5
    assert Question.objects.count() == 5
    assert Category.objects.filter(name="Python 基础").exists()
    assert Category.objects.filter(name="地理").exists()

    single = Question.objects.get(stem="单选题题干")
    assert single.type == QuestionType.SINGLE
    assert single.category.name == "Python 基础"
    assert set(single.tags.values_list("name", flat=True)) == {"Python", "基础"}
    assert single.explanation == "单选解析"
    assert list(single.options.values_list("label", flat=True)) == ["A", "B", "C"]
    assert list(single.options.filter(is_correct=True).values_list("label", flat=True)) == ["A"]

    multiple = Question.objects.get(stem="多选题题干")
    assert multiple.type == QuestionType.MULTIPLE
    assert list(multiple.options.filter(is_correct=True).values_list("label", flat=True)) == ["A", "B"]

    true_false = Question.objects.get(stem="判断题题干")
    assert true_false.tf_answer == "T"

    fill = Question.objects.get(stem="____ 和 ____")
    blanks = list(fill.blanks.values_list("answers", flat=True))
    assert blanks == ["北京|Beijing", "上海"]
    assert fill.category.name == "地理"

    short = Question.objects.get(stem="简答题题干")
    assert short.reference_answer == "简答参考答案"
    assert short.explanation == "简答解析"


def test_import_with_image_zip(logged_client, settings):
    rows = [
        make_row(
            题型="单选题",
            题干="图中是什么？\n\n![图](images/figure.png)",
            选项A="圆",
            选项B="方",
            答案="A",
            分类="图像题",
        )
    ]
    package = zip_bytes(
        {
            "questions.xlsx": xlsx_bytes(rows),
            "images/figure.png": png_bytes(),
        }
    )
    upload(logged_client, name="package.zip", content=package)
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.PREVIEW
    assert batch.error_count == 0
    assert batch.summary["image_count"] == 1

    logged_client.post(reverse("import_confirm", args=[batch.pk]), follow=True)
    question = Question.objects.get(stem__startswith="图中是什么")
    assert "/media/questions/" in question.stem
    assert "images/figure.png" not in question.stem
    media_filename = question.stem.split("/media/")[1].split(")")[0]
    assert (settings.MEDIA_ROOT / media_filename).is_file()


def test_import_error_prevents_partial_import(logged_client):
    rows = [
        make_row(
            题型="单选题",
            题干="有效题目",
            选项A="甲",
            选项B="乙",
            答案="A",
        ),
        make_row(
            题型="多选题",
            题干="错误题目",
            选项A="甲",
            选项B="乙",
            选项C="丙",
            答案="A",
        ),
        make_row(题型="简答题", 题干="缺少参考答案", 参考答案="", 分类=""),
    ]
    response = upload(logged_client, name="questions.xlsx", content=xlsx_bytes(rows))
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.FAILED
    assert batch.error_count >= 2
    preview = logged_client.get(response.url)
    assert preview.status_code == 200
    content = preview.content.decode()
    assert "校验未通过" in content
    assert "多选题至少需要两个正确选项" in content
    assert "简答题必须在“参考答案”列填写参考答案" in content
    assert Question.objects.count() == 0

    logged_client.post(reverse("import_confirm", args=[batch.pk]))
    assert Question.objects.count() == 0


def test_import_missing_image_is_rejected(logged_client):
    rows = [
        make_row(
            题型="单选题",
            题干="![图](images/missing.png)",
            选项A="甲",
            选项B="乙",
            答案="A",
        )
    ]
    response = upload(logged_client, name="questions.xlsx", content=xlsx_bytes(rows))
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.FAILED
    assert "找不到引用的图片文件" in batch.errors[0]["message"]
    assert Question.objects.count() == 0
    content = logged_client.get(response.url).content.decode()
    assert "找不到引用的图片文件" in content


def test_import_csv_utf8_and_gb18030(logged_client):
    rows = [
        make_row(题型="判断题", 题干="CSV 判断题", 答案="错", 分类="CSV 分类"),
    ]
    upload(
        logged_client,
        name="questions.csv",
        content=csv_bytes(rows),
    )
    batch = ImportBatch.objects.order_by("-created_at").first()
    assert batch.status == ImportBatch.Status.PREVIEW
    logged_client.post(reverse("import_confirm", args=[batch.pk]), follow=True)
    assert Question.objects.filter(stem="CSV 判断题", tf_answer="F").exists()

    rows2 = [make_row(题型="判断题", 题干="GBK 判断题", 答案="对", 分类="CSV 分类")]
    upload(logged_client, name="questions-gbk.csv", content=csv_bytes(rows2, encoding="gb18030"))
    batch2 = ImportBatch.objects.order_by("-created_at").first()
    assert batch2.status == ImportBatch.Status.PREVIEW


def test_import_csv_zip_with_image(logged_client):
    rows = [
        make_row(
            题型="简答题",
            题干="看图回答\n![图](images/figure.png)",
            参考答案="参考答案",
            分类="图像题",
        )
    ]
    package = zip_bytes(
        {
            "questions.csv": csv_bytes(rows),
            "images/figure.png": png_bytes(),
        }
    )
    upload(logged_client, name="package.zip", content=package)
    batch = ImportBatch.objects.order_by("-created_at").first()
    assert batch.status == ImportBatch.Status.PREVIEW
    assert batch.summary["image_count"] == 1
    logged_client.post(reverse("import_confirm", args=[batch.pk]), follow=True)
    assert Question.objects.filter(stem__contains="/media/questions/").exists()


def test_import_rejects_unsupported_file_and_xls(logged_client):
    response = upload(logged_client, name="questions.xls", content=b"not an xls")
    batch = ImportBatch.objects.order_by("-created_at").first()
    assert batch.status == ImportBatch.Status.FAILED
    assert "不支持旧版 .xls" in batch.errors[0]["message"]
    assert logged_client.get(response.url).status_code == 200

    upload(logged_client, name="questions.txt", content=b"hello")
    batch = ImportBatch.objects.order_by("-created_at").first()
    assert batch.status == ImportBatch.Status.FAILED
    assert "只支持" in batch.errors[0]["message"]


def test_import_template_downloads_and_has_headers(logged_client):
    xlsx_response = logged_client.get(reverse("import_template"))
    assert xlsx_response.status_code == 200
    assert xlsx_response["Content-Type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    workbook = load_workbook(io.BytesIO(xlsx_response.content))
    assert workbook.worksheets[0].title == "题目"
    assert [cell.value for cell in workbook.worksheets[0][1]] == HEADER_NAMES
    assert "填写说明" in workbook.sheetnames
    assert "示例" in workbook.sheetnames

    csv_response = logged_client.get(reverse("import_template"), {"format": "csv"})
    assert csv_response.status_code == 200
    text = csv_response.content.decode("utf-8-sig")
    assert text.splitlines()[0] == ",".join(HEADER_NAMES)


def test_import_batch_cancel_cleans_staging(logged_client, settings):
    rows = [make_row(题型="判断题", 题干="待取消", 答案="对", 分类="分类")]
    upload(logged_client, name="questions.xlsx", content=xlsx_bytes(rows))
    batch = ImportBatch.objects.get()
    staging = settings.IMPORT_STAGING_ROOT / str(batch.pk)
    assert staging.exists()
    response = logged_client.post(
        reverse("import_cancel", args=[batch.pk]),
        follow=True,
    )
    assert response.status_code == 200
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.CANCELLED
    assert not staging.exists()
    assert Question.objects.count() == 0


def test_cleanup_stale_previews_cancels_expired_batches(owner, settings):
    batch = ImportBatch.objects.create(
        user=owner,
        filename="stale.zip",
        status=ImportBatch.Status.PREVIEW,
    )
    staging = settings.IMPORT_STAGING_ROOT / str(batch.pk)
    staging.mkdir(parents=True, exist_ok=True)
    (staging / "source.csv").write_text("old", encoding="utf-8")
    ImportBatch.objects.filter(pk=batch.pk).update(
        created_at=timezone.now() - timedelta(hours=settings.IMPORT_PREVIEW_TTL_HOURS + 1)
    )

    assert cleanup_stale_previews() == 1
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.CANCELLED
    assert not staging.exists()


def test_import_with_image_reference_requires_zip(logged_client):
    rows = [
        make_row(
            题型="单选题",
            题干="![图](images/figure.png)",
            选项A="甲",
            选项B="乙",
            答案="A",
        )
    ]
    upload(logged_client, name="questions.xlsx", content=xlsx_bytes(rows))
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.FAILED
    message = batch.errors[0]["message"]
    assert "图片" in message
    assert Question.objects.count() == 0


def test_import_rejects_zip_path_traversal(logged_client):
    rows = [make_row(题型="判断题", 题干="路径穿越", 答案="对", 分类="安全")]
    package = zip_bytes({"../evil.xlsx": xlsx_bytes(rows)})
    upload(logged_client, name="evil.zip", content=package)
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.FAILED
    assert "不安全的文件路径" in batch.errors[0]["message"]
    assert Question.objects.count() == 0


def test_import_rejects_unsafe_markdown_image_path(logged_client):
    rows = [
        make_row(
            题型="单选题",
            题干="![图](../outside.png)",
            选项A="甲",
            选项B="乙",
            答案="A",
        )
    ]
    upload(logged_client, name="questions.xlsx", content=xlsx_bytes(rows))
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.FAILED
    assert "图片路径无效或不安全" in batch.errors[0]["message"]
    assert Question.objects.count() == 0
