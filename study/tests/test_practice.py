from __future__ import annotations

from pathlib import Path

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from study.models import (
    Favorite,
    PracticeAttempt,
    PracticeSession,
    QuestionType,
    WrongBookEntry,
)
from study.tests.helpers import make_question, png_bytes, start_practice

pytestmark = pytest.mark.django_db


def test_start_practice_creates_ordered_session(logged_client, category):
    first = make_question(category=category, qtype=QuestionType.SINGLE, stem="第一题")
    second = make_question(category=category, qtype=QuestionType.FILL, stem="第二题")
    response = start_practice(
        logged_client,
        types=[QuestionType.SINGLE, QuestionType.FILL],
    )
    assert response.status_code == 302
    session = PracticeSession.objects.get()
    assert session.question_ids == [first.id, second.id]
    assert session.current_index == 0
    assert session.user.username == "owner"
    assert response.url == reverse("practice_run", args=[session.pk])


def test_start_practice_rejects_empty_filter(logged_client, category):
    make_question(category=category, qtype=QuestionType.SINGLE)
    response = start_practice(logged_client, types=[QuestionType.SHORT])
    assert response.status_code == 200
    assert "没有可练习的题目" in response.content.decode()
    assert PracticeSession.objects.count() == 0


def test_single_choice_flow_wrong_answer_enters_wrongbook(logged_client, category):
    question = make_question(category=category, qtype=QuestionType.SINGLE)
    start_practice(logged_client, types=[QuestionType.SINGLE])
    session = PracticeSession.objects.get()

    response = logged_client.post(
        reverse("practice_answer", args=[session.pk]),
        {"choice": "B"},
        follow=True,
    )
    assert response.status_code == 200
    attempt = PracticeAttempt.objects.get(session=session, question=question)
    assert attempt.is_correct is False
    assert WrongBookEntry.objects.filter(user__username="owner", question=question).exists()
    assert "回答错误" in response.content.decode()
    assert "已自动加入错题本" in response.content.decode()

    logged_client.post(reverse("practice_next", args=[session.pk]))
    session.refresh_from_db()
    assert session.is_complete is True
    assert session.completed_at is not None


def test_correct_answer_and_completion_summary(logged_client, category):
    make_question(category=category, qtype=QuestionType.TRUE_FALSE, tf_answer="T")
    start_practice(logged_client, types=[QuestionType.TRUE_FALSE])
    session = PracticeSession.objects.get()

    response = logged_client.post(
        reverse("practice_answer", args=[session.pk]),
        {"tf_value": "T"},
        follow=True,
    )
    assert "回答正确" in response.content.decode()
    attempt = PracticeAttempt.objects.get(session=session)
    assert attempt.is_correct is True
    assert WrongBookEntry.objects.count() == 0

    response = logged_client.post(
        reverse("practice_next", args=[session.pk]),
        follow=True,
    )
    assert "本轮练习小结" in response.content.decode()
    assert "正确率" in response.content.decode()


def test_multiple_choice_partial_selection_is_wrong(logged_client, category):
    question = make_question(category=category, qtype=QuestionType.MULTIPLE)
    start_practice(logged_client, types=[QuestionType.MULTIPLE])
    session = PracticeSession.objects.get()
    response = logged_client.post(
        reverse("practice_answer", args=[session.pk]),
        {"choices": ["A"]},
        follow=True,
    )
    assert response.status_code == 200
    attempt = PracticeAttempt.objects.get(session=session, question=question)
    assert attempt.is_correct is False
    assert WrongBookEntry.objects.filter(question=question).exists()


def test_short_answer_upload_pending_and_self_assess(logged_client, category):
    question = make_question(
        category=category,
        qtype=QuestionType.SHORT,
        reference_answer="独特参考答案",
        explanation="独特解析",
    )
    start_practice(logged_client, types=[QuestionType.SHORT])
    session = PracticeSession.objects.get()

    response = logged_client.post(
        reverse("practice_answer", args=[session.pk]),
        {
            "answer_text": "我的作答",
            "images": [SimpleUploadedFile("answer.png", png_bytes(), content_type="image/png")],
        },
        follow=True,
    )
    attempt = PracticeAttempt.objects.get(session=session, question=question)
    assert attempt.is_correct is None
    assert attempt.response["text"] == "我的作答"
    assert len(attempt.response["images"]) == 1
    image_url = attempt.response["images"][0]
    image_path = Path(settings.MEDIA_ROOT) / image_url.removeprefix(settings.MEDIA_URL)
    assert image_path.is_file()
    page = response.content.decode()
    assert "对照参考答案自评" in page
    assert "独特参考答案" in page
    assert "独特解析" not in page
    assert logged_client.get(image_url).status_code == 200

    response = logged_client.post(
        reverse("practice_self_assess", args=[session.pk]),
        {"result": "0"},
        follow=True,
    )
    attempt.refresh_from_db()
    assert attempt.is_correct is False
    assert WrongBookEntry.objects.filter(question=question).exists()
    assert "自评：答错了" in response.content.decode()

    response = logged_client.post(
        reverse("practice_next", args=[session.pk]),
        follow=True,
    )
    assert "本轮练习小结" in response.content.decode()


def test_short_answer_self_assess_correct_does_not_enter_wrongbook(logged_client, category):
    question = make_question(category=category, qtype=QuestionType.SHORT)
    start_practice(logged_client, types=[QuestionType.SHORT])
    session = PracticeSession.objects.get()
    logged_client.post(
        reverse("practice_answer", args=[session.pk]),
        {"answer_text": "我的作答"},
    )
    attempt = PracticeAttempt.objects.get(session=session, question=question)
    assert attempt.is_correct is None
    logged_client.post(
        reverse("practice_self_assess", args=[session.pk]),
        {"result": "1"},
        follow=True,
    )
    attempt.refresh_from_db()
    assert attempt.is_correct is True
    assert WrongBookEntry.objects.count() == 0


def test_empty_short_answer_is_rejected(logged_client, category):
    make_question(category=category, qtype=QuestionType.SHORT)
    start_practice(logged_client, types=[QuestionType.SHORT])
    session = PracticeSession.objects.get()
    response = logged_client.post(
        reverse("practice_answer", args=[session.pk]),
        {"answer_text": "", "images": []},
        follow=True,
    )
    assert "请填写文字或上传至少一张图片" in response.content.decode()
    assert PracticeAttempt.objects.count() == 0


def test_short_answer_image_limit(logged_client, category, settings):
    settings.MAX_ANSWER_IMAGES = 1
    make_question(category=category, qtype=QuestionType.SHORT)
    start_practice(logged_client, types=[QuestionType.SHORT])
    session = PracticeSession.objects.get()
    response = logged_client.post(
        reverse("practice_answer", args=[session.pk]),
        {
            "answer_text": "两张图",
            "images": [
                SimpleUploadedFile("one.png", png_bytes(), content_type="image/png"),
                SimpleUploadedFile("two.png", png_bytes(), content_type="image/png"),
            ],
        },
        follow=True,
    )
    assert "最多上传 1 张图片" in response.content.decode()
    assert PracticeAttempt.objects.count() == 0


def test_skip_advances_without_attempt(logged_client, category):
    make_question(category=category, qtype=QuestionType.SINGLE, stem="第一题")
    make_question(category=category, qtype=QuestionType.SINGLE, stem="第二题")
    start_practice(logged_client, types=[QuestionType.SINGLE])
    session = PracticeSession.objects.get()
    response = logged_client.post(reverse("practice_skip", args=[session.pk]), follow=True)
    assert response.status_code == 200
    session.refresh_from_db()
    assert session.current_index == 1
    assert PracticeAttempt.objects.count() == 0
    assert "第 2 / 2 题" in response.content.decode()


def test_toggle_favorite_uses_htmx_partial(logged_client, owner, category):
    question = make_question(category=category)
    url = reverse("toggle_favorite", args=[question.pk])
    response = logged_client.post(url, {"next": "/practice/"}, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert Favorite.objects.filter(user=owner, question=question).exists()
    assert "已收藏" in response.content.decode()
    response = logged_client.post(url, {"next": "/practice/"}, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert not Favorite.objects.filter(user=owner, question=question).exists()
    assert "收藏" in response.content.decode()


def test_practice_sources_filter_wrongbook_and_favorites(logged_client, owner, category):
    wrong_question = make_question(category=category, stem="错题")
    favorite_question = make_question(category=category, stem="收藏题")
    other_question = make_question(category=category, stem="其他题")
    WrongBookEntry.objects.create(user=owner, question=wrong_question)
    Favorite.objects.create(user=owner, question=favorite_question)

    start_practice(logged_client, source="wrongbook")
    session = PracticeSession.objects.order_by("-id").first()
    assert session.question_ids == [wrong_question.id]

    start_practice(logged_client, source="favorites")
    session = PracticeSession.objects.order_by("-id").first()
    assert session.question_ids == [favorite_question.id]
    assert other_question.id not in session.question_ids


def test_practice_filters_tags_and_inactive(logged_client, category):
    tag = "重点"
    tagged = make_question(category=category, stem="带标签题目", tags=[tag])
    make_question(category=category, stem="普通题目")
    make_question(category=category, stem="停用题目", is_active=False)
    from study.models import Tag

    tag_id = Tag.objects.get(name=tag).id
    start_practice(logged_client, tags=[tag_id])
    session = PracticeSession.objects.get()
    assert session.question_ids == [tagged.id]


def test_practice_limit_and_random_mode(logged_client, category):
    make_question(category=category, stem="一")
    make_question(category=category, stem="二")
    make_question(category=category, stem="三")
    start_practice(logged_client, mode="random", limit=2)
    session = PracticeSession.objects.get()
    assert len(session.question_ids) == 2
    assert session.mode == "random"
