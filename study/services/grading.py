from __future__ import annotations

from study.models import Question, QuestionType


def normalize_fill_answer(value: object) -> str:
    return str(value or "").strip().casefold()


def correct_option_labels(question: Question) -> list[str]:
    return [option.label for option in question.options.all() if option.is_correct]


def response_is_empty(question: Question, response: dict | None) -> bool:
    response = response or {}
    if question.type == QuestionType.SINGLE:
        return not response.get("choice")
    if question.type == QuestionType.MULTIPLE:
        return not response.get("choices")
    if question.type == QuestionType.TRUE_FALSE:
        return not response.get("value")
    if question.type == QuestionType.FILL:
        return not any(str(value).strip() for value in (response.get("blanks") or []))
    if question.type == QuestionType.SHORT:
        return not str(response.get("text") or "").strip() and not response.get("images")
    return True


def grade_objective(question: Question, response: dict | None) -> bool:
    """Grade an objective response.

    Short answers are intentionally not auto-graded; callers should use
    ``response_is_empty`` and pending-self-assessment handling instead.
    """
    response = response or {}
    if response_is_empty(question, response):
        return False

    if question.type == QuestionType.SINGLE:
        correct = correct_option_labels(question)
        return len(correct) == 1 and response.get("choice") == correct[0]

    if question.type == QuestionType.MULTIPLE:
        correct = set(correct_option_labels(question))
        selected = {str(item).strip() for item in (response.get("choices") or []) if str(item).strip()}
        return bool(correct) and selected == correct

    if question.type == QuestionType.TRUE_FALSE:
        return bool(question.tf_answer) and response.get("value") == question.tf_answer

    if question.type == QuestionType.FILL:
        blanks = list(question.blanks.all())
        submitted = response.get("blanks") or []
        if not blanks or len(submitted) != len(blanks):
            return False
        for blank, submitted_value in zip(blanks, submitted, strict=True):
            accepted = {normalize_fill_answer(item) for item in blank.accepted_answers()}
            if not accepted or normalize_fill_answer(submitted_value) not in accepted:
                return False
        return True

    return False
