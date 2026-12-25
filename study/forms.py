from __future__ import annotations

from django import forms

from study.models import Category, PracticeSession, QuestionType, Tag


class PracticeSetupForm(forms.Form):
    source = forms.ChoiceField(
        label="题目来源",
        choices=PracticeSession.Source.choices,
        initial=PracticeSession.Source.BANK,
        widget=forms.RadioSelect,
    )
    category = forms.ModelChoiceField(
        label="分类",
        queryset=Category.objects.all(),
        required=False,
        empty_label="全部分类",
    )
    tags = forms.ModelMultipleChoiceField(
        label="标签",
        queryset=Tag.objects.all(),
        required=False,
        widget=forms.SelectMultiple(attrs={"size": 4}),
        help_text="按住 Ctrl / ⌘ 可多选；留空表示不限标签。",
    )
    types = forms.MultipleChoiceField(
        label="题型",
        choices=QuestionType.choices,
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "至少选择一种题型。"},
    )
    mode = forms.ChoiceField(
        label="练习模式",
        choices=PracticeSession.Mode.choices,
        initial=PracticeSession.Mode.SEQUENTIAL,
        widget=forms.RadioSelect,
    )
    limit = forms.IntegerField(
        label="本轮题量",
        min_value=1,
        max_value=5000,
        required=False,
        help_text="留空表示练习当前筛选条件下的全部题目。",
        widget=forms.NumberInput(attrs={"placeholder": "全部", "min": 1, "max": 5000}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound and "types" not in self.initial:
            self.initial["types"] = [value for value, _ in QuestionType.choices]
