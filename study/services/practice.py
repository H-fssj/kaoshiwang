from __future__ import annotations

import random

from django.db.models import QuerySet
from django.utils import timezone

from study.models import (
    Favorite,
    PracticeAttempt,
    PracticeSession,
    Question,
    QuestionType,
    WrongBookEntry,
)
from study.services.grading import grade_objective


def add_to_wrongbook(user, question: Question) -> WrongBookEntry:
    now = timezone.now()
    entry, created = WrongBookEntry.objects.get_or_create(
        user=user,
        question=question,
        defaults={"wrong_count": 1, "last_wrong_at": now},
    )
    if not created:
        entry.wrong_count += 1
        entry.last_wrong_at = now
        entry.save(update_fields=["wrong_count", "last_wrong_at"])
    return entry


def mark_answer_correct(user, question: Question) -> None:
    WrongBookEntry.objects.filter(user=user, question=question).update(last_correct_at=timezone.now())


def toggle_favorite(user, question: Question) -> bool:
    favorite, created = Favorite.objects.get_or_create(user=user, question=question)
    if not created:
        favorite.delete()
        return False
    return True


def is_favorite(user, question: Question) -> bool:
    return Favorite.objects.filter(user=user, question=question).exists()


def build_practice_queryset(
    user,
    *,
    source: str,
    category_id: int | None = None,
    tag_ids: list[int] | None = None,
    types: list[str] | None = None,
) -> QuerySet[Question]:
    queryset = Question.objects.active()
    if category_id:
        queryset = queryset.filter(category_id=category_id)
    if tag_ids:
        queryset = queryset.filter(tags__id__in=tag_ids).distinct()
    if types:
        queryset = queryset.filter(type__in=types)

    if source == PracticeSession.Source.WRONGBOOK:
        queryset = queryset.filter(
            id__in=WrongBookEntry.objects.filter(user=user).values_list("question_id", flat=True)
        )
    elif source == PracticeSession.Source.FAVORITES:
        queryset = queryset.filter(
            id__in=Favorite.objects.filter(user=user).values_list("question_id", flat=True)
        )
    return queryset


def start_practice_session(
    user,
    *,
    source: str,
    mode: str,
    category_id: int | None = None,
    tag_ids: list[int] | None = None,
    types: list[str] | None = None,
    limit: int | None = None,
) -> PracticeSession:
    tag_ids = tag_ids or []
    types = types or []
    queryset = build_practice_queryset(
        user,
        source=source,
        category_id=category_id,
        tag_ids=tag_ids,
        types=types,
    )
    ids = list(queryset.order_by("id").values_list("id", flat=True))
    if not ids:
        raise ValueError("当前条件下没有可练习的题目。")

    if mode == PracticeSession.Mode.RANDOM:
        if limit is not None and limit > 0:
            ids = random.sample(ids, min(limit, len(ids)))
        else:
            random.shuffle(ids)
    elif limit is not None and limit > 0:
        ids = ids[:limit]

    return PracticeSession.objects.create(
        user=user,
        source=source,
        mode=mode,
        question_ids=ids,
        filters={
            "source": source,
            "mode": mode,
            "category_id": category_id,
            "tag_ids": tag_ids,
            "types": types,
            "limit": limit,
        },
    )


def record_practice_attempt(session: PracticeSession, question: Question, response: dict) -> PracticeAttempt:
    now = timezone.now()
    if question.type == QuestionType.SHORT:
        is_correct = None
        graded_at = None
    else:
        is_correct = grade_objective(question, response)
        graded_at = now

    attempt, created = PracticeAttempt.objects.get_or_create(
        session=session,
        question=question,
        defaults={
            "response": response,
            "is_correct": is_correct,
            "graded_at": graded_at,
        },
    )
    if created:
        if is_correct is False:
            add_to_wrongbook(session.user, question)
        elif is_correct is True:
            mark_answer_correct(session.user, question)
    return attempt


def self_assess_practice_attempt(attempt: PracticeAttempt, *, is_correct: bool) -> PracticeAttempt:
    previous = attempt.is_correct
    attempt.is_correct = is_correct
    attempt.graded_at = timezone.now()
    attempt.save(update_fields=["is_correct", "graded_at"])
    if is_correct:
        mark_answer_correct(attempt.session.user, attempt.question)
    elif previous is not False:
        add_to_wrongbook(attempt.session.user, attempt.question)
    return attempt


def advance_practice_session(session: PracticeSession) -> None:
    session.current_index += 1
    if session.current_index >= session.total_questions:
        session.current_index = session.total_questions
        if session.completed_at is None:
            session.completed_at = timezone.now()
    session.save(update_fields=["current_index", "completed_at"])


def skip_current_question(session: PracticeSession) -> None:
    advance_practice_session(session)
