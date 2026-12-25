from __future__ import annotations

from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from study.models import Favorite, PracticeSession, WrongBookEntry
from study.services.exams import auto_finalize_overdue_sessions
from study.services.stats import (
    category_stats,
    daily_stats,
    practice_overview,
    recent_exam_history,
    type_stats,
)


def wrongbook(request):
    entries = (
        WrongBookEntry.objects.filter(user=request.user)
        .select_related("question__category")
        .prefetch_related("question__tags")
        .order_by("-last_wrong_at")
    )
    page_obj = Paginator(entries, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "study/library/wrongbook.html",
        {
            "page_obj": page_obj,
            "total_count": entries.count(),
        },
    )


@require_POST
def wrongbook_remove(request, entry_id: int):
    entry = get_object_or_404(WrongBookEntry, pk=entry_id, user=request.user)
    entry.delete()
    messages.success(request, "已从错题本移出。")
    return redirect("wrongbook")


def favorites(request):
    favorites_qs = (
        Favorite.objects.filter(user=request.user)
        .select_related("question__category")
        .prefetch_related("question__tags")
        .order_by("-created_at")
    )
    page_obj = Paginator(favorites_qs, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "study/library/favorites.html",
        {
            "page_obj": page_obj,
            "total_count": favorites_qs.count(),
        },
    )


def stats(request):
    auto_finalize_overdue_sessions(request.user)
    recent_sessions = (
        PracticeSession.objects.filter(user=request.user)
        .order_by("-created_at")[:5]
    )
    return render(
        request,
        "study/library/stats.html",
        {
            "overview": practice_overview(request.user),
            "category_stats": category_stats(request.user),
            "type_stats": type_stats(request.user),
            "daily_stats": daily_stats(request.user),
            "recent_exams": recent_exam_history(request.user),
            "recent_sessions": recent_sessions,
        },
    )
