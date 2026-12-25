from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from study.forms import PracticeSetupForm
from study.models import (
    Favorite,
    PracticeAttempt,
    PracticeSession,
    Question,
    QuestionType,
    WrongBookEntry,
)
from study.services.grading import response_is_empty
from study.services.images import ImageUploadError, delete_media_url, save_uploaded_image
from study.services.practice import (
    advance_practice_session,
    is_favorite,
    record_practice_attempt,
    self_assess_practice_attempt,
    start_practice_session,
    toggle_favorite,
)
from study.services.presentation import build_question_display
from study.services.responses import parse_submitted_response, raw_response_from_post


def _get_session(request, session_id: int) -> PracticeSession:
    session = get_object_or_404(PracticeSession, pk=session_id, user=request.user)
    return session


def _current_question(session: PracticeSession) -> Question:
    question_id = session.current_question_id
    if question_id is None:
        raise Http404("练习已经结束")
    try:
        return (
            Question.objects.select_related("category")
            .prefetch_related("tags", "options", "blanks")
            .get(pk=question_id)
        )
    except Question.DoesNotExist as exc:
        raise Http404("题目不存在") from exc


def _render_run(
    request,
    session: PracticeSession,
    *,
    response: dict | None = None,
    error: str | None = None,
    attempt: PracticeAttempt | None = None,
):
    question = _current_question(session)
    if attempt is None:
        attempt = PracticeAttempt.objects.filter(session=session, question=question).first()

    if attempt is not None:
        state = "pending" if attempt.is_correct is None else "review"
        display = build_question_display(question, attempt.response, reveal=True)
    else:
        state = "answer"
        display = build_question_display(question, response, reveal=False)

    total = session.total_questions
    return render(
        request,
        "study/practice/run.html",
        {
            "session": session,
            "question": question,
            "display": display,
            "attempt": attempt,
            "state": state,
            "answer_error": error,
            "is_favorite": is_favorite(request.user, question),
            "progress_percent": round(((session.current_index + 1) / total) * 100) if total else 0,
            "answered_count": session.attempts.count(),
        },
    )


def setup(request):
    initial: dict = {}
    if request.method == "GET":
        source = request.GET.get("source")
        if source in PracticeSession.Source.values:
            initial["source"] = source
        mode = request.GET.get("mode")
        if mode in PracticeSession.Mode.values:
            initial["mode"] = mode
        category = request.GET.get("category")
        if category and category.isdigit():
            initial["category"] = category

    form = PracticeSetupForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            session = start_practice_session(
                request.user,
                source=data["source"],
                mode=data["mode"],
                category_id=data["category"].id if data["category"] else None,
                tag_ids=[tag.id for tag in data["tags"]],
                types=data["types"],
                limit=data["limit"],
            )
        except ValueError as exc:
            form.add_error(None, str(exc))
        else:
            return redirect("practice_run", session_id=session.pk)

    return render(
        request,
        "study/practice/setup.html",
        {
            "form": form,
            "bank_count": Question.objects.active().count(),
            "wrongbook_count": WrongBookEntry.objects.filter(
                user=request.user, question__is_active=True
            ).count(),
            "favorites_count": Favorite.objects.filter(
                user=request.user, question__is_active=True
            ).count(),
        },
    )


def run(request, session_id: int):
    session = _get_session(request, session_id)
    if session.is_complete:
        return redirect("practice_summary", session_id=session.pk)
    return _render_run(request, session)


@require_POST
def submit_answer(request, session_id: int):
    session = _get_session(request, session_id)
    if session.is_complete:
        return redirect("practice_summary", session_id=session.pk)

    question = _current_question(session)
    if PracticeAttempt.objects.filter(session=session, question=question).exists():
        return redirect("practice_run", session_id=session.pk)

    require_answer = question.type != QuestionType.SHORT
    response, error = parse_submitted_response(question, request.POST, require_answer=require_answer)
    if error:
        return _render_run(
            request,
            session,
            response=raw_response_from_post(question, request.POST),
            error=error,
        )

    if question.type == QuestionType.SHORT:
        uploaded_files = request.FILES.getlist("images")
        if len(uploaded_files) > settings.MAX_ANSWER_IMAGES:
            return _render_run(
                request,
                session,
                response=raw_response_from_post(question, request.POST),
                error=f"简答题最多上传 {settings.MAX_ANSWER_IMAGES} 张图片。",
            )
        saved_urls: list[str] = []
        try:
            for uploaded in uploaded_files:
                saved_urls.append(
                    save_uploaded_image(uploaded, folder="answers", max_dimension=2048)
                )
        except ImageUploadError as exc:
            for url in saved_urls:
                delete_media_url(url)
            return _render_run(
                request,
                session,
                response=raw_response_from_post(question, request.POST),
                error=str(exc),
            )
        response["images"] = saved_urls
        if response_is_empty(question, response):
            for url in saved_urls:
                delete_media_url(url)
            return _render_run(
                request,
                session,
                response=raw_response_from_post(question, request.POST),
                error="请填写文字或上传至少一张图片。",
            )

    record_practice_attempt(session, question, response)
    return redirect("practice_run", session_id=session.pk)


@require_POST
def self_assess(request, session_id: int):
    session = _get_session(request, session_id)
    if session.is_complete:
        return redirect("practice_summary", session_id=session.pk)
    question = _current_question(session)
    attempt = PracticeAttempt.objects.filter(session=session, question=question).first()
    if attempt is None or attempt.is_correct is not None or question.type != QuestionType.SHORT:
        return redirect("practice_run", session_id=session.pk)

    value = request.POST.get("result")
    if value not in {"0", "1"}:
        messages.error(request, "请选择自评结果。")
        return redirect("practice_run", session_id=session.pk)
    self_assess_practice_attempt(attempt, is_correct=value == "1")
    return redirect("practice_run", session_id=session.pk)


@require_POST
def next_question(request, session_id: int):
    session = _get_session(request, session_id)
    if session.is_complete:
        return redirect("practice_summary", session_id=session.pk)
    question = _current_question(session)
    attempt = PracticeAttempt.objects.filter(session=session, question=question).first()
    if attempt is None or attempt.is_correct is None:
        messages.error(request, "请先完成本题并完成自评，再进入下一题。")
        return redirect("practice_run", session_id=session.pk)
    advance_practice_session(session)
    return redirect("practice_run", session_id=session.pk)


@require_POST
def skip_question(request, session_id: int):
    session = _get_session(request, session_id)
    if session.is_complete:
        return redirect("practice_summary", session_id=session.pk)
    question = _current_question(session)
    if PracticeAttempt.objects.filter(session=session, question=question).exists():
        messages.error(request, "本题已经作答，不能跳过。")
        return redirect("practice_run", session_id=session.pk)
    advance_practice_session(session)
    return redirect("practice_run", session_id=session.pk)


def summary(request, session_id: int):
    session = _get_session(request, session_id)
    attempts = list(
        session.attempts.select_related("question")
        .prefetch_related("question__category", "question__tags")
        .order_by("question_id")
    )
    correct = sum(1 for attempt in attempts if attempt.is_correct is True)
    wrong = sum(1 for attempt in attempts if attempt.is_correct is False)
    pending = sum(1 for attempt in attempts if attempt.is_correct is None)
    graded = correct + wrong
    accuracy = round((correct / graded) * 100) if graded else None
    return render(
        request,
        "study/practice/summary.html",
        {
            "session": session,
            "attempts": attempts,
            "correct": correct,
            "wrong": wrong,
            "pending": pending,
            "skipped": session.total_questions - len(attempts),
            "accuracy": accuracy,
            "completed": session.is_complete,
        },
    )


@require_POST
def toggle_favorite_view(request, question_id: int):
    question = get_object_or_404(Question, pk=question_id)
    new_state = toggle_favorite(request.user, question)
    next_url = request.POST.get("next") or request.META.get("HTTP_REFERER") or ""
    if request.headers.get("HX-Request") == "true":
        return render(
            request,
            "study/partials/favorite_button.html",
            {"question": question, "is_favorite": new_state, "next": next_url},
        )
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect(reverse("home"))
