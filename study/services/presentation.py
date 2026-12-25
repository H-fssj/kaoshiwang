from __future__ import annotations

import re

import markdown
import nh3
from django.utils.html import escape
from django.utils.safestring import mark_safe

from study.models import Question, QuestionType

_MARKDOWN_EXTENSIONS = ["extra", "sane_lists", "nl2br"]
_ALLOWED_TAGS = {
    "p",
    "br",
    "strong",
    "em",
    "del",
    "code",
    "pre",
    "blockquote",
    "ul",
    "ol",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "img",
    "a",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "sup",
    "sub",
}
_ALLOWED_ATTRIBUTES = {
    "a": {"href", "title"},
    "img": {"src", "alt", "title"},
    "th": {"align"},
    "td": {"align"},
    "ol": {"start"},
}
_IMAGE_MARKDOWN_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_LINK_MARKDOWN_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)


def render_markdown(text: str | None) -> str:
    """Render owner-authored Markdown and sanitize the resulting HTML."""
    if not text:
        return ""
    converter = markdown.Markdown(extensions=_MARKDOWN_EXTENSIONS)
    html = converter.convert(text)
    cleaned = nh3.clean(
        html,
        tags=_ALLOWED_TAGS,
        attributes=_ALLOWED_ATTRIBUTES,
        url_schemes={"http", "https", "mailto"},
    )
    return mark_safe(cleaned)


def plain_excerpt(text: str | None, length: int = 80) -> str:
    """Make a short, markup-free excerpt for question lists."""
    value = text or ""
    value = _FENCED_CODE_RE.sub(" ", value)
    value = _IMAGE_MARKDOWN_RE.sub("", value)
    value = _LINK_MARKDOWN_RE.sub(r"\1", value)
    value = re.sub(r"[`#>*_~]+", "", value)
    value = re.sub(r"\s+", " ", value).strip()
    if len(value) > length:
        value = value[:length].rstrip() + "…"
    return value


def build_question_display(
    question: Question,
    response: dict | None = None,
    *,
    reveal: bool = False,
) -> dict:
    """Build a template-friendly view of a question and a response.

    Correct answers and explanations only enter the context when ``reveal`` is
    true, so exam pages can render questions without leaking the answer.
    """
    response = response or {}
    display = {
        "question": question,
        "type": question.type,
        "type_label": question.get_type_display(),
        "stem_html": render_markdown(question.stem),
        "options": [],
        "blanks": [],
        "short_text": "",
        "short_images": [],
        "correct_answer_text": "",
        "reference_answer_html": "",
        "explanation_html": "",
        "reference_answer": "",
    }

    if question.type == QuestionType.SINGLE:
        selected_choice = response.get("choice")
        for option in question.options.all():
            display["options"].append(
                {
                    "label": option.label,
                    "text_html": render_markdown(option.text),
                    "selected": selected_choice == option.label,
                    "is_correct": bool(option.is_correct) if reveal else False,
                }
            )
        if reveal:
            labels = [item.label for item in question.options.all() if item.is_correct]
            display["correct_answer_text"] = "、".join(labels)

    elif question.type == QuestionType.MULTIPLE:
        selected_choices = set(response.get("choices") or [])
        for option in question.options.all():
            display["options"].append(
                {
                    "label": option.label,
                    "text_html": render_markdown(option.text),
                    "selected": option.label in selected_choices,
                    "is_correct": bool(option.is_correct) if reveal else False,
                }
            )
        if reveal:
            labels = [item.label for item in question.options.all() if item.is_correct]
            display["correct_answer_text"] = "、".join(labels)

    elif question.type == QuestionType.TRUE_FALSE:
        selected_value = response.get("value")
        for value, label in (("T", "对"), ("F", "错")):
            display["options"].append(
                {
                    "label": value,
                    "text_html": escape(label),
                    "selected": selected_value == value,
                    "is_correct": (question.tf_answer == value) if reveal else False,
                }
            )
        if reveal:
            display["correct_answer_text"] = "对" if question.tf_answer == "T" else (
                "错" if question.tf_answer == "F" else ""
            )

    elif question.type == QuestionType.FILL:
        submitted = response.get("blanks") or []
        for index, blank in enumerate(question.blanks.all(), start=1):
            display["blanks"].append(
                {
                    "index": index,
                    "value": submitted[index - 1] if index - 1 < len(submitted) else "",
                    "accepted": blank.accepted_answers() if reveal else [],
                }
            )

    elif question.type == QuestionType.SHORT:
        display["short_text"] = str(response.get("text") or "")
        display["short_images"] = list(response.get("images") or [])
        if reveal:
            display["reference_answer"] = question.reference_answer
            display["reference_answer_html"] = render_markdown(question.reference_answer)

    if reveal:
        display["explanation_html"] = render_markdown(question.explanation)

    return display
