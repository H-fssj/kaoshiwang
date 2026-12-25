from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from study.models import ExamItem, ExamSession, Paper, QuestionType
from study.services.grading import grade_objective, response_is_empty
from study.services.practice import add_to_wrongbook, mark_answer_correct


def _exam_error(message: str) -> ValueError:
    return ValueError(message)


def auto_finalize_overdue_sessions(user, *, now=None) -> int:
    """Finalize exams whose grace period has elapsed. Returns finalized count."""
    now = now or timezone.now()
    cutoff = now - timedelta(seconds=settings.EXAM_GRACE_SECONDS)
    overdue = ExamSession.objects.filter(
        user=user,
        submitted_at__isnull=True,
        deadline_at__lt=cutoff,
    )
    count = 0
    for session in overdue:
        finalize_exam(session, now=now, timed_out=True)
        count += 1
    return count


def get_open_session(user, paper: Paper, *, now=None) -> ExamSession | None:
    now = now or timezone.now()
    cutoff = now - timedelta(seconds=settings.EXAM_GRACE_SECONDS)
    candidates = ExamSession.objects.filter(
        user=user,
        paper=paper,
        submitted_at__isnull=True,
    ).order_by("-started_at")
    for session in candidates:
        if session.deadline_at < cutoff:
            finalize_exam(session, now=now, timed_out=True)
            continue
        return session
    return None


def start_or_resume_exam(user, paper: Paper) -> ExamSession:
    now = timezone.now()
    session = get_open_session(user, paper, now=now)
    if session is not None:
        return session

    items = list(paper.items.select_related("question").all())
    if not items:
        raise _exam_error("这张试卷还没有题目，无法开始考试。")
    if paper.duration_minutes <= 0:
        raise _exam_error("考试时长必须大于 0 分钟。")

    total_points = sum(item.points for item in items)
    with transaction.atomic():
        session = ExamSession.objects.create(
            user=user,
            paper=paper,
            title=paper.title,
            duration_minutes=paper.duration_minutes,
            deadline_at=now + timedelta(minutes=paper.duration_minutes),
            total_points=total_points,
            current_order=1,
        )
        ExamItem.objects.bulk_create(
            [
                ExamItem(
                    session=session,
                    question_id=item.question_id,
                    order=index,
                    points=item.points,
                )
                for index, item in enumerate(items, start=1)
            ]
        )
    return session


def finalize_exam(session: ExamSession, *, now=None, timed_out: bool | None = None) -> ExamSession:
    """Grade objective items, mark pending short answers, and close the session."""
    now = now or timezone.now()
    with transaction.atomic():
        locked = ExamSession.objects.select_for_update().get(pk=session.pk)
        if locked.submitted_at is not None:
            return locked

        items = list(
            locked.items.select_related("question")
            .prefetch_related("question__options", "question__blanks")
        )
        for item in items:
            question = item.question
            empty = response_is_empty(question, item.response)
            if empty:
                item.is_correct = False
                item.graded_at = now
            elif question.type == QuestionType.SHORT:
                item.is_correct = None
                item.graded_at = None
            else:
                item.is_correct = grade_objective(question, item.response)
                item.graded_at = now

            if item.is_correct is False:
                add_to_wrongbook(locked.user, question)
            elif item.is_correct is True:
                mark_answer_correct(locked.user, question)

        ExamItem.objects.bulk_update(items, ["is_correct", "graded_at"])

        locked.submitted_at = now
        locked.timed_out = bool(timed_out) or now > locked.deadline_at
        locked.save(update_fields=["submitted_at", "timed_out"])
        return locked


def save_exam_item(session: ExamSession, item: ExamItem, response: dict) -> ExamItem:
    if session.is_submitted:
        raise _exam_error("考试已经交卷，不能再修改答案。")
    item.response = response
    item.is_correct = None
    item.graded_at = None
    item.save(update_fields=["response", "is_correct", "graded_at", "updated_at"])
    return item


def assess_exam_item(session: ExamSession, item: ExamItem, *, is_correct: bool) -> ExamItem:
    if not session.is_submitted:
        raise _exam_error("交卷后才能自评。")
    question = item.question
    if question.type != QuestionType.SHORT:
        raise _exam_error("只有简答题需要自评。")
    if response_is_empty(question, item.response):
        raise _exam_error("未作答的题目不能自评。")

    previous = item.is_correct
    item.is_correct = is_correct
    item.self_assessed_at = timezone.now()
    if item.graded_at is None:
        item.graded_at = timezone.now()
    item.save(update_fields=["is_correct", "self_assessed_at", "graded_at"])

    if is_correct:
        mark_answer_correct(session.user, question)
    elif previous is not False:
        add_to_wrongbook(session.user, question)
    return item


def remaining_seconds(session: ExamSession, *, now=None) -> int:
    now = now or timezone.now()
    return max(0, int((session.deadline_at - now).total_seconds()))


def finalize_if_past_grace(session: ExamSession, *, now=None) -> ExamSession:
    now = now or timezone.now()
    if session.submitted_at is None and now > session.deadline_at + timedelta(
        seconds=settings.EXAM_GRACE_SECONDS
    ):
        return finalize_exam(session, now=now, timed_out=True)
    return session
