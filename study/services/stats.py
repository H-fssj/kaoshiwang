from __future__ import annotations

from datetime import timedelta

from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone

from study.models import (
    ExamSession,
    Favorite,
    PracticeAttempt,
    PracticeSession,
    Question,
    QuestionType,
    WrongBookEntry,
)


def practice_overview(user) -> dict:
    attempts = PracticeAttempt.objects.filter(session__user=user)
    total_questions = Question.objects.active().count()
    attempted_questions = attempts.values("question_id").distinct().count()
    graded = attempts.filter(is_correct__isnull=False)
    graded_count = graded.count()
    correct_count = graded.filter(is_correct=True).count()
    accuracy = round((correct_count / graded_count) * 100, 1) if graded_count else None
    covered_percent = round((attempted_questions / total_questions) * 100) if total_questions else 0
    return {
        "total_questions": total_questions,
        "attempted_questions": attempted_questions,
        "covered_percent": min(covered_percent, 100),
        "total_attempts": attempts.count(),
        "graded_attempts": graded_count,
        "correct_attempts": correct_count,
        "accuracy": accuracy,
        "practice_sessions": PracticeSession.objects.filter(user=user).count(),
        "wrongbook_count": WrongBookEntry.objects.filter(user=user).count(),
        "favorites_count": Favorite.objects.filter(user=user).count(),
    }


def category_stats(user) -> list[dict]:
    from study.models import Category

    attempts = PracticeAttempt.objects.filter(session__user=user)
    rows = []
    for category in Category.objects.all():
        category_attempts = attempts.filter(question__category=category)
        total_questions = category.questions.filter(is_active=True).count()
        if total_questions == 0 and not category_attempts.exists():
            continue
        graded = category_attempts.filter(is_correct__isnull=False)
        graded_count = graded.count()
        correct_count = graded.filter(is_correct=True).count()
        rows.append(
            {
                "name": category.name,
                "total_questions": total_questions,
                "attempted_questions": category_attempts.values("question_id").distinct().count(),
                "attempts": category_attempts.count(),
                "graded": graded_count,
                "correct": correct_count,
                "accuracy": round((correct_count / graded_count) * 100, 1) if graded_count else None,
            }
        )
    return rows


def type_stats(user) -> list[dict]:
    attempts = PracticeAttempt.objects.filter(session__user=user)
    rows = []
    for value, label in QuestionType.choices:
        type_attempts = attempts.filter(question__type=value)
        graded = type_attempts.filter(is_correct__isnull=False)
        graded_count = graded.count()
        correct_count = graded.filter(is_correct=True).count()
        rows.append(
            {
                "value": value,
                "name": label,
                "total_questions": Question.objects.active().filter(type=value).count(),
                "attempted_questions": type_attempts.values("question_id").distinct().count(),
                "attempts": type_attempts.count(),
                "graded": graded_count,
                "accuracy": round((correct_count / graded_count) * 100, 1) if graded_count else None,
            }
        )
    return rows


def daily_stats(user, days: int = 14) -> list[dict]:
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    rows = (
        PracticeAttempt.objects.filter(session__user=user, created_at__date__gte=start)
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(count=Count("id"))
        .order_by("day")
    )
    counts = {row["day"]: row["count"] for row in rows}
    max_count = max(counts.values(), default=0)
    result = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        count = counts.get(day, 0)
        result.append(
            {
                "date": day.isoformat(),
                "label": day.strftime("%m-%d"),
                "count": count,
                "percent": round((count / max_count) * 100) if max_count else 0,
            }
        )
    return result


def recent_exam_history(user, limit: int = 5) -> list[dict]:
    sessions = (
        ExamSession.objects.filter(user=user, submitted_at__isnull=False)
        .prefetch_related("items")
        .order_by("-submitted_at")[:limit]
    )
    history = []
    for session in sessions:
        items = list(session.items.all())
        pending = sum(1 for item in items if item.is_correct is None)
        correct = sum(1 for item in items if item.is_correct is True)
        history.append(
            {
                "session": session,
                "correct": correct,
                "pending": pending,
            }
        )
    return history
