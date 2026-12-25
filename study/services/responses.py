from __future__ import annotations

from django.http import QueryDict

from study.models import Question, QuestionType


def _get_list(post, key: str) -> list:
    if isinstance(post, QueryDict):
        return post.getlist(key)
    value = post.get(key)
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def raw_response_from_post(question: Question, post) -> dict:
    """Best-effort response values for re-rendering a form after an error."""
    if question.type == QuestionType.SINGLE:
        value = post.get("choice")
        return {"choice": value} if value else {}
    if question.type == QuestionType.MULTIPLE:
        values = _get_list(post, "choices")
        return {"choices": [str(value) for value in values if str(value)]}
    if question.type == QuestionType.TRUE_FALSE:
        value = post.get("tf_value")
        return {"value": value} if value else {}
    if question.type == QuestionType.FILL:
        count = len(question.blanks.all())
        values = [post.get(f"blank_{index}", "") for index in range(1, count + 1)]
        return {"blanks": values} if any(str(value).strip() for value in values) else {}
    if question.type == QuestionType.SHORT:
        return {
            "text": post.get("answer_text", ""),
            "images": [],
        }
    return {}


def parse_submitted_response(
    question: Question,
    post,
    *,
    require_answer: bool,
) -> tuple[dict, str | None]:
    """Parse answer form fields (without files) into the stored response shape.

    The caller handles short-answer images and the final emptiness check.
    """
    if question.type in {QuestionType.SINGLE, QuestionType.MULTIPLE}:
        options = list(question.options.all())
        valid_labels = {option.label for option in options}
        if not valid_labels:
            return {}, "该题还没有配置选项，请先在题库管理中补全。"

        if question.type == QuestionType.SINGLE:
            choice = str(post.get("choice") or "").strip().upper()
            if not choice:
                return ({}, None) if not require_answer else ({}, "请选择一个选项。")
            if choice not in valid_labels:
                return {}, "请选择有效选项。"
            return {"choice": choice}, None

        choices = [
            str(item).strip().upper() for item in _get_list(post, "choices") if str(item).strip()
        ]
        if not choices:
            return ({}, None) if not require_answer else ({}, "请至少选择一个选项。")
        invalid = [item for item in choices if item not in valid_labels]
        if invalid:
            return {}, "请选择有效选项。"
        ordered = [option.label for option in options if option.label in set(choices)]
        return {"choices": ordered}, None

    if question.type == QuestionType.TRUE_FALSE:
        value = str(post.get("tf_value") or "").strip().upper()
        if not value:
            return ({}, None) if not require_answer else ({}, "请选择对或错。")
        if value not in {"T", "F"}:
            return {}, "请选择有效选项。"
        return {"value": value}, None

    if question.type == QuestionType.FILL:
        blanks = list(question.blanks.all())
        if not blanks:
            return {}, "该题还没有配置填空答案，请先在题库管理中补全。"
        values = [str(post.get(f"blank_{index}") or "").strip() for index in range(1, len(blanks) + 1)]
        if require_answer and not all(values):
            return {}, "请填写所有空。"
        if not any(values):
            return {}, None
        return {"blanks": values}, None

    if question.type == QuestionType.SHORT:
        text = str(post.get("answer_text") or "").strip()
        return {"text": text}, None

    return {}, "不支持的题型。"
