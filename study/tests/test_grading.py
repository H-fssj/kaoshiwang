from __future__ import annotations

import pytest

from study.models import QuestionType
from study.services.grading import (
    correct_option_labels,
    grade_objective,
    normalize_fill_answer,
    response_is_empty,
)
from study.services.presentation import build_question_display
from study.tests.helpers import make_question

pytestmark = pytest.mark.django_db


def test_single_choice_grading(category):
    question = make_question(category=category, qtype=QuestionType.SINGLE)
    assert correct_option_labels(question) == ["A"]
    assert grade_objective(question, {"choice": "A"}) is True
    assert grade_objective(question, {"choice": "B"}) is False
    assert grade_objective(question, {}) is False
    assert response_is_empty(question, {}) is True


def test_multiple_choice_requires_exact_match(category):
    question = make_question(category=category, qtype=QuestionType.MULTIPLE)
    assert grade_objective(question, {"choices": ["A", "B"]}) is True
    assert grade_objective(question, {"choices": ["B", "A"]}) is True
    assert grade_objective(question, {"choices": ["A"]}) is False
    assert grade_objective(question, {"choices": ["A", "B", "C"]}) is False
    assert grade_objective(question, {"choices": []}) is False


def test_true_false_grading(category):
    question = make_question(category=category, qtype=QuestionType.TRUE_FALSE, tf_answer="F")
    assert grade_objective(question, {"value": "F"}) is True
    assert grade_objective(question, {"value": "T"}) is False
    assert grade_objective(question, {}) is False


def test_fill_grading_ignores_case_and_outer_spaces(category):
    question = make_question(
        category=category,
        qtype=QuestionType.FILL,
        blanks=["北京|Beijing", "上海"],
    )
    assert normalize_fill_answer("  BeiJing ") == "beijing"
    assert grade_objective(question, {"blanks": ["beijing", " 上海 "]}) is True
    assert grade_objective(question, {"blanks": ["北京", "北京"]}) is False
    assert grade_objective(question, {"blanks": ["北京"]}) is False
    assert grade_objective(question, {"blanks": ["", ""]}) is False


def test_short_answer_is_never_auto_graded(category):
    question = make_question(
        category=category,
        qtype=QuestionType.SHORT,
        reference_answer="独立参考答案",
    )
    assert grade_objective(question, {"text": "任意内容"}) is False
    assert response_is_empty(question, {"text": "", "images": []}) is True
    assert response_is_empty(question, {"text": "", "images": ["/media/answers/a.png"]}) is False
    assert response_is_empty(question, {"text": "文字"}) is False


def test_question_display_hides_answers_until_revealed(category):
    question = make_question(
        category=category,
        qtype=QuestionType.SINGLE,
        stem="独特题干文本",
        explanation="独特解析文本",
    )
    hidden = build_question_display(question, {"choice": "A"}, reveal=False)
    assert "独特题干文本" in hidden["stem_html"]
    assert hidden["explanation_html"] == ""
    assert hidden["correct_answer_text"] == ""
    assert all(option["is_correct"] is False for option in hidden["options"])

    revealed = build_question_display(question, {"choice": "A"}, reveal=True)
    assert "独特解析文本" in revealed["explanation_html"]
    assert revealed["correct_answer_text"] == "A"
    assert [option["is_correct"] for option in revealed["options"]] == [True, False]


def test_short_answer_display_hides_reference_until_revealed(category):
    question = make_question(
        category=category,
        qtype=QuestionType.SHORT,
        reference_answer="独特参考答案",
    )
    hidden = build_question_display(question, {"text": "我的回答"}, reveal=False)
    assert hidden["reference_answer_html"] == ""
    revealed = build_question_display(question, {"text": "我的回答"}, reveal=True)
    assert "独特参考答案" in revealed["reference_answer_html"]
    assert revealed["short_text"] == "我的回答"
