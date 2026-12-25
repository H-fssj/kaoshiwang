from __future__ import annotations

import io

from PIL import Image

from study.models import (
    Category,
    ChoiceOption,
    FillBlank,
    Paper,
    PaperItem,
    Question,
    QuestionType,
    Tag,
)


def png_bytes(width: int = 120, height: int = 80) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (20, 120, 100)).save(buffer, format="PNG")
    return buffer.getvalue()


def make_question(
    *,
    category: Category,
    qtype: str = QuestionType.SINGLE,
    stem: str = "这是一道测试题吗？",
    explanation: str = "",
    reference_answer: str = "",
    tf_answer: str = "",
    options: list[tuple[str, str, bool]] | None = None,
    blanks: list[str] | None = None,
    tags: list[str] | None = None,
    is_active: bool = True,
) -> Question:
    if qtype == QuestionType.SINGLE and options is None:
        options = [("A", "正确选项", True), ("B", "错误选项", False)]
    if qtype == QuestionType.MULTIPLE and options is None:
        options = [("A", "选项 A", True), ("B", "选项 B", True), ("C", "选项 C", False)]
    if qtype == QuestionType.TRUE_FALSE and not tf_answer:
        tf_answer = "T"
    if qtype == QuestionType.FILL and blanks is None:
        blanks = ["北京|Beijing", "上海"]
    if qtype == QuestionType.SHORT and not reference_answer:
        reference_answer = "这是参考答案。"

    question = Question.objects.create(
        type=qtype,
        stem=stem,
        explanation=explanation,
        reference_answer=reference_answer,
        tf_answer=tf_answer,
        category=category,
        is_active=is_active,
    )
    if options:
        ChoiceOption.objects.bulk_create(
            [
                ChoiceOption(
                    question=question,
                    label=label,
                    text=text,
                    is_correct=is_correct,
                    order=index,
                )
                for index, (label, text, is_correct) in enumerate(options, start=1)
            ]
        )
    if blanks:
        FillBlank.objects.bulk_create(
            [
                FillBlank(question=question, order=index, answers=value)
                for index, value in enumerate(blanks, start=1)
            ]
        )
    for tag_name in tags or []:
        tag, _ = Tag.objects.get_or_create(name=tag_name)
        question.tags.add(tag)
    return question


def make_paper(
    *,
    items: list[tuple[Question, int]],
    title: str = "模拟测试",
    duration_minutes: int = 30,
    description: str = "测试试卷",
) -> Paper:
    paper = Paper.objects.create(
        title=title,
        description=description,
        duration_minutes=duration_minutes,
    )
    PaperItem.objects.bulk_create(
        [
            PaperItem(paper=paper, question=question, order=index, points=points)
            for index, (question, points) in enumerate(items, start=1)
        ]
    )
    return paper


def start_practice(
    client,
    *,
    source: str = "bank",
    mode: str = "sequential",
    types: list[str] | None = None,
    **extra,
):
    data = {
        "source": source,
        "mode": mode,
        "types": types or [value for value, _ in QuestionType.choices],
    }
    data.update(extra)
    return client.post("/practice/", data)
