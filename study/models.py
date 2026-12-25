from __future__ import annotations

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class QuestionType(models.TextChoices):
    SINGLE = "single", "单选题"
    MULTIPLE = "multiple", "多选题"
    TRUE_FALSE = "true_false", "判断题"
    FILL = "fill", "填空题"
    SHORT = "short", "简答题"


class TrueFalseValue(models.TextChoices):
    TRUE = "T", "对"
    FALSE = "F", "错"


class QuestionQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class Category(models.Model):
    name = models.CharField("名称", max_length=80, unique=True)
    order = models.PositiveIntegerField("排序", default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "分类"
        verbose_name_plural = "分类"

    def __str__(self):
        return self.name


class Tag(models.Model):
    name = models.CharField("名称", max_length=60, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "标签"
        verbose_name_plural = "标签"

    def __str__(self):
        return self.name


class Question(models.Model):
    type = models.CharField("题型", max_length=20, choices=QuestionType.choices, db_index=True)
    stem = models.TextField("题干", help_text="支持 Markdown；图片使用 ![](/media/...) 引用")
    explanation = models.TextField("解析", blank=True, help_text="支持 Markdown；可为空")
    reference_answer = models.TextField(
        "参考答案",
        blank=True,
        help_text="简答题使用；支持 Markdown 和图片",
    )
    tf_answer = models.CharField(
        "判断题答案",
        max_length=1,
        choices=TrueFalseValue.choices,
        blank=True,
        help_text="仅判断题需要填写",
    )
    category = models.ForeignKey(
        Category,
        verbose_name="分类",
        on_delete=models.PROTECT,
        related_name="questions",
    )
    tags = models.ManyToManyField(Tag, verbose_name="标签", blank=True, related_name="questions")
    is_active = models.BooleanField("启用", default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = QuestionQuerySet.as_manager()

    class Meta:
        ordering = ["id"]
        verbose_name = "题目"
        verbose_name_plural = "题目"
        indexes = [
            models.Index(fields=["type", "is_active"]),
            models.Index(fields=["category", "is_active"]),
        ]

    def __str__(self):
        return f"[{self.get_type_display()}] {self.stem[:40]}"

    def clean(self):
        errors = {}
        if not (self.stem or "").strip():
            errors["stem"] = "题干不能为空。"
        if self.type == QuestionType.SHORT and not (self.reference_answer or "").strip():
            errors["reference_answer"] = "简答题需要填写参考答案。"
        if self.type == QuestionType.TRUE_FALSE and self.tf_answer not in {
            TrueFalseValue.TRUE,
            TrueFalseValue.FALSE,
        }:
            errors["tf_answer"] = "判断题需要选择正确答案。"
        if errors:
            raise ValidationError(errors)

    @property
    def is_choice(self) -> bool:
        return self.type in {QuestionType.SINGLE, QuestionType.MULTIPLE}


class ChoiceOption(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="options")
    label = models.CharField("选项", max_length=1)
    text = models.TextField("内容", help_text="支持 Markdown")
    is_correct = models.BooleanField("正确答案", default=False)
    order = models.PositiveIntegerField("排序", default=0)

    class Meta:
        ordering = ["order", "label"]
        verbose_name = "选项"
        verbose_name_plural = "选项"
        constraints = [
            models.UniqueConstraint(fields=["question", "label"], name="unique_option_label_per_question")
        ]

    def __str__(self):
        return f"{self.label}. {self.text[:30]}"


class FillBlank(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="blanks")
    order = models.PositiveIntegerField("序号", default=0)
    answers = models.TextField(
        "可接受答案",
        help_text="同一空有多个可接受写法时用 | 分隔，例如：北京|Beijing",
    )

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "填空"
        verbose_name_plural = "填空"

    def __str__(self):
        return f"第 {self.order} 空: {self.answers[:30]}"

    def accepted_answers(self) -> list[str]:
        return [item.strip() for item in self.answers.split("|") if item.strip()]


class PracticeSession(models.Model):
    class Source(models.TextChoices):
        BANK = "bank", "题库"
        WRONGBOOK = "wrongbook", "错题本"
        FAVORITES = "favorites", "收藏"

    class Mode(models.TextChoices):
        SEQUENTIAL = "sequential", "顺序"
        RANDOM = "random", "随机"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="practice_sessions",
    )
    source = models.CharField("来源", max_length=20, choices=Source.choices, default=Source.BANK)
    mode = models.CharField("模式", max_length=20, choices=Mode.choices, default=Mode.SEQUENTIAL)
    question_ids = models.JSONField("题目顺序", default=list)
    current_index = models.PositiveIntegerField("当前位置", default=0)
    filters = models.JSONField("筛选条件", default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "练习会话"
        verbose_name_plural = "练习会话"

    def __str__(self):
        return f"{self.user} {self.get_source_display()} {self.current_index}/{self.total_questions}"

    @property
    def total_questions(self) -> int:
        return len(self.question_ids or [])

    @property
    def is_complete(self) -> bool:
        return self.current_index >= self.total_questions

    @property
    def current_question_id(self) -> int | None:
        if self.is_complete:
            return None
        return self.question_ids[self.current_index]


class PracticeAttempt(models.Model):
    session = models.ForeignKey(PracticeSession, on_delete=models.CASCADE, related_name="attempts")
    question = models.ForeignKey(Question, on_delete=models.PROTECT, related_name="practice_attempts")
    response = models.JSONField("作答", default=dict)
    is_correct = models.BooleanField("正确", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    graded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "练习作答"
        verbose_name_plural = "练习作答"
        constraints = [
            models.UniqueConstraint(fields=["session", "question"], name="unique_answer_per_practice_session")
        ]

    def __str__(self):
        return f"练习作答 #{self.session_id} / 题目 #{self.question_id}"


class WrongBookEntry(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="wrongbook_entries",
    )
    question = models.ForeignKey(Question, on_delete=models.PROTECT, related_name="wrongbook_entries")
    wrong_count = models.PositiveIntegerField("答错次数", default=1)
    first_wrong_at = models.DateTimeField(auto_now_add=True)
    last_wrong_at = models.DateTimeField(default=timezone.now)
    last_correct_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-last_wrong_at"]
        verbose_name = "错题"
        verbose_name_plural = "错题"
        constraints = [
            models.UniqueConstraint(fields=["user", "question"], name="unique_wrongbook_entry")
        ]

    def __str__(self):
        return f"{self.user} 的错题 #{self.question_id}"


class Favorite(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="favorites",
    )
    question = models.ForeignKey(Question, on_delete=models.PROTECT, related_name="favorites")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "收藏"
        verbose_name_plural = "收藏"
        constraints = [
            models.UniqueConstraint(fields=["user", "question"], name="unique_favorite_entry")
        ]

    def __str__(self):
        return f"{self.user} 的收藏 #{self.question_id}"


class Paper(models.Model):
    title = models.CharField("试卷名称", max_length=200)
    description = models.TextField("说明", blank=True)
    duration_minutes = models.PositiveIntegerField("考试时长（分钟）", default=60)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        verbose_name = "试卷"
        verbose_name_plural = "试卷"

    def __str__(self):
        return self.title

    @property
    def total_points(self) -> int:
        return sum(item.points for item in self.items.all())

    @property
    def question_count(self) -> int:
        return self.items.count()


class PaperItem(models.Model):
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name="items")
    question = models.ForeignKey(Question, on_delete=models.PROTECT, related_name="paper_items")
    order = models.PositiveIntegerField("顺序", default=1)
    points = models.PositiveIntegerField("分值", default=1)

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "试卷题目"
        verbose_name_plural = "试卷题目"
        constraints = [
            models.UniqueConstraint(fields=["paper", "question"], name="unique_question_per_paper")
        ]

    def __str__(self):
        return f"{self.paper.title} #{self.order}"


class ExamSession(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="exam_sessions",
    )
    paper = models.ForeignKey(
        Paper,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sessions",
    )
    title = models.CharField("试卷名称", max_length=200)
    duration_minutes = models.PositiveIntegerField("考试时长（分钟）")
    started_at = models.DateTimeField(auto_now_add=True)
    deadline_at = models.DateTimeField("截止时间")
    current_order = models.PositiveIntegerField("当前题号", default=1)
    submitted_at = models.DateTimeField(null=True, blank=True)
    timed_out = models.BooleanField("超时自动交卷", default=False)
    total_points = models.PositiveIntegerField("总分", default=0)

    class Meta:
        ordering = ["-started_at"]
        verbose_name = "考试记录"
        verbose_name_plural = "考试记录"

    def __str__(self):
        return f"{self.title} ({self.user})"

    @property
    def is_submitted(self) -> bool:
        return self.submitted_at is not None

    @property
    def earned_points(self) -> int:
        return sum(
            item.points
            for item in self.items.all()
            if item.is_correct is True
        )

    @property
    def pending_self_assessment_count(self) -> int:
        return sum(1 for item in self.items.all() if item.is_correct is None)

    @property
    def question_count(self) -> int:
        return self.items.count()


class ExamItem(models.Model):
    session = models.ForeignKey(ExamSession, on_delete=models.CASCADE, related_name="items")
    question = models.ForeignKey(Question, on_delete=models.PROTECT, related_name="exam_items")
    order = models.PositiveIntegerField("题号")
    points = models.PositiveIntegerField("分值", default=1)
    response = models.JSONField("作答", default=dict, blank=True)
    is_correct = models.BooleanField("正确", null=True, blank=True)
    self_assessed_at = models.DateTimeField("自评时间", null=True, blank=True)
    graded_at = models.DateTimeField("判分时间", null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order"]
        verbose_name = "考试题目"
        verbose_name_plural = "考试题目"
        constraints = [
            models.UniqueConstraint(fields=["session", "order"], name="unique_order_per_exam"),
            models.UniqueConstraint(fields=["session", "question"], name="unique_question_per_exam"),
        ]

    def __str__(self):
        return f"考试 #{self.session_id} 第 {self.order} 题"


class ImportBatch(models.Model):
    class Status(models.TextChoices):
        PREVIEW = "preview", "待确认"
        IMPORTED = "imported", "已导入"
        CANCELLED = "cancelled", "已取消"
        FAILED = "failed", "失败"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="import_batches",
    )
    filename = models.CharField("文件名", max_length=255)
    status = models.CharField("状态", max_length=20, choices=Status.choices, default=Status.PREVIEW)
    total_rows = models.PositiveIntegerField("题目行数", default=0)
    imported_count = models.PositiveIntegerField("已导入数量", default=0)
    error_count = models.PositiveIntegerField("错误数量", default=0)
    errors = models.JSONField("错误明细", default=list, blank=True)
    summary = models.JSONField("统计", default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    imported_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "导入记录"
        verbose_name_plural = "导入记录"

    def __str__(self):
        return f"{self.filename} ({self.get_status_display()})"


class LoginThrottle(models.Model):
    client_key = models.CharField(max_length=128, unique=True)
    failures = models.PositiveIntegerField(default=0)
    last_failure_at = models.DateTimeField(null=True, blank=True)
    locked_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "登录限流"
        verbose_name_plural = "登录限流"

    def __str__(self):
        return f"{self.client_key} ({self.failures} 次失败)"

    def is_locked(self, now=None) -> bool:
        now = now or timezone.now()
        return bool(self.locked_until and self.locked_until > now)

    def remaining_lock_seconds(self, now=None) -> int:
        now = now or timezone.now()
        if not self.locked_until or self.locked_until <= now:
            return 0
        return int((self.locked_until - now).total_seconds()) + 1
