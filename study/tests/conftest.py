from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from study.models import Category


@pytest.fixture
def owner(db):
    user_model = get_user_model()
    return user_model.objects.create_superuser(
        username="owner",
        email="owner@example.com",
        password="TestPass123!",
    )


@pytest.fixture
def logged_client(owner):
    client = Client()
    client.force_login(owner)
    return client


@pytest.fixture
def category(db):
    return Category.objects.create(name="测试分类")
