from __future__ import annotations

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet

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

admin.site.site_header = "刷题小站管理"
admin.site.site_title = "刷题小站"
admin.site.index_title = "题库与试卷管理"


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "order", "question_count", "created_at")
    search_fields = ("name",)
    ordering = ("order", "name")
    list_editable = ("order",)

    @admin.display(description="题目数")
    def question_count(self, obj):
        return obj.questions.count()


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ("name", "question_count", "created_at")
    search_fields = ("name",)
    ordering = ("name",)

    @admin.display(description="题目数")
    def question_count(self, obj):
        return obj.questions.count()


class ChoiceOptionInlineForm(forms.ModelForm):
    class Meta:
        model = ChoiceOption
        fields = ("label", "text", "is_correct", "order")
        widgets = {
            "text": forms.Textarea(
                attrs={
                    "rows": 3,
                    "class": "vTextField admin-markdown",
                    "placeholder": "选项内容，支持 Markdown 和图片",
                }
            ),
        }

    def clean_label(self):
        label = (self.cleaned_data.get("label") or "").strip().upper()
        if label and label not in "ABCDEF":
            raise ValidationError("选项标号只能是 A-F。")
        return label


def _active_inline_forms(formset):
    active = []
    for form in formset.forms:
        data = getattr(form, "cleaned_data", None)
        if not data or data.get("DELETE"):
            continue
        if not form.instance.pk and not form.has_changed():
            continue
        active.append(form)
    return active


class ChoiceOptionInlineFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if getattr(self.instance, "type", None) not in {
            QuestionType.SINGLE,
            QuestionType.MULTIPLE,
        }:
            return
        option_forms = _active_inline_forms(self)
        if len(option_forms) < 2:
            raise ValidationError("选择题至少需要设置 2 个选项。")
        correct_count = sum(1 for form in option_forms if form.cleaned_data.get("is_correct"))
        if self.instance.type == QuestionType.SINGLE and correct_count != 1:
            raise ValidationError("单选题必须恰好设置 1 个正确选项。")
        if self.instance.type == QuestionType.MULTIPLE and correct_count < 2:
            raise ValidationError("多选题至少需要设置 2 个正确选项。")


class ChoiceOptionInline(admin.TabularInline):
    model = ChoiceOption
    form = ChoiceOptionInlineForm
    formset = ChoiceOptionInlineFormSet
    extra = 1
    fields = ("label", "text", "is_correct", "order")
    ordering = ("order", "label")
    verbose_name = "选项"
    verbose_name_plural = "选项（单选/多选题填写；正确答案请勾选）"


class FillBlankInlineFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if getattr(self.instance, "type", None) != QuestionType.FILL:
            return
        blank_forms = _active_inline_forms(self)
        if not blank_forms:
            raise ValidationError("填空题至少需要设置 1 个空。")
        for form in blank_forms:
            if not (form.cleaned_data.get("answers") or "").strip():
                raise ValidationError("每个空的答案不能为空。")


class FillBlankInline(admin.TabularInline):
    model = FillBlank
    formset = FillBlankInlineFormSet
    extra = 1
    fields = ("order", "answers")
    ordering = ("order", "id")
    verbose_name = "填空"
    verbose_name_plural = "填空（填空题填写；同一空多个答案用 | 分隔）"


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = (
        "stem_preview",
        "type",
        "category",
        "tag_names",
        "is_active",
        "updated_at",
    )
    list_display_links = ("stem_preview",)
    list_filter = ("type", "category", "tags", "is_active")
    list_select_related = ("category",)
    search_fields = ("stem", "explanation", "reference_answer")
    ordering = ("-updated_at",)
    list_per_page = 50
    save_on_top = True
    filter_horizontal = ("tags",)
    readonly_fields = ("created_at", "updated_at")
    inlines = [ChoiceOptionInline, FillBlankInline]
    actions = ("deactivate_selected", "activate_selected")
    fieldsets = (
        (
            "题目内容",
            {
                "fields": (
                    "type",
                    "category",
                    "tags",
                    "stem",
                    "tf_answer",
                    "reference_answer",
                    "explanation",
                    "is_active",
                )
            },
        ),
        ("时间", {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )

    class Media:
        css = {"all": ("study/css/admin.css",)}
        js = ("study/js/admin_markdown.js",)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("tags", "options", "blanks")

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name in {"stem", "explanation", "reference_answer"}:
            kwargs["widget"] = forms.Textarea(
                attrs={
                    "rows": 9,
                    "class": "vLargeTextField admin-markdown",
                }
            )
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    @admin.display(description="题干", ordering="stem")
    def stem_preview(self, obj):
        return obj.stem[:50] + ("…" if len(obj.stem) > 50 else "")

    @admin.display(description="标签")
    def tag_names(self, obj):
        return "、".join(tag.name for tag in obj.tags.all())

    def has_delete_permission(self, request, obj=None):
        # Questions are referenced by attempts and papers; allow deactivation
        # from the list actions instead of a hard delete.
        return False

    def delete_queryset(self, request, queryset):
        queryset.update(is_active=False)

    def delete_model(self, request, obj):
        obj.is_active = False
        obj.save(update_fields=["is_active"])

    @admin.action(description="停用所选题目")
    def deactivate_selected(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f"已停用 {updated} 道题目。")

    @admin.action(description="启用所选题目")
    def activate_selected(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f"已启用 {updated} 道题目。")


class PaperItemInline(admin.TabularInline):
    model = PaperItem
    extra = 1
    fields = ("question", "order", "points")
    ordering = ("order", "id")
    autocomplete_fields = ("question",)
    verbose_name = "题目"
    verbose_name_plural = "试卷题目（请设置顺序和分值；同一套试卷不能重复添加同一题）"


@admin.register(Paper)
class PaperAdmin(admin.ModelAdmin):
    list_display = ("title", "duration_minutes", "question_count", "total_points", "updated_at")
    search_fields = ("title", "description")
    inlines = [PaperItemInline]
    save_on_top = True
    fieldsets = (
        ("试卷信息", {"fields": ("title", "description", "duration_minutes")}),
        ("时间", {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )
    readonly_fields = ("created_at", "updated_at")

    class Media:
        css = {"all": ("study/css/admin.css",)}

    @admin.display(description="题目数")
    def question_count(self, obj):
        return obj.items.count()

    @admin.display(description="总分")
    def total_points(self, obj):
        return sum(item.points for item in obj.items.all())

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("items")
