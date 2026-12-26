"""프로젝트 여러 개 연결 (ADR-002, ERD v0.4, API 명세 v0.4 1장 "프로젝트 고르기").

여기 테스트는 conftest의 "팀원 전원 = 모든 프로젝트 팀원"을 끄고 project_members를 직접 만든다.
"""

import datetime as dt
import uuid
from unittest import mock

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from items.models import Event, Item, ItemRecipient
from members import secrets
from members.admin import ProjectForm, ProjectMemberForm
from members.models import Member, Project, ProjectMember, ProjectMemberRole
from notifier import service
from notifier.models import SentNotification
from schedules.models import Schedule

from .conftest import make_member

pytestmark = [pytest.mark.django_db, pytest.mark.separate_projects]

A, B, C = 1515083, 2000001, 3000001
NOW = timezone.now().replace(microsecond=0)
KEY = Fernet.generate_key().decode()


@pytest.fixture(autouse=True)
def env(settings):
    settings.GITLAB_PROJECT_ID = A
    settings.SECRETS_ENCRYPTION_KEY = KEY
    settings.GITLAB_API_TOKEN = "env-token"
    settings.MM_INCOMING_WEBHOOK_URL = "https://mm/hooks/env"


def project(pid, path, members=(), roles=None, **kw):
    """roles = {member: [역할…]}. 역할은 프로젝트별(ERD 확인 필요 9)."""
    p = Project.objects.create(pk=pid, path=path, web_url=f"https://lab/{path}", **kw)
    for m in members:
        ProjectMember.objects.create(project=p, member=m).set_roles((roles or {}).get(m, []))
    return p


@pytest.fixture
def people(db):
    eunah = make_member("은아", "dmsdk702", "dmsdk702", ["backend"])
    sunghyun = make_member("성현", "tjdgus1947", "tjdgus1947", ["frontend"])
    jimin = make_member("지민", "jimin", "jimin", ["data"])
    return eunah, sunghyun, jimin


@pytest.fixture
def two(people):
    """A = 은아(백엔드)·성현(프론트), B = 은아(데이터)·지민(데이터). 은아는 두 프로젝트에 다 있고 역할이 다르다."""
    eunah, sunghyun, jimin = people
    pa = project(A, "tjdgus1947/final-pjt", [eunah, sunghyun], {eunah: ["backend"], sunghyun: ["frontend"]},
                 mm_channel_name="final-pjt")
    pb = project(B, "dmsdk702/algo-study", [eunah, jimin], {eunah: ["data"], jimin: ["data"]},
                 mm_channel_name="algo-study")
    return pa, pb


def login(member, pid=None):
    c = APIClient()
    c.force_authenticate(user=member.user)
    if pid is not None:
        c.credentials(HTTP_X_PROJECT_ID=str(pid))
    return c


def item(p, actor, recipients, key, **kw):
    i = Item.objects.create(
        item_key=key, project=p, kind="review", subtype="request", status=kw.pop("status", "waiting"),
        title=key, summary=[], actor_member=actor, target_mr_iid=7, target_branch="7-x",
        changed_at=NOW - dt.timedelta(minutes=30), due_at=NOW + dt.timedelta(hours=1), **kw,
    )
    for m in recipients:
        ItemRecipient.objects.create(item=i, member=m, reason="reviewer")
    return i


# ---- GET /api/projects ----


def test_projects_lists_only_mine_and_no_secrets(two, people):
    eunah, sunghyun, jimin = people
    pa, pb = two
    pb.set_secrets(webhook_secret="s", api_token="t", outgoing_token="o", incoming_url="https://mm/b")
    pb.save()
    project(C, "other/closed", [eunah], is_active=False)  # 끊은 프로젝트는 안 보인다

    body = login(eunah).get("/api/projects").json()
    assert body["default_project_id"] == A  # .env 프로젝트가 내 것이면 그게 기본
    assert body["projects"] == [
        {"project_id": B, "name": "algo-study", "path": "dmsdk702/algo-study",
         "web_url": "https://lab/dmsdk702/algo-study", "mm_channel_name": "algo-study"},
        {"project_id": A, "name": "final-pjt", "path": "tjdgus1947/final-pjt",
         "web_url": "https://lab/tjdgus1947/final-pjt", "mm_channel_name": "final-pjt"},
    ]  # 이름 순, 비밀 값 없음

    assert login(jimin).get("/api/projects").json()["default_project_id"] == B  # .env 프로젝트 팀원이 아님
    assert [p["project_id"] for p in login(sunghyun).get("/api/projects").json()["projects"]] == [A]


def test_no_projects(people):
    eunah = people[0]
    assert login(eunah).get("/api/projects").json() == {"default_project_id": None, "projects": []}
    res = login(eunah).get("/api/me/items")
    assert (res.status_code, res.json()["error"]["code"]) == (404, "no_project")


# ---- X-Project-Id ----


def test_header_picks_project_and_rejects_others(two, people):
    eunah, sunghyun, jimin = people
    item(two[0], sunghyun, [eunah], f"review:{A}:7:1")
    item(two[1], jimin, [eunah], f"review:{B}:7:1")

    def received(c):
        return [i["item_key"] if "item_key" in i else i["title"] for i in c.get("/api/me/items").json()["received"]]

    assert received(login(eunah)) == [f"review:{A}:7:1"]  # 헤더 없으면 기본(A)
    assert received(login(eunah, B)) == [f"review:{B}:7:1"]

    res = login(sunghyun, B).get("/api/me/items")  # 성현은 B 팀원이 아님
    assert (res.status_code, res.json()["error"]["code"]) == (404, "not_found")
    res = login(eunah, 999).get("/api/team/items")
    assert res.status_code == 404
    res = login(eunah).get("/api/me/items", HTTP_X_PROJECT_ID="abc")
    assert (res.status_code, res.json()["error"]["code"]) == (400, "validation_error")


def test_inactive_project_is_not_found(two, people):
    eunah = people[0]
    Project.objects.filter(pk=B).update(is_active=False)
    assert login(eunah, B).get("/api/me/items").status_code == 404


def test_team_items_shows_only_project_members(two, people):
    eunah, sunghyun, jimin = people
    item(two[1], jimin, [eunah], f"review:{B}:7:1")

    rows = login(eunah, B).get("/api/team/items").json()["members"]
    assert [r["member"]["name"] for r in rows] == ["은아", "지민"]  # 성현은 B 팀원이 아님
    assert rows[0]["counts"] == {"gap": 0, "waiting": 1}
    rows = login(eunah, A).get("/api/team/items").json()["members"]
    assert [r["member"]["name"] for r in rows] == ["은아", "성현"]
    assert rows[0]["counts"] == {"gap": 0, "waiting": 0}  # B 항목은 A에 안 섞인다


def test_item_detail_checks_items_project_not_header(two, people):
    eunah, sunghyun, jimin = people
    b_item = item(two[1], jimin, [eunah], f"review:{B}:7:1")

    res = login(eunah, A).get(f"/api/items/{b_item.id}")  # 헤더가 A여도 은아는 B 팀원이라 열린다
    assert res.status_code == 200 and res.json()["project_id"] == B
    assert login(sunghyun).get(f"/api/items/{b_item.id}").status_code == 404  # B 팀원이 아님
    assert login(sunghyun).get(f"/api/items/{b_item.id}/similar").status_code == 404


# ---- 역할은 프로젝트별 (ERD 확인 필요 9) ----


def test_roles_follow_project(two, people):
    eunah, sunghyun, jimin = people
    assert login(eunah).get("/api/me").json()["member"]["roles"] == ["backend"]  # 헤더 없으면 기본 프로젝트 A
    assert login(eunah, A).get("/api/me").json()["member"]["roles"] == ["backend"]
    assert login(eunah, B).get("/api/me").json()["member"]["roles"] == ["data"]
    assert login(eunah, 999).get("/api/me").json()["member"]["roles"] == ["backend"]  # 공통 API라 기본으로
    assert login(sunghyun, B).get("/api/me").json()["member"]["roles"] == ["frontend"]  # B 팀원 아님 → 기본 A

    team = login(eunah, B).get("/api/team/items").json()["members"]
    assert {m["member"]["name"]: m["member"]["roles"] for m in team} == {"은아": ["data"], "지민": ["data"]}

    b_item = item(two[1], jimin, [eunah], f"review:{B}:7:1")
    body = login(eunah, A).get(f"/api/items/{b_item.id}").json()  # 항목 API는 항목의 프로젝트 기준
    assert body["actor"]["roles"] == ["data"] and body["recipients"][0]["roles"] == ["data"]
    assert body["detail"]["turn"]["now"][0]["member"]["roles"] == ["data"]


def test_login_roles_use_default_project(two, people, client):
    from .conftest import PASSWORD

    res = client.post("/api/auth/login", {"username": "dmsdk702", "password": PASSWORD}, format="json")
    assert res.json()["member"]["roles"] == ["backend"]


def test_no_project_means_no_roles(people):
    assert login(people[0]).get("/api/me").json()["member"]["roles"] == []


def test_admin_inline_saves_roles_per_project(two, people):
    eunah = people[0]
    pm = ProjectMember.objects.get(project_id=B, member=eunah)
    form = ProjectMemberForm(data={"member": eunah.id, "roles": ["frontend", "data"]}, instance=pm)
    assert form.fields["roles"].initial == ["data"]
    assert form.is_valid(), form.errors
    form.save()
    assert sorted(eunah.role_codes(B)) == ["data", "frontend"]
    assert eunah.role_codes(A) == ["backend"]
    pm.delete()  # 프로젝트에서 빠지면 역할도 같이 지워진다
    gone = ProjectMemberRole.objects.filter(project_member__project_id=B, project_member__member=eunah)
    assert not gone.exists()


# ---- 일정 · 설정 ----


def test_schedules_are_per_project(two, people):
    eunah = people[0]
    res = login(eunah, B).post("/api/schedules", {"date": "2026-12-20", "title": "스터디"}, format="json")
    assert res.status_code == 201
    sid = res.json()["id"]
    assert Schedule.objects.get(pk=sid).project_id == B

    assert login(eunah, A).get("/api/schedules?month=2026-12").json()["schedules"] == []
    assert [s["title"] for s in login(eunah, B).get("/api/schedules?month=2026-12").json()["schedules"]] == ["스터디"]
    assert login(eunah, A).delete(f"/api/schedules/{sid}").status_code == 404  # 다른 프로젝트 일정
    assert login(eunah, B).delete(f"/api/schedules/{sid}").status_code == 204


def test_member_settings_are_per_project(two, people):
    eunah, sunghyun, jimin = people
    assert [m["name"] for m in login(eunah, B).get("/api/settings/members").json()["members"]] == ["은아", "지민"]

    body = {"members": [
        {"member_id": eunah.id, "name": "은아", "roles": ["backend"], "gitlab_username": "dmsdk702",
         "mm_username": "dmsdk702"},
        {"name": "새 사람", "roles": ["data"], "gitlab_username": "newbie"},
    ]}
    res = login(eunah, B).put("/api/settings/members", body, format="json")
    assert res.status_code == 200, res.json()
    assert [m["name"] for m in res.json()["members"]] == ["은아", "새 사람"]
    assert [m["roles"] for m in res.json()["members"]] == [["backend"], ["data"]]
    assert eunah.role_codes(A) == ["backend"]  # 역할은 B에서만 바뀐다
    jimin.refresh_from_db()
    assert jimin.is_active is True  # B에서만 빠짐
    assert set(Project.objects.get(pk=A).members.values_list("name", flat=True)) == {"은아", "성현"}  # A는 그대로


def test_member_settings_rejects_mm_name_used_by_other_project_member(two, people):
    eunah = people[0]
    body = {"members": [
        {"member_id": eunah.id, "name": "은아", "roles": ["backend"], "gitlab_username": "dmsdk702"},
        {"name": "새 사람", "roles": [], "gitlab_username": "newbie", "mm_username": "tjdgus1947"},  # 성현(A) 것
    ]}
    res = login(eunah, B).put("/api/settings/members", body, format="json")
    assert res.status_code == 400


def test_connections_are_per_project(two, people):
    eunah = people[0]
    pa, pb = two
    at = timezone.now() - dt.timedelta(hours=1)
    Event.objects.create(event_id=uuid.uuid4(), dedup_key="x", schema_version=1, source="gitlab",
                         event_type="push", project=pa, data={}, occurred_at=at, received_at=at)

    a = login(eunah, A).get("/api/settings/connections").json()
    b = login(eunah, B).get("/api/settings/connections").json()
    assert (a["gitlab"]["project_path"], a["gitlab"]["ok"]) == ("tjdgus1947/final-pjt", True)
    assert (b["gitlab"]["project_path"], b["gitlab"]["ok"]) == ("dmsdk702/algo-study", False)  # A 이벤트는 안 셈
    assert b["mattermost"]["channel_name"] == "algo-study"


# ---- 비밀 값 ----


def test_secrets_hash_and_encrypt(two):
    pa, pb = two
    pb.set_secrets(webhook_secret="hook", api_token="glpat-b", outgoing_token="out", incoming_url="https://mm/b")
    pb.save()
    pb.refresh_from_db()
    assert pb.gitlab_webhook_secret_hash == secrets.hash_secret("hook") and "hook" not in pb.gitlab_webhook_secret_hash
    assert secrets.matches("out", pb.mm_outgoing_token_hash) and not secrets.matches("x", pb.mm_outgoing_token_hash)
    assert "glpat-b" not in pb.gitlab_api_token_enc
    assert (pb.api_token(), pb.incoming_webhook_url()) == ("glpat-b", "https://mm/b")


def test_env_fallback_only_for_first_project(two, settings):
    pa, pb = two
    assert (pa.api_token(), pa.incoming_webhook_url()) == ("env-token", "https://mm/hooks/env")
    assert (pb.api_token(), pb.incoming_webhook_url()) == ("", "")  # 남의 토큰을 빌려 쓰지 않는다


def test_wrong_key_reads_as_empty(two, settings):
    pb = two[1]
    pb.set_secrets(api_token="glpat-b")
    pb.save()
    settings.SECRETS_ENCRYPTION_KEY = Fernet.generate_key().decode()
    assert pb.api_token() == ""
    settings.SECRETS_ENCRYPTION_KEY = ""
    assert pb.api_token() == ""


def test_gitlab_calls_use_project_token(two):
    from progress import gitlab

    pb = two[1]
    pb.set_secrets(api_token="glpat-b")
    pb.save()
    with mock.patch("urllib.request.urlopen") as urlopen:
        urlopen.return_value.__enter__.return_value.read.return_value = b"[]"
        gitlab._get("/milestones", project=pb)
    req = urlopen.call_args.args[0]
    assert req.full_url.endswith(f"/api/v4/projects/{B}/milestones")
    assert req.get_header("Private-token") == "glpat-b"
    with pytest.raises(gitlab.GitLabError):
        gitlab._get("/milestones", project=Project.objects.create(pk=C, path="x/y", web_url="https://lab/x/y"))


# ---- 관리자 화면 폼 ----


def test_admin_form_stores_hashes_and_never_shows_values(people):
    form = ProjectForm(data={
        "id": B, "path": " dmsdk702/algo-study/ ", "web_url": "", "default_branch": "main",
        "mm_channel_id": "ch-b", "mm_channel_name": "#algo-study", "is_active": True,
        "webhook_secret": "HOOK-SECRET-1", "api_token": "GLPAT-SECRET-2", "outgoing_token": "out", "incoming_url": "https://mm/b",
    })
    assert form.is_valid(), form.errors
    p = form.save()
    assert (p.path, p.web_url, p.mm_channel_name) == ("dmsdk702/algo-study", "https://lab.ssafy.com/dmsdk702/algo-study",
                                                       "algo-study")
    assert secrets.matches("HOOK-SECRET-1", p.gitlab_webhook_secret_hash) and p.api_token() == "GLPAT-SECRET-2"

    # 다시 열면 비밀 칸은 비어 있고, 비운 채 저장하면 그대로 둔다
    again = ProjectForm(instance=p)
    html = str(again)
    assert "GLPAT-SECRET-2" not in html and "HOOK-SECRET-1" not in html and p.gitlab_api_token_enc not in html
    data = {"path": p.path, "web_url": p.web_url, "default_branch": "main", "mm_channel_id": "ch-b",
            "mm_channel_name": "algo-study", "is_active": True}
    form = ProjectForm(data=data, instance=p)
    assert form.is_valid(), form.errors
    form.save()
    p.refresh_from_db()
    assert p.api_token() == "GLPAT-SECRET-2" and secrets.matches("HOOK-SECRET-1", p.gitlab_webhook_secret_hash)


def test_admin_form_needs_key_for_encrypted_values(people, settings):
    settings.SECRETS_ENCRYPTION_KEY = ""
    form = ProjectForm(data={"id": B, "path": "a/b", "default_branch": "main", "is_active": True,
                             "api_token": "glpat-b"})
    assert not form.is_valid()
    assert "SECRETS_ENCRYPTION_KEY" in str(form.errors)
    # 해시 값만이면 키가 없어도 된다
    form = ProjectForm(data={"id": B, "path": "a/b", "default_branch": "main", "is_active": True,
                             "webhook_secret": "hook"})
    assert form.is_valid(), form.errors


# ---- 알림은 항목 프로젝트의 채널로 ----


def gap_msg(key):
    return {"schema_version": 1, "message_id": f"gap_opened:{key}", "type": "gap_opened",
            "occurred_at": "2026-12-15T05:02:00Z",
            "item": {"id": None, "item_key": key, "kind": "review", "subtype": "request", "title": "MR !7",
                     "summary": [], "target": {"mr_iid": 7, "issue_iid": None, "branch": "7-x", "url": None},
                     "changed_at": "2026-12-14T05:02:00Z", "dashboard_path": None},
            "notify": [{"member_id": 1, "name": "은아", "mm_username": "dmsdk702"}], "cc": [], "closed": None}


def test_notifications_go_to_each_projects_channel(two):
    pb = two[1]
    pb.set_secrets(incoming_url="https://mm/hooks/b")
    pb.save()
    day = dt.datetime(2026, 12, 15, 6, tzinfo=dt.UTC)  # 한국 15시 (조용한 시간 아님)
    with mock.patch("notifier.service.post_to_mm") as post:
        service.handle(gap_msg(f"review:{A}:7:1"), day)
        service.handle(gap_msg(f"review:{B}:7:1"), day)
        service.handle(gap_msg(f"review:{C}:7:1"), day)  # 등록 안 된 프로젝트 → .env 채널
    assert [c.args[1] for c in post.call_args_list] == [
        "https://mm/hooks/env", "https://mm/hooks/b", "https://mm/hooks/env"]


def test_morning_summary_is_split_by_project(two):
    pb = two[1]
    pb.set_secrets(incoming_url="https://mm/hooks/b")
    pb.save()
    night = dt.datetime(2026, 12, 15, 14, tzinfo=dt.UTC)  # 한국 23시
    morning = dt.datetime(2026, 12, 15, 23, 30, tzinfo=dt.UTC)  # 한국 다음 날 8:30
    with mock.patch("notifier.service.post_to_mm") as post:
        for key in (f"review:{A}:7:1", f"review:{A}:8:1", f"review:{B}:7:1"):
            service.handle(gap_msg(key), night)
        assert post.call_count == 0
        assert service.flush_held(morning) == 3
    urls = sorted(c.args[1] for c in post.call_args_list)
    assert urls == ["https://mm/hooks/b", "https://mm/hooks/env"]  # 프로젝트마다 요약 1건
    assert SentNotification.objects.filter(status="sent").count() == 3


# ---- load_config ----


def test_load_config_fills_first_project(settings):
    settings.GITLAB_WEBHOOK_TOKEN, settings.MM_OUTGOING_TOKEN = "hook", "out"
    settings.MM_CHANNEL_ID, settings.MM_CHANNEL_NAME = "ch-a", "final-pjt"
    call_command("load_config")

    p = Project.objects.get(pk=A)
    assert (p.mm_channel_id, p.mm_channel_name) == ("ch-a", "final-pjt")
    assert secrets.matches("hook", p.gitlab_webhook_secret_hash) and secrets.matches("out", p.mm_outgoing_token_hash)
    assert p.gitlab_api_token_enc and p.api_token() == "env-token"
    assert p.members.count() == Member.objects.filter(is_active=True).count() > 0
    sunghyun = Member.objects.get(gitlab_username="tjdgus1947")
    assert sunghyun.role_codes(A) == ["frontend", "data"]  # members.json 역할이 처음 프로젝트로

    # 설정 화면에서 바꾼 역할은 다시 돌려도 그대로, --overwrite면 파일 값으로
    ProjectMember.objects.get(project=p, member=sunghyun).set_roles(["backend"])
    call_command("load_config")
    assert Member.objects.get(pk=sunghyun.pk).role_codes(A) == ["backend"]
    call_command("load_config", overwrite=True)
    assert sorted(Member.objects.get(pk=sunghyun.pk).role_codes(A)) == ["data", "frontend"]

    # 관리자 화면에서 바꾼 값은 다시 돌려도 덮어쓰지 않는다
    p.set_secrets(webhook_secret="changed")
    p.save()
    call_command("load_config")
    p.refresh_from_db()
    assert secrets.matches("changed", p.gitlab_webhook_secret_hash)
    call_command("load_config", overwrite=True)
    p.refresh_from_db()
    assert secrets.matches("hook", p.gitlab_webhook_secret_hash)


def test_load_config_without_key_still_works(settings):
    settings.SECRETS_ENCRYPTION_KEY = ""
    call_command("load_config")
    p = Project.objects.get(pk=A)
    assert p.gitlab_api_token_enc is None
    assert p.api_token() == "env-token"  # 처음 프로젝트는 .env로 대신
