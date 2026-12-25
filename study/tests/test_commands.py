from __future__ import annotations

import io
from contextlib import redirect_stdout

import pytest
from django.core.management import call_command

from study.models import Paper, Question

pytestmark = pytest.mark.django_db


def test_seed_demo_creates_sample_bank_once():
    first = io.StringIO()
    with redirect_stdout(first):
        call_command("seed_demo")
    assert Question.objects.count() == 7
    assert Paper.objects.filter(title="示例模拟卷").count() == 1

    second = io.StringIO()
    with redirect_stdout(second):
        call_command("seed_demo")
    assert Question.objects.count() == 7
    assert Paper.objects.filter(title="示例模拟卷").count() == 1
