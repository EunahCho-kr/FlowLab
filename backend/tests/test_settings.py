import pytest

from members.models import DetectionSettings, Member, NotificationSettings, Project, ProjectMember, Rule

PID = 1515083


@pytest.fixture
def project(db, settings):
    settings.GITLAB_PROJECT_ID = PID
    return Project.objects.create(pk=PID, path="tjdgus1947/final-pjt", web_url="https://lab/x")


@pytest.mark.django_db
def test_settings_require_login(client):
    for path in ["members", "thresholds", "notifications", "connections"]:
        assert client.get(f"/api/settings/{path}").status_code == 401


@pytest.mark.django_db
def test_rules_route_is_off_in_mvp(auth_client):
    """리뷰어 필요 규칙은 확장 (API 명세 v0.3 3장 "없앤 것")."""
    assert auth_client.get("/api/settings/rules").status_code == 404


# ---- 팀원 ----


@pytest.mark.django_db
def test_members_get(auth_client, eunah, sunghyun, project):
    rows = auth_client.get("/api/settings/members").json()["members"]
    assert [r["name"] for r in rows] == ["은아", "성현"]
    assert rows[1] == {
        "member_id": sunghyun.id,
        "name": "성현",
        "roles": ["frontend", "data"],
        "gitlab_username": "tjdgus1947",
        "mm_username": "tjdgus1947",
        "owned_paths": [],
        "is_active": True,
    }


@pytest.mark.django_db
def test_members_put_updates_creates_and_drops_from_project(auth_client, eunah, sunghyun, project):
    body = {
        "members": [
            {
                "member_id": eunah.id,
                "name": "은아",
                "roles": ["backend", "data"],
                "gitlab_username": "dmsdk702",
                "mm_username": "dmsdk702",
                "owned_paths": ["backend/"],
            },
            {
                "name": "백엔드 B",
                "roles": ["backend"],
                "gitlab_username": "demo-backend-b",
                "mm_username": None,
            },
        ]
    }
    res = auth_client.put("/api/settings/members", body, format="json")
    assert res.status_code == 200, res.json()
    rows = {r["gitlab_username"]: r for r in res.json()["members"]}
    assert rows["dmsdk702"]["roles"] == ["backend", "data"]
    assert rows["dmsdk702"]["owned_paths"] == ["backend/"]
    assert rows["demo-backend-b"]["is_active"] is True
    # 빠진 팀원은 이 프로젝트에서만 빠진다 (v0.4). 지우지도, is_active를 끄지도 않는다
    assert "tjdgus1947" not in rows
    sunghyun.refresh_from_db()
    assert sunghyun.is_active is True
    assert not ProjectMember.objects.filter(project=project, member=sunghyun).exists()
    assert ProjectMember.objects.filter(project=project, member__gitlab_username="demo-backend-b").exists()
    assert Member.objects.count() == 3


@pytest.mark.django_db
def test_members_put_revives_dropped_member_by_gitlab_username(auth_client, eunah, sunghyun, project):
    sunghyun.is_active = False
    sunghyun.save()
    body = {
        "members": [
            {"member_id": eunah.id, "name": "은아", "roles": ["backend"], "gitlab_username": "dmsdk702"},
            {
                "name": "성현",
                "roles": ["frontend"],
                "gitlab_username": "tjdgus1947",
                "mm_username": "tjdgus1947",
            },
        ]
    }
    res = auth_client.put("/api/settings/members", body, format="json")
    assert res.status_code == 200, res.json()
    sunghyun.refresh_from_db()
    assert sunghyun.is_active is True
    assert Member.objects.count() == 2


@pytest.mark.django_db
def test_members_put_rejects_duplicates_and_unknown_role(auth_client, eunah, project):
    body = {
        "members": [
            {"name": "a", "roles": ["backend"], "gitlab_username": "same"},
            {"name": "b", "roles": ["designer"], "gitlab_username": "same"},
        ]
    }
    res = auth_client.put("/api/settings/members", body, format="json")
    assert res.status_code == 400
    err = res.json()["error"]
    assert err["code"] == "validation_error"
    assert "members" in err["details"]


@pytest.mark.django_db
def test_members_put_unknown_member_id(auth_client, eunah, project):
    body = {"members": [{"member_id": 999, "name": "a", "roles": [], "gitlab_username": "x"}]}
    assert auth_client.put("/api/settings/members", body, format="json").status_code == 400


# ---- 규칙 (확장: 라우트는 꺼 두고 뷰만 테스트) ----

rules_on = pytest.mark.urls("tests.urls_with_rules")


@rules_on
@pytest.mark.django_db
def test_rules_get(auth_client, rule):
    assert auth_client.get("/api/settings/rules").json() == {
        "rules": [
            {
                "id": rule.id,
                "patterns": ["docs/openapi.json"],
                "subtype": "api_breaking",
                "notify_roles": ["frontend"],
                "notify_all": False,
                "include_recent_worker": True,
                "notice_text": None,
                "enabled": True,
            }
        ]
    }


@rules_on
@pytest.mark.django_db
def test_rules_put_keeps_ids_creates_deletes_and_orders(auth_client, rule):
    other = Rule.objects.create(patterns=[".env.example"], subtype="env", notify_all=True)
    body = {
        "rules": [
            {
                "patterns": ["**/migrations/*.py"],
                "subtype": "db_migration",
                "notify_roles": [],
                "notify_all": True,
            },
            {
                "id": rule.id,
                "patterns": ["docs/openapi.json"],
                "subtype": "api_breaking",
                "notify_roles": ["frontend", "backend"],
                "include_recent_worker": True,
                "enabled": False,
            },
        ]
    }
    res = auth_client.put("/api/settings/rules", body, format="json")
    assert res.status_code == 200, res.json()
    rows = res.json()["rules"]
    assert [r["subtype"] for r in rows] == ["db_migration", "api_breaking"]  # 보낸 순서
    assert rows[1]["id"] == rule.id  # id 유지 (item_key)
    assert rows[1]["notify_roles"] == ["frontend", "backend"]
    assert rows[1]["enabled"] is False
    assert not Rule.objects.filter(pk=other.id).exists()


@rules_on
@pytest.mark.django_db
def test_rules_notify_all_clears_roles(auth_client):
    body = {
        "rules": [{"patterns": ["a"], "subtype": "env", "notify_roles": ["frontend"], "notify_all": True}]
    }
    rows = auth_client.put("/api/settings/rules", body, format="json").json()["rules"]
    assert rows[0]["notify_roles"] == []


@rules_on
@pytest.mark.django_db
def test_rules_need_someone_to_notify(auth_client):
    body = {"rules": [{"patterns": ["a"], "subtype": "env", "notify_roles": []}]}
    assert auth_client.put("/api/settings/rules", body, format="json").status_code == 400


@rules_on
@pytest.mark.django_db
def test_rules_reject_bad_subtype_and_empty_patterns(auth_client):
    body = {"rules": [{"patterns": [], "subtype": "nope", "notify_all": True, "notify_roles": []}]}
    res = auth_client.put("/api/settings/rules", body, format="json")
    assert res.status_code == 400


# ---- 기준값 · 알림 ----


@pytest.mark.django_db
def test_thresholds_defaults_and_put(auth_client, eunah):
    """MVP 4묶음 대기 시간 (판정규칙 v2.1 8장). 확장 칸은 안 나온다."""
    assert auth_client.get("/api/settings/thresholds").json() == {
        "review_wait_minutes": 1440,
        "comment_wait_minutes": 1440,
        "merge_wait_minutes": 1440,
        "issue_wait_minutes": 4320,
    }
    body = {**auth_client.get("/api/settings/thresholds").json(), "comment_wait_minutes": 60}
    res = auth_client.put("/api/settings/thresholds", body, format="json")
    assert res.status_code == 200
    s = DetectionSettings.load()
    assert s.comment_wait_minutes == 60
    assert s.updated_by == eunah


@pytest.mark.django_db
def test_thresholds_reject_zero(auth_client):
    body = {**auth_client.get("/api/settings/thresholds").json(), "review_wait_minutes": 0}
    assert auth_client.put("/api/settings/thresholds", body, format="json").status_code == 400


@pytest.mark.django_db
def test_notifications_get_put(auth_client, eunah, project):
    assert auth_client.get("/api/settings/notifications").json() == {
        "gap_alert_enabled": True,
        "cc_actor": True,
        "close_alert_enabled": True,
        "quiet_start": "22:00",
        "quiet_end": "08:00",
    }
    body = {
        "gap_alert_enabled": True,
        "cc_actor": False,
        "close_alert_enabled": True,
        "quiet_start": "23:30",
        "quiet_end": "07:00",
    }
    res = auth_client.put("/api/settings/notifications", body, format="json")
    assert res.status_code == 200
    assert res.json()["quiet_start"] == "23:30"
    assert NotificationSettings.objects.get(project=project).updated_by == eunah
    assert (
        auth_client.put(
            "/api/settings/notifications", {**body, "quiet_end": "7시"}, format="json"
        ).status_code
        == 400
    )


@pytest.mark.django_db
def test_notifications_are_per_project(auth_client, project):
    """알림 설정은 고른 프로젝트(X-Project-Id) 것만 읽고 쓴다 (12/22). 팀원이 아닌 프로젝트는 404."""
    other = Project.objects.create(pk=777, path="team-b/app", web_url="https://lab/b")
    off = {"gap_alert_enabled": False, "cc_actor": True, "close_alert_enabled": True,
           "quiet_start": "21:00", "quiet_end": "09:00"}
    res = auth_client.put("/api/settings/notifications", off, format="json", HTTP_X_PROJECT_ID="777")
    assert res.status_code == 200

    assert auth_client.get("/api/settings/notifications", HTTP_X_PROJECT_ID="777").json() == off
    mine = auth_client.get("/api/settings/notifications", HTTP_X_PROJECT_ID=str(PID)).json()
    assert mine["gap_alert_enabled"] is True and mine["quiet_start"] == "22:00"  # 다른 프로젝트는 그대로
    assert NotificationSettings.for_project(other.id).gap_alert_enabled is False

    ProjectMember.objects.filter(project=other).delete()
    res = auth_client.put("/api/settings/notifications", off, format="json", HTTP_X_PROJECT_ID="777")
    assert res.status_code == 404


def test_notification_settings_unknown_project_uses_defaults(db):
    s = NotificationSettings.for_project(None)
    assert s.pk is None and s.gap_alert_enabled and str(s.quiet_start) == "22:00:00"
    assert not NotificationSettings.objects.exists()


# ---- 연결 ----


@pytest.mark.django_db
def test_connections(auth_client, settings):
    import uuid
    from datetime import timedelta

    from django.utils import timezone

    from items.models import Event
    from members.models import Project

    settings.GITLAB_PROJECT_ID = 1515083
    res = auth_client.get("/api/settings/connections")  # 참여 중인 프로젝트가 없으면 (v0.4)
    assert (res.status_code, res.json()["error"]["code"]) == (404, "no_project")

    project = Project.objects.create(
        id=1515083,
        path="tjdgus1947/final-pjt",
        web_url="https://lab.ssafy.com/tjdgus1947/final-pjt",
        mm_channel_name="final-pjt",
    )

    # 마지막 수신 시각은 events에서 읽는다 (12/15). source마다 가장 늦게 받은 것
    def event(source, hours_ago, data=None):
        at = timezone.now() - timedelta(hours=hours_ago)
        return Event.objects.create(
            event_id=uuid.uuid4(),
            dedup_key=f"{source}:{uuid.uuid4()}",
            schema_version=1,
            source=source,
            event_type="tick",
            project=project,
            data=data or {},
            occurred_at=at,
            received_at=at,
        )

    event("gitlab", 50)
    event("gitlab", 0.5, {"via": "backfill"})  # 백필 행은 웹훅 수신으로 안 센다 (12/18)
    assert auth_client.get("/api/settings/connections").json()["gitlab"]["ok"] is False
    webhook = event("gitlab", 1)
    event("mattermost", 30)
    event("app", 0)  # tick은 연결 상태에 안 셈
    body = auth_client.get("/api/settings/connections").json()
    assert body["gitlab"]["project_path"] == "tjdgus1947/final-pjt"
    assert body["gitlab"]["ok"] is True
    assert body["gitlab"]["last_event_at"].endswith("Z")
    assert body["gitlab"]["last_event_at"].startswith(webhook.received_at.strftime("%Y-%m-%dT%H:%M:%S"))
    assert body["mattermost"] == {**body["mattermost"], "channel_name": "final-pjt", "ok": False}
    settings.GMS_KEY = ""
    assert auth_client.get("/api/settings/connections").json()["ai"] is None  # GMS 키가 없으면 (있을 때는 test_mrwriter)
