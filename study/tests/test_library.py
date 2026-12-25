from __future__ import annotations

import pytest
from django.db.models.deletion import ProtectedError
from django.urls import reverse

from study.models import (
    Favorite,
    PracticeAttempt,
    PracticeSession,
    QuestionType,
    WrongBookEntry,
)
from study.services.stats import (
    category_stats,
    daily_stats,
    practice_overview,
    type_stats,
)
from study.tests.helpers import make_question

pytestmark = pytest.mark.django_db


def test_dashboard_empty_state(logged_client):
    response = logged_client.get("/")
    assert response.status_code == 200
    content = response.content.decode()
    assert "先把你的题库放进来" in content
    assert "下载 Excel 模板" in content


def test_category_in_use_is_protected(category):
    make_question(category=category)
    with pytest.raises(ProtectedError):
        category.delete()


def test_dashboard_with_questions_and_attempts(logged_client, owner, category):
    first = make_question(category=category, stem="第一道题")
    second = make_question(category=category, stem="第二道题")
    session1 = PracticeSession.objects.create(user=owner, question_ids=[first.id, second.id])
    PracticeAttempt.objects.create(
        session=session1,
        question=first,
        response={"choice": "A"},
        is_correct=True,
    )
    PracticeAttempt.objects.create(
        session=session1,
        question=second,
        response={"choice": "B"},
        is_correct=False,
    )
    response = logged_client.get("/")
    content = response.content.decode()
    assert response.status_code == 200
    assert "今天也来刷几题吧" in content
    assert "已练题数" in content
    assert "错题本" in content
    assert "最近练习" in content


def test_wrongbook_page_and_remove(logged_client, owner, category):
    question = make_question(category=category, stem="需要复习的错题")
    entry = WrongBookEntry.objects.create(user=owner, question=question, wrong_count=2)

    page = logged_client.get(reverse("wrongbook"))
    content = page.content.decode()
    assert page.status_code == 200
    assert "需要复习的错题" in content
    assert "答错 2 次" in content

    response = logged_client.post(reverse("wrongbook_remove", args=[entry.pk]), follow=True)
    assert response.status_code == 200
    assert WrongBookEntry.objects.count() == 0
    assert "错题本是空的" in response.content.decode()


def test_favorites_page_and_remove(logged_client, owner, category):
    question = make_question(category=category, stem="值得收藏的题目")
    favorite = Favorite.objects.create(user=owner, question=question)

    page = logged_client.get(reverse("favorites"))
    content = page.content.decode()
    assert page.status_code == 200
    assert "值得收藏的题目" in content

    response = logged_client.post(
        reverse("toggle_favorite", args=[question.pk]),
        {"next": reverse("favorites")},
        follow=True,
    )
    assert response.status_code == 200
    assert not Favorite.objects.filter(pk=favorite.pk).exists()
    assert "还没有收藏的题目" in response.content.decode()


def test_statistics_service_calculates_accuracy_and_coverage(owner, category):
    first = make_question(category=category, qtype=QuestionType.SINGLE)
    second = make_question(category=category, qtype=QuestionType.FILL)
    session1 = PracticeSession.objects.create(user=owner, question_ids=[first.id, second.id])
    session2 = PracticeSession.objects.create(user=owner, question_ids=[first.id])
    PracticeAttempt.objects.create(
        session=session1,
        question=first,
        response={"choice": "A"},
        is_correct=True,
    )
    PracticeAttempt.objects.create(
        session=session1,
        question=second,
        response={"blanks": ["错误", "错误"]},
        is_correct=False,
    )
    PracticeAttempt.objects.create(
        session=session2,
        question=first,
        response={"choice": "B"},
        is_correct=False,
    )

    overview = practice_overview(owner)
    assert overview["total_questions"] == 2
    assert overview["attempted_questions"] == 2
    assert overview["covered_percent"] == 100
    assert overview["total_attempts"] == 3
    assert overview["graded_attempts"] == 3
    assert overview["correct_attempts"] == 1
    assert overview["accuracy"] == 33.3

    category_rows = category_stats(owner)
    assert category_rows[0]["name"] == "测试分类"
    assert category_rows[0]["attempted_questions"] == 2
    assert category_rows[0]["accuracy"] == 33.3

    type_rows = {row["value"]: row for row in type_stats(owner)}
    assert type_rows[QuestionType.SINGLE]["attempted_questions"] == 1
    assert type_rows[QuestionType.SINGLE]["accuracy"] == 50.0
    assert type_rows[QuestionType.FILL]["accuracy"] == 0.0

    daily = daily_stats(owner)
    assert len(daily) == 14
    assert daily[-1]["count"] == 3
    assert daily[-1]["percent"] == 100


def test_stats_page_renders(logged_client, owner, category):
    question = make_question(category=category)
    session = PracticeSession.objects.create(user=owner, question_ids=[question.id])
    PracticeAttempt.objects.create(
        session=session,
        question=question,
        response={"choice": "A"},
        is_correct=True,
    )
    response = logged_client.get(reverse("stats"))
    content = response.content.decode()
    assert response.status_code == 200
    assert "学习统计" in content
    assert "最近 14 天练习" in content
    assert "分类掌握情况" in content


def test_settings_page_and_password_change(logged_client, owner):
    page = logged_client.get(reverse("settings"))
    assert page.status_code == 200
    assert "修改访问密码" in page.content.decode()
    assert "数据备份" in page.content.decode()

    response = logged_client.post(
        reverse("settings"),
        {
            "old_password": "TestPass123!",
            "new_password1": "NewStrongPass-2026!",
            "new_password2": "NewStrongPass-2026!",
        },
        follow=True,
    )
    assert response.status_code == 200
    assert "访问密码已更新" in response.content.decode()
    owner.refresh_from_db()
    assert owner.check_password("NewStrongPass-2026!")
    assert logged_client.get("/").status_code == 200


def test_settings_rejects_wrong_current_password(logged_client, owner):
    response = logged_client.post(
        reverse("settings"),
        {
            "old_password": "WrongPass123!",
            "new_password1": "NewStrongPass-2026!",
            "new_password2": "NewStrongPass-2026!",
        },
    )
    assert response.status_code == 200
    owner.refresh_from_db()
    assert owner.check_password("TestPass123!")
