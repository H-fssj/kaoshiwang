from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from study.models import ExamItem, ExamSession, Favorite, Paper, QuestionType
from study.services.exams import (
    assess_exam_item,
    auto_finalize_overdue_sessions,
    finalize_exam,
    remaining_seconds,
    save_exam_item,
    start_or_resume_exam,
)
from study.services.grading import response_is_empty
from study.services.images import ImageUploadError, delete_media_url, save_uploaded_image
from study.services.presentation import build_question_display
from study.services.responses import parse_submitted_response, raw_response_from_post


def _get_exam(request, session_id: int) -> ExamSession:
    return get_object_or_404(
        ExamSession.objects.select_related("paper"),
        pk=session_id,
        user=request.user,
    )


def _exam_items(session: ExamSession) -> list[ExamItem]:
    return list(
        session.items.select_related("question__category")
        .prefetch_related("question__tags", "question__options", "question__blanks")
        .order_by("order")
    )


def _clamp_order(order: int, items: list[ExamItem]) -> int:
    if not items:
        return 1
    return min(max(order, 1), len(items))


def exam_list(request):
    auto_finalize_overdue_sessions(request.user)
    papers = list(Paper.objects.prefetch_related("items").order_by("id"))
    active_sessions = list(
        ExamSession.objects.filter(user=request.user, submitted_at__isnull=True)
        .select_related("paper")
        .order_by("-started_at")
    )
    completed_qs = (
        ExamSession.objects.filter(user=request.user, submitted_at__isnull=False)
        .select_related("paper")
        .prefetch_related("items")
        .order_by("-submitted_at")
    )
    page_obj = Paginator(completed_qs, 10).get_page(request.GET.get("page"))
    active_by_paper = {session.paper_id: session for session in active_sessions if session.paper_id}
    return render(
        request,
        "study/exams/list.html",
        {
            "papers": papers,
            "active_sessions": active_sessions,
            "active_by_paper": active_by_paper,
            "page_obj": page_obj,
        },
    )


@require_POST
def start_exam(request, paper_id: int):
    paper = get_object_or_404(Paper, pk=paper_id)
    try:
        session = start_or_resume_exam(request.user, paper)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("exam_list")
    return redirect("exam_question", session_id=session.pk, order=session.current_order)


def _render_exam_question(
    request,
    session: ExamSession,
    order: int,
    *,
    items: list[ExamItem] | None = None,
    response_override: dict | None = None,
    error: str | None = None,
):
    items = items or _exam_items(session)
    if not items:
        messages.error(request, "这份试卷没有题目。")
        return redirect("exam_list")
    order = _clamp_order(order, items)
    item = items[order - 1]
    response = item.response if response_override is None else response_override
    display = build_question_display(item.question, response, reveal=False)
    nav = [
        {
            "order": nav_item.order,
            "answered": not response_is_empty(nav_item.question, nav_item.response),
            "current": nav_item.order == order,
            "points": nav_item.points,
        }
        for nav_item in items
    ]
    return render(
        request,
        "study/exams/run.html",
        {
            "session": session,
            "item": item,
            "question": item.question,
            "display": display,
            "items": items,
            "nav_items": nav,
            "current_order": order,
            "question_count": len(items),
            "remaining_seconds": remaining_seconds(session),
            "total_seconds": session.duration_minutes * 60,
            "answered_count": sum(1 for entry in nav if entry["answered"]),
            "error": error,
            "is_first": order == 1,
            "is_last": order == len(items),
        },
    )


def exam_session(request, session_id: int):
    session = _get_exam(request, session_id)
    now = timezone.now()
    if session.submitted_at is None and now > session.deadline_at + timedelta(
        seconds=settings.EXAM_GRACE_SECONDS
    ):
        finalize_exam(session, now=now, timed_out=True)
        return redirect("exam_result", session_id=session.pk)
    if session.submitted_at is not None:
        return redirect("exam_result", session_id=session.pk)
    return redirect(
        "exam_question",
        session_id=session.pk,
        order=_clamp_order(session.current_order, _exam_items(session)),
    )


def exam_question(request, session_id: int, order: int):
    session = _get_exam(request, session_id)
    now = timezone.now()
    if session.submitted_at is not None:
        return redirect("exam_result", session_id=session.pk)
    if now > session.deadline_at + timedelta(seconds=settings.EXAM_GRACE_SECONDS):
        finalize_exam(session, now=now, timed_out=True)
        return redirect("exam_result", session_id=session.pk)

    items = _exam_items(session)
    order = _clamp_order(order, items)
    if session.current_order != order:
        session.current_order = order
        session.save(update_fields=["current_order"])
    return _render_exam_question(request, session, order, items=items)


@require_POST
def exam_answer(request, session_id: int, order: int):
    session = _get_exam(request, session_id)
    now = timezone.now()
    if session.submitted_at is not None:
        return redirect("exam_result", session_id=session.pk)
    if now > session.deadline_at + timedelta(seconds=settings.EXAM_GRACE_SECONDS):
        finalize_exam(session, now=now, timed_out=True)
        return redirect("exam_result", session_id=session.pk)

    items = _exam_items(session)
    order = _clamp_order(order, items)
    item = items[order - 1]
    question = item.question

    response, error = parse_submitted_response(question, request.POST, require_answer=False)
    if error:
        return _render_exam_question(
            request,
            session,
            order,
            items=items,
            response_override=raw_response_from_post(question, request.POST),
            error=error,
        )

    if question.type == QuestionType.SHORT:
        saved_urls: list[str] = []
        try:
            if question.type == QuestionType.SHORT:
                existing = list(item.response.get("images") or [])
                remove_raw = request.POST.getlist("remove_image")
                remove_indexes = set()
                for raw_index in remove_raw:
                    try:
                        remove_indexes.add(int(raw_index))
                    except (TypeError, ValueError):
                        continue
                remaining = [
                    image
                    for index, image in enumerate(existing)
                    if index not in remove_indexes
                ]
                uploaded_files = request.FILES.getlist("images")
                if len(remaining) + len(uploaded_files) > settings.MAX_ANSWER_IMAGES:
                    raise ImageUploadError(
                        f"简答题最多上传 {settings.MAX_ANSWER_IMAGES} 张图片。"
                    )
                for uploaded in uploaded_files:
                    saved_urls.append(
                        save_uploaded_image(uploaded, folder="answers", max_dimension=2048)
                    )
                response["images"] = remaining + saved_urls
        except ImageUploadError as exc:
            for url in saved_urls:
                delete_media_url(url)
            override = raw_response_from_post(question, request.POST)
            override["images"] = list(item.response.get("images") or [])
            return _render_exam_question(
                request,
                session,
                order,
                items=items,
                response_override=override,
                error=str(exc),
            )
        if response_is_empty(question, response):
            response = {}

    save_exam_item(session, item, response)
    item.refresh_from_db()

    action = request.POST.get("act", "")
    goto = request.POST.get("goto")
    target_order = order
    if goto is not None:
        try:
            target_order = _clamp_order(int(goto), items)
        except (TypeError, ValueError):
            target_order = order
    elif action == "prev":
        target_order = max(1, order - 1)
    elif action == "next":
        target_order = min(len(items), order + 1)
    elif action == "exit":
        session.current_order = order
        session.save(update_fields=["current_order"])
        messages.success(request, "答案已保存，可随时回来继续考试。")
        return redirect("exam_list")
    elif action in {"submit", "timeout_submit"}:
        with transaction.atomic():
            finalize_exam(
                session,
                now=timezone.now(),
                timed_out=action == "timeout_submit" or timezone.now() > session.deadline_at,
            )
        return redirect("exam_result", session_id=session.pk)
    elif action == "save":
        messages.success(request, "本题答案已保存。")

    session.current_order = target_order
    session.save(update_fields=["current_order"])
    return redirect("exam_question", session_id=session.pk, order=target_order)


def exam_result(request, session_id: int):
    session = _get_exam(request, session_id)
    now = timezone.now()
    if session.submitted_at is None:
        if now > session.deadline_at + timedelta(seconds=settings.EXAM_GRACE_SECONDS):
            finalize_exam(session, now=now, timed_out=True)
        else:
            return redirect("exam_session", session_id=session.pk)

    items = _exam_items(session)
    favorite_ids = set(
        Favorite.objects.filter(
            user=request.user,
            question_id__in=[item.question_id for item in items],
        ).values_list("question_id", flat=True)
    )
    review_items = []
    for item in items:
        review_items.append(
            {
                "item": item,
                "question": item.question,
                "display": build_question_display(item.question, item.response, reveal=True),
                "answered": not response_is_empty(item.question, item.response),
                "pending": item.is_correct is None,
                "is_favorite": item.question_id in favorite_ids,
            }
        )
    earned_points = sum(item.points for item in items if item.is_correct is True)
    pending = sum(1 for item in items if item.is_correct is None)
    correct = sum(1 for item in items if item.is_correct is True)
    wrong = sum(1 for item in items if item.is_correct is False)
    answered_seconds = None
    time_used_display = ""
    if session.submitted_at:
        answered_seconds = max(
            0,
            int((session.submitted_at - session.started_at).total_seconds()),
        )
        minutes, seconds = divmod(answered_seconds, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            time_used_display = f"{hours} 小时 {minutes} 分"
        elif minutes:
            time_used_display = f"{minutes} 分 {seconds} 秒"
        else:
            time_used_display = f"{seconds} 秒"
    return render(
        request,
        "study/exams/result.html",
        {
            "session": session,
            "review_items": review_items,
            "earned_points": earned_points,
            "pending_count": pending,
            "correct_count": correct,
            "wrong_count": wrong,
            "answered_seconds": answered_seconds,
            "time_used_display": time_used_display,
        },
    )


@require_POST
def assess_item(request, session_id: int, item_id: int):
    session = _get_exam(request, session_id)
    if session.submitted_at is None:
        messages.error(request, "交卷后才能自评。")
        return redirect("exam_session", session_id=session.pk)
    item = get_object_or_404(
        session.items.select_related("question"),
        pk=item_id,
    )
    value = request.POST.get("result")
    if value not in {"0", "1"}:
        messages.error(request, "请选择自评结果。")
        return redirect("exam_result", session_id=session.pk)
    try:
        assess_exam_item(session, item, is_correct=value == "1")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect(f"{reverse('exam_result', args=[session.pk])}#item-{item.pk}")
