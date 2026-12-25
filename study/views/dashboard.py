from __future__ import annotations

from django.db.models import Count
from django.shortcuts import render

from study.models import ExamSession, PracticeSession, Question
from study.services.exams import auto_finalize_overdue_sessions
from study.services.stats import practice_overview, recent_exam_history


def home(request):
    auto_finalize_overdue_sessions(request.user)
    overview = practice_overview(request.user)
    recent_sessions = (
        PracticeSession.objects.filter(user=request.user)
        .annotate(attempt_count=Count("attempts"))
        .order_by("-created_at")[:4]
    )
    active_exams = (
        ExamSession.objects.filter(user=request.user, submitted_at__isnull=True)
        .select_related("paper")
        .order_by("-started_at")[:3]
    )
    return render(
        request,
        "study/home.html",
        {
            "overview": overview,
            "recent_sessions": recent_sessions,
            "active_exams": active_exams,
            "recent_exams": recent_exam_history(request.user, limit=3),
            "has_questions": Question.objects.active().exists(),
        },
    )
