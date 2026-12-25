from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from study.models import ExamSession, Paper, QuestionType, WrongBookEntry
from study.tests.helpers import make_paper, make_question, png_bytes

pytestmark = pytest.mark.django_db


def start_exam(client, paper):
    return client.post(reverse("exam_start", args=[paper.pk]))


def question_url(session, order: int) -> str:
    return reverse("exam_question", args=[session.pk, order])


def answer_url(session, order: int) -> str:
    return reverse("exam_answer", args=[session.pk, order])


def test_start_exam_creates_snapshot_and_blocks_answers_leaking(logged_client, category):
    question = make_question(
        category=category,
        qtype=QuestionType.SINGLE,
        stem="考试题干",
        explanation="隐藏解析 XYZ",
        options=[("A", "选项甲", True), ("B", "选项乙", False)],
    )
    paper = make_paper(items=[(question, 3)])
    response = start_exam(logged_client, paper)
    assert response.status_code == 302
    session = ExamSession.objects.get()
    assert session.title == "模拟测试"
    assert session.total_points == 3
    assert session.current_order == 1
    assert session.items.count() == 1
    item = session.items.get()
    assert item.points == 3
    assert item.question == question

    page = logged_client.get(question_url(session, 1))
    content = page.content.decode()
    assert "考试题干" in content
    assert "隐藏解析 XYZ" not in content
    assert "正确答案" not in content
    assert "作答解析" not in content


def test_start_exam_resumes_active_session(logged_client, category):
    question = make_question(category=category)
    paper = make_paper(items=[(question, 1)])
    first = start_exam(logged_client, paper)
    second = start_exam(logged_client, paper)
    assert first.status_code == 302
    assert second.status_code == 302
    assert ExamSession.objects.count() == 1
    assert first.url == second.url


def test_start_exam_rejects_empty_paper(logged_client):
    paper = Paper.objects.create(title="空试卷", duration_minutes=20)
    response = start_exam(logged_client, paper)
    assert response.status_code == 302
    assert ExamSession.objects.count() == 0
    followed = logged_client.get(reverse("exam_list"))
    assert followed.status_code == 200


def test_exam_navigation_save_and_submit(logged_client, owner, category):
    single = make_question(
        category=category,
        qtype=QuestionType.SINGLE,
        stem="第一题",
        options=[("A", "甲", True), ("B", "乙", False)],
    )
    multiple = make_question(
        category=category,
        qtype=QuestionType.MULTIPLE,
        stem="第二题",
        options=[("A", "甲", True), ("B", "乙", True), ("C", "丙", False)],
    )
    short = make_question(
        category=category,
        qtype=QuestionType.SHORT,
        stem="第三题",
        reference_answer="隐藏参考答案 XYZ",
        explanation="简答题解析",
    )
    paper = make_paper(
        items=[(single, 2), (multiple, 3), (short, 5)],
        title="综合模拟",
        duration_minutes=25,
    )
    start_exam(logged_client, paper)
    session = ExamSession.objects.get()
    assert session.total_points == 10

    response = logged_client.post(
        answer_url(session, 1),
        {"choice": "A", "act": "next"},
    )
    assert response.status_code == 302
    assert response.url == question_url(session, 2)
    item1 = session.items.get(order=1)
    assert item1.response == {"choice": "A"}
    assert item1.is_correct is None

    page = logged_client.get(question_url(session, 2))
    assert page.status_code == 200
    assert "已答 1 题" in page.content.decode()

    response = logged_client.post(
        answer_url(session, 2),
        {"choices": ["A", "B"], "act": "next"},
    )
    assert response.url == question_url(session, 3)

    response = logged_client.post(
        answer_url(session, 3),
        {
            "answer_text": "我的简答",
            "images": [SimpleUploadedFile("exam.png", png_bytes(), content_type="image/png")],
            "act": "submit",
        },
        follow=True,
    )
    assert response.status_code == 200
    assert "考试结果" in response.content.decode()
    assert "隐藏参考答案 XYZ" in response.content.decode()
    assert "简答题解析" in response.content.decode()
    session.refresh_from_db()
    assert session.is_submitted is True
    assert session.submitted_at is not None
    assert session.timed_out is False

    items = list(session.items.order_by("order"))
    assert items[0].is_correct is True
    assert items[1].is_correct is True
    assert items[2].is_correct is None
    assert items[2].response["text"] == "我的简答"
    assert len(items[2].response["images"]) == 1
    assert session.earned_points == 5
    assert session.pending_self_assessment_count == 1
    assert WrongBookEntry.objects.count() == 0


def test_exam_wrong_answers_enter_wrongbook(logged_client, category):
    single = make_question(
        category=category,
        qtype=QuestionType.SINGLE,
        options=[("A", "甲", True), ("B", "乙", False)],
    )
    short = make_question(category=category, qtype=QuestionType.SHORT)
    paper = make_paper(items=[(single, 4), (short, 2)])
    start_exam(logged_client, paper)
    session = ExamSession.objects.get()

    logged_client.post(
        answer_url(session, 1),
        {"choice": "B", "act": "next"},
    )
    logged_client.post(
        answer_url(session, 2),
        {"answer_text": "我的回答", "act": "submit"},
    )
    session.refresh_from_db()
    item = session.items.get(order=1)
    assert item.is_correct is False
    assert WrongBookEntry.objects.filter(question=single).exists()
    assert session.items.get(order=2).is_correct is None
    assert session.earned_points == 0


def test_exam_short_answer_self_assessment_updates_score(logged_client, owner, category):
    short = make_question(category=category, qtype=QuestionType.SHORT)
    paper = make_paper(items=[(short, 6)])
    start_exam(logged_client, paper)
    session = ExamSession.objects.get()
    logged_client.post(
        answer_url(session, 1),
        {"answer_text": "我的回答", "act": "submit"},
    )
    session.refresh_from_db()
    item = session.items.get()
    assert item.is_correct is None
    assert session.earned_points == 0

    page = logged_client.get(reverse("exam_result", args=[session.pk]))
    assert "待自评" in page.content.decode()
    response = logged_client.post(
        reverse("exam_item_assess", args=[session.pk, item.pk]),
        {"result": "1"},
        follow=True,
    )
    assert response.status_code == 200
    item.refresh_from_db()
    assert item.is_correct is True
    assert item.self_assessed_at is not None
    assert ExamSession.objects.get(pk=session.pk).earned_points == 6
    assert WrongBookEntry.objects.count() == 0

    # Changing a previously correct self-assessment to wrong adds it to the
    # wrong book, which is useful when the user notices a mistake later.
    logged_client.post(
        reverse("exam_item_assess", args=[session.pk, item.pk]),
        {"result": "0"},
    )
    item.refresh_from_db()
    assert item.is_correct is False
    assert WrongBookEntry.objects.filter(question=short).exists()


def test_exam_times_out_and_finalizes_after_grace(logged_client, category, settings):
    question = make_question(category=category)
    paper = make_paper(items=[(question, 2)])
    start_exam(logged_client, paper)
    session = ExamSession.objects.get()
    session.deadline_at = timezone.now() - timedelta(seconds=settings.EXAM_GRACE_SECONDS + 10)
    session.save(update_fields=["deadline_at"])

    result = logged_client.get(reverse("exam_result", args=[session.pk]))
    assert result.status_code == 200
    session.refresh_from_db()
    assert session.is_submitted is True
    assert session.timed_out is True
    item = session.items.get()
    assert item.is_correct is False
    assert WrongBookEntry.objects.filter(question=question).exists()


def test_exam_answer_after_deadline_is_rejected_and_finalized(logged_client, category, settings):
    question = make_question(category=category)
    paper = make_paper(items=[(question, 2)])
    start_exam(logged_client, paper)
    session = ExamSession.objects.get()
    session.deadline_at = timezone.now() - timedelta(seconds=settings.EXAM_GRACE_SECONDS + 10)
    session.save(update_fields=["deadline_at"])

    response = logged_client.post(
        answer_url(session, 1),
        {"choice": "A", "act": "next"},
    )
    assert response.status_code == 302
    assert response.url == reverse("exam_result", args=[session.pk])
    session.refresh_from_db()
    assert session.is_submitted is True
    assert session.items.get().is_correct is False


def test_exam_timeout_action_marks_timed_out(logged_client, category):
    question = make_question(category=category)
    paper = make_paper(items=[(question, 2)])
    start_exam(logged_client, paper)
    session = ExamSession.objects.get()
    response = logged_client.post(
        answer_url(session, 1),
        {"choice": "A", "act": "timeout_submit"},
    )
    assert response.status_code == 302
    session.refresh_from_db()
    assert session.is_submitted is True
    assert session.timed_out is True
    assert session.items.get().is_correct is True


def test_exam_exit_saves_answers_without_submitting(logged_client, category):
    question = make_question(category=category)
    paper = make_paper(items=[(question, 1)], title="暂存测试")
    start_exam(logged_client, paper)
    session = ExamSession.objects.get()
    response = logged_client.post(
        answer_url(session, 1),
        {"choice": "A", "act": "exit"},
        follow=True,
    )
    assert response.status_code == 200
    assert "模拟考试" in response.content.decode()
    session.refresh_from_db()
    assert session.is_submitted is False
    assert session.items.get().response == {"choice": "A"}
    assert session.items.get().is_correct is None


def test_exam_order_and_question_count_are_clamped(logged_client, category):
    make_question(category=category)
    paper = make_paper(items=[(make_question(category=category), 1)])
    start_exam(logged_client, paper)
    session = ExamSession.objects.get()
    response = logged_client.get(question_url(session, 99))
    assert response.status_code == 200
    session.refresh_from_db()
    assert session.current_order == 1
