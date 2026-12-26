"""팀 전체 진행 (API 명세 v0.3 4.3). GitLab 마일스톤 조회 + 5분 캐시. GitLab은 가짜로 바꾼다."""

from unittest import mock

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from members.models import Project
from progress import gitlab

MILESTONES = [
    {"id": 3, "title": "MVP 완성", "due_date": "2026-12-16", "web_url": "https://lab/m/3"},
    {"id": 4, "title": "확장", "due_date": "2026-12-21", "web_url": "https://lab/m/4"},
    {"id": 5, "title": "MVP 리허설", "due_date": None, "web_url": "https://lab/m/5"},
]
COUNTS = {"MVP 완성": (17, 22), "확장": (0, 6), "MVP 리허설": (1, 2)}


def fake_get(path, params=None, project=None):
    if path == "/milestones":
        return MILESTONES
    closed, total = COUNTS[params["milestone"]]
    return {"statistics": {"counts": {"all": total, "closed": closed, "opened": total - closed}}}


@pytest.fixture(autouse=True)
def gitlab_on(settings, db):
    settings.GITLAB_API_TOKEN, settings.GITLAB_PROJECT_ID = "t", 1515083
    Project.objects.create(pk=1515083, path="tjdgus1947/final-pjt", web_url="https://lab/x")
    cache.clear()
    yield
    cache.clear()


def login(member):
    c = APIClient()
    c.force_authenticate(user=member.user)
    return c


@pytest.mark.django_db
def test_requires_login(client):
    assert client.get("/api/progress/milestones").status_code == 401


@pytest.mark.django_db
def test_milestones_and_primary(eunah):
    with mock.patch.object(gitlab, "_get", side_effect=fake_get):
        body = login(eunah).get("/api/progress/milestones").json()
    assert body["milestones"][0] == {"id": 3, "title": "MVP 완성", "due_date": "2026-12-16", "closed_issues": 17,
                                     "total_issues": 22, "web_url": "https://lab/m/3"}
    # MVP로 시작하는 것 중 마감이 가장 가까운 것 (마감 없는 것은 뒤로)
    assert body["primary_milestone_id"] == 3


@pytest.mark.django_db
def test_cached_for_five_minutes(eunah):
    c = login(eunah)
    with mock.patch.object(gitlab, "_get", side_effect=fake_get) as get:
        c.get("/api/progress/milestones")
        calls = get.call_count
        c.get("/api/progress/milestones")
    assert get.call_count == calls  # 두 번째는 GitLab에 안 감


@pytest.mark.django_db
def test_no_mvp_milestone(eunah):
    with mock.patch.object(gitlab, "_get", side_effect=lambda p, q=None, project=None: [] if p == "/milestones" else None):
        assert login(eunah).get("/api/progress/milestones").json() == {"milestones": [], "primary_milestone_id": None}


@pytest.mark.django_db
def test_gitlab_failure_returns_empty_and_is_not_cached(eunah, settings):
    c = login(eunah)
    with mock.patch.object(gitlab, "_get", side_effect=gitlab.GitLabError("down")):
        assert c.get("/api/progress/milestones").json() == {"milestones": [], "primary_milestone_id": None}
    with mock.patch.object(gitlab, "_get", side_effect=fake_get):
        assert c.get("/api/progress/milestones").json()["primary_milestone_id"] == 3  # 다음 요청에 다시 시도

    cache.clear()
    settings.GITLAB_API_TOKEN = ""
    assert c.get("/api/progress/milestones").json()["milestones"] == []  # 토큰이 없으면 조회하지 않음
