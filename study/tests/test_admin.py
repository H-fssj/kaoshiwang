from __future__ import annotations

import json
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from study.models import Paper, Question, QuestionType
from study.tests.helpers import make_question, png_bytes

pytestmark = pytest.mark.django_db


def test_question_admin_pages_load(logged_client, category):
    question = make_question(category=category)
    changelist = logged_client.get("/admin/study/question/")
    assert changelist.status_code == 200
    change = logged_client.get(f"/admin/study/question/{question.pk}/change/")
    assert change.status_code == 200
    assert "admin-markdown" in change.content.decode()
    add = logged_client.get("/admin/study/question/add/")
    assert add.status_code == 200
    paper_add = logged_client.get("/admin/study/paper/add/")
    assert paper_add.status_code == 200


def test_admin_can_upload_insert_image(logged_client, settings):
    response = logged_client.post(
        reverse("admin_upload_image"),
        {"image": SimpleUploadedFile("question.png", png_bytes(), content_type="image/png")},
    )
    assert response.status_code == 200
    payload = json.loads(response.content)
    assert payload["url"].startswith("/media/questions/")
    assert payload["markdown"].startswith("![图片](")
    assert "url" in payload
    path = Path(settings.MEDIA_ROOT) / payload["url"].removeprefix(settings.MEDIA_URL)
    assert path.is_file()


def test_non_staff_user_cannot_upload_image(client, db, settings):
    user_model = get_user_model()
    user = user_model.objects.create_user(username="reader", password="ReaderPass123!")
    client.force_login(user)
    response = client.post(
        reverse("admin_upload_image"),
        {"image": SimpleUploadedFile("question.png", png_bytes(), content_type="image/png")},
    )
    assert response.status_code == 403


def test_admin_rejects_invalid_image_upload(logged_client):
    response = logged_client.post(
        reverse("admin_upload_image"),
        {"image": SimpleUploadedFile("bad.png", b"not-image", content_type="image/png")},
    )
    assert response.status_code == 400
    assert "error" in json.loads(response.content)


def admin_question_data(category, *, question_type="single", options, blanks=None):
    data = {
        "type": question_type,
        "stem": "管理员创建的题目",
        "explanation": "",
        "reference_answer": "简答参考答案" if question_type == "short" else "",
        "tf_answer": "T" if question_type == "true_false" else "",
        "category": category.pk,
        "is_active": "on",
        "options-TOTAL_FORMS": str(len(options)),
        "options-INITIAL_FORMS": "0",
        "options-MIN_NUM_FORMS": "0",
        "options-MAX_NUM_FORMS": "1000",
        "blanks-TOTAL_FORMS": str(len(blanks or [])),
        "blanks-INITIAL_FORMS": "0",
        "blanks-MIN_NUM_FORMS": "0",
        "blanks-MAX_NUM_FORMS": "1000",
        "_save": "保存",
    }
    for index, option in enumerate(options):
        data[f"options-{index}-label"] = option["label"]
        data[f"options-{index}-text"] = option["text"]
        data[f"options-{index}-order"] = str(index + 1)
        if option.get("is_correct"):
            data[f"options-{index}-is_correct"] = "on"
    for index, blank in enumerate(blanks or []):
        data[f"blanks-{index}-order"] = str(index + 1)
        data[f"blanks-{index}-answers"] = blank
    return data


def test_admin_question_add_validates_options_and_saves(logged_client, category):
    response = logged_client.post(
        "/admin/study/question/add/",
        admin_question_data(
            category,
            options=[
                {"label": "A", "text": "甲", "is_correct": True},
                {"label": "B", "text": "乙"},
            ],
        ),
    )
    assert response.status_code == 302
    question = Question.objects.get(stem="管理员创建的题目")
    assert question.options.count() == 2
    assert question.options.filter(is_correct=True).count() == 1


def test_admin_question_add_rejects_incomplete_single_choice(logged_client, category):
    response = logged_client.post(
        "/admin/study/question/add/",
        admin_question_data(
            category,
            options=[{"label": "A", "text": "甲", "is_correct": True}],
        ),
    )
    assert response.status_code == 200
    assert "选择题至少需要设置 2 个选项" in response.content.decode()
    assert Question.objects.filter(stem="管理员创建的题目").count() == 0


def test_question_model_validation_for_short_and_true_false(category):
    with pytest.raises(ValidationError):
        Question(
            type=QuestionType.SHORT,
            stem="题目",
            category=category,
        ).full_clean()
    with pytest.raises(ValidationError):
        Question(
            type=QuestionType.TRUE_FALSE,
            stem="题目",
            category=category,
        ).full_clean()


def test_admin_can_create_paper_with_ordered_items(logged_client, category):
    first = make_question(category=category, stem="卷内第一题")
    second = make_question(category=category, stem="卷内第二题")
    response = logged_client.post(
        "/admin/study/paper/add/",
        {
            "title": "后台组卷测试",
            "description": "手动组卷",
            "duration_minutes": "25",
            "items-TOTAL_FORMS": "2",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-question": first.pk,
            "items-0-order": "1",
            "items-0-points": "2",
            "items-1-question": second.pk,
            "items-1-order": "2",
            "items-1-points": "3",
            "_save": "保存",
        },
    )
    assert response.status_code == 302
    paper = Paper.objects.get(title="后台组卷测试")
    items = list(paper.items.order_by("order"))
    assert [item.question_id for item in items] == [first.pk, second.pk]
    assert [item.points for item in items] == [2, 3]
    assert paper.duration_minutes == 25
