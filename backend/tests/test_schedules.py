"""일정 캘린더 API (API 명세 v0.4 4.4). 고른 프로젝트 기준. 보기·추가는 누구나, 수정·삭제는 등록한 사람만."""

import datetime as dt
from unittest import mock

import pytest
from rest_framework.test import APIClient

from members.models import Project
from schedules.models import Schedule

PID = 1515083


@pytest.fixture(autouse=True)
def project(db, settings):
    settings.GITLAB_PROJECT_ID = PID
    return Project.objects.create(pk=PID, path="tjdgus1947/final-pjt", web_url="https://lab/x")


def login(member):
    c = APIClient()
    c.force_authenticate(user=member.user)
    return c


def make(member, day, title="회의", time=None, **kw):
    kw.setdefault("project", Project.objects.get(pk=PID))
    return Schedule.objects.create(date=dt.date(2026, 12, day), time=time, title=title, created_by=member, **kw)


@pytest.mark.django_db
def test_schedules_require_login(client):
    assert client.get("/api/schedules").status_code == 401
    assert client.post("/api/schedules", {}, format="json").status_code == 401


@pytest.mark.django_db
def test_create_and_shape(eunah):
    body = {"date": "2026-12-18", "time": "15:00", "title": "  확장 범위 회의 ", "type": "event", "memo": ""}
    res = login(eunah).post("/api/schedules", body, format="json")
    assert res.status_code == 201, res.json()
    got = res.json()
    assert set(got) == {"id", "date", "end_date", "time", "end_time", "title", "type", "memo", "created_by", "created_at",
                        "updated_at", "can_edit"}
    assert (got["date"], got["time"], got["title"], got["type"], got["memo"]) == (
        "2026-12-18", "15:00", "확장 범위 회의", "event", None)
    assert got["created_by"] == {"member_id": eunah.id, "name": "은아", "roles": ["backend"], "mm_username": "dmsdk702"}
    assert got["created_at"].endswith("Z") and got["can_edit"] is True
    assert Schedule.objects.get().created_by == eunah


@pytest.mark.django_db
def test_create_defaults_all_day_event(eunah):
    got = login(eunah).post("/api/schedules", {"date": "2026-12-16", "title": "MVP 마감"}, format="json").json()
    assert (got["time"], got["type"], got["memo"]) == (None, "event", None)


@pytest.mark.django_db
def test_create_with_end_time(eunah):
    body = {"date": "2026-12-18", "time": "15:00", "end_time": "16:30", "title": "회의"}
    got = login(eunah).post("/api/schedules", body, format="json").json()
    assert (got["time"], got["end_time"]) == ("15:00", "16:30")
    assert Schedule.objects.get().end_time == dt.time(16, 30)


@pytest.mark.django_db
def test_create_multi_day(eunah):
    """여러 날 일정: 끝나는 날이 뒤면 끝나는 시간이 시작 시간보다 일러도 된다. 같은 날을 고르면 하루짜리로 비운다."""
    c = login(eunah)
    body = {"date": "2026-12-18", "end_date": "2026-12-20", "time": "15:00", "end_time": "10:00", "title": "워크숍"}
    got = c.post("/api/schedules", body, format="json").json()
    assert (got["date"], got["end_date"], got["time"], got["end_time"]) == ("2026-12-18", "2026-12-20", "15:00", "10:00")
    same = c.post("/api/schedules", {"date": "2026-12-18", "end_date": "2026-12-18", "title": "회의"}, format="json").json()
    assert same["end_date"] is None


@pytest.mark.django_db
def test_list_includes_multi_day_from_last_month(eunah):
    """앞 달에 시작해 이번 달까지 걸친 일정도 이번 달 목록에 나온다."""
    Schedule.objects.create(date=dt.date(2026, 11, 29), end_date=dt.date(2026, 12, 2), title="걸침", created_by=eunah,
                            project_id=PID)
    Schedule.objects.create(date=dt.date(2026, 11, 20), end_date=dt.date(2026, 11, 30), title="11월만", created_by=eunah,
                            project_id=PID)
    rows = login(eunah).get("/api/schedules?month=2026-12").json()["schedules"]
    assert [r["title"] for r in rows] == ["걸침"]


@pytest.mark.django_db
@pytest.mark.parametrize("bad", [
    {"date": "2026-13-01", "title": "x"},
    {"date": "2026-12-01", "title": "   "},
    {"date": "2026-12-01", "title": "x" * 101},
    {"date": "2026-12-01", "title": "x", "time": "3pm"},
    {"date": "2026-12-01", "title": "x", "type": "meeting"},
    {"date": "2026-12-01", "title": "x", "end_time": "16:00"},
    {"date": "2026-12-01", "title": "x", "time": "16:00", "end_time": "15:00"},
    {"date": "2026-12-01", "title": "x", "time": "16:00", "end_time": "16:00"},
    {"date": "2026-12-01", "title": "x", "memo": "m" * 501},
    {"date": "2026-12-05", "end_date": "2026-12-04", "title": "x"},
    {"date": "2026-12-05", "end_date": "12/06", "title": "x"},
    {"title": "x"},
])
def test_create_validation(eunah, bad):
    res = login(eunah).post("/api/schedules", bad, format="json")
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "validation_error"


@pytest.mark.django_db
def test_list_month_order_and_can_edit(eunah, sunghyun):
    """팀 전체가 같은 목록을 본다. can_edit만 사람마다 다르다."""
    late = make(eunah, 18, "오후 회의", dt.time(15))
    early = make(sunghyun, 18, "아침 회의", dt.time(9))
    all_day = make(sunghyun, 18, "발표 준비")
    first = make(eunah, 2, "킥오프")
    Schedule.objects.create(date=dt.date(2027, 1, 1), title="다음 달", created_by=eunah, project_id=PID)

    for me, mine in ((eunah, {late.id, first.id}), (sunghyun, {early.id, all_day.id})):
        rows = login(me).get("/api/schedules?month=2026-12").json()["schedules"]
        assert [r["id"] for r in rows] == [first.id, all_day.id, early.id, late.id]
        assert {r["id"] for r in rows if r["can_edit"]} == mine


@pytest.mark.django_db
def test_list_defaults_to_this_month_in_korea(eunah):
    make(eunah, 1, "12월 첫날")
    # 한국 12/1 00:30 = UTC 11/30 15:30. 한국 기준이라 12월이 나와야 한다
    kst_now = dt.datetime(2026, 12, 1, 0, 30, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    with mock.patch("schedules.views.datetime") as fake:
        fake.now.side_effect = lambda tz=None: kst_now.astimezone(tz)
        rows = login(eunah).get("/api/schedules").json()["schedules"]
    assert [r["title"] for r in rows] == ["12월 첫날"]


@pytest.mark.django_db
@pytest.mark.parametrize("month", ["2026-13", "2026-1", "202612", "abc"])
def test_list_bad_month(eunah, month):
    assert login(eunah).get(f"/api/schedules?month={month}").status_code == 400


@pytest.mark.django_db
def test_owner_can_replace_and_delete(eunah):
    s = make(eunah, 18, "회의", dt.time(15), memo="메모")
    c = login(eunah)
    res = c.put(f"/api/schedules/{s.id}", {"date": "2026-12-19", "title": "회의 (미룸)"}, format="json")
    assert res.status_code == 200, res.json()
    # 통째로 바꾸기: 안 보낸 time·memo는 비워진다
    assert (res.json()["date"], res.json()["time"], res.json()["memo"]) == ("2026-12-19", None, None)

    assert c.delete(f"/api/schedules/{s.id}").status_code == 204
    assert not Schedule.objects.exists()


@pytest.mark.django_db
def test_others_cannot_edit_or_delete(eunah, sunghyun):
    s = make(eunah, 18, "은아 회의")
    c = login(sunghyun)
    for res in (c.put(f"/api/schedules/{s.id}", {"date": "2026-12-18", "title": "바꿈"}, format="json"),
                c.delete(f"/api/schedules/{s.id}")):
        assert res.status_code == 403
        assert res.json()["error"] == {"code": "forbidden", "message": "본인이 올린 일정만 고칠 수 있어요.",
                                       "details": None}
    s.refresh_from_db()
    assert s.title == "은아 회의"


@pytest.mark.django_db
def test_missing_schedule(eunah):
    c = login(eunah)
    assert c.put("/api/schedules/999", {"date": "2026-12-18", "title": "x"}, format="json").status_code == 404
    assert c.delete("/api/schedules/999").status_code == 404
