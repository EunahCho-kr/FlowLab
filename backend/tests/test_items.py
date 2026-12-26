"""항목 API (API 명세 v0.3: 4.1 나의 현황 · 4.2 팀 현황 · 4.6 항목 상세). 항목은 읽기만 한다."""

import uuid
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from items import presenters
from items.models import Event, Item, ItemRecipient
from members.models import Member, Project
from notifier.models import SentNotification

PID = 1515083
NOW = timezone.now().replace(microsecond=0)
LAB = "https://lab.ssafy.com/tjdgus1947/final-pjt"

# kind별 기본 subtype (Flink gap_logic이 쓰는 값)
SUBTYPE = {"review": "request", "comment": "question", "issue_comment": "question", "change": "db_migration"}
# kind별 받는 사람 reason (판정규칙 v2.1 2장)
REASON = {"review": "reviewer", "comment": "author", "issue_comment": "assignee", "merge": "reviewer",
          "issue": "assignee", "mm": "mentioned", "unassigned": "team", "change": "author"}
MR_KINDS = ("review", "comment", "merge", "change")


@pytest.fixture
def project(db):
    return Project.objects.create(pk=PID, path="tjdgus1947/final-pjt", web_url=LAB)


def make_item(project, actor, recipients=(), *, key, kind="review", status="waiting", ago=30, **kw):
    changed = NOW - timedelta(minutes=ago)
    item = Item.objects.create(
        item_key=key,
        project=project,
        kind=kind,
        subtype=kw.pop("subtype", SUBTYPE.get(kind)),
        status=status,
        title=kw.pop("title", key),
        summary=kw.pop("summary", []),
        actor_member=actor,
        target_mr_iid=kw.pop("mr", 7 if kind in MR_KINDS else None),
        target_branch=kw.pop("branch", "12-로그인-API" if kind in MR_KINDS else None),
        changed_at=changed,
        due_at=changed + timedelta(minutes=1440),
        **kw,
    )
    for m in recipients:
        ItemRecipient.objects.create(item=item, member=m, reason=REASON[kind])
    return item


def make_note(project, actor, *, note_id, discussion, body, ago, mr=7, issue=None, first=True, resolved=False,
              position=None, v14=True):
    """정규화·Flink가 events에 쌓는 note_created (Kafka 명세 v1.4 4장). v14=False면 12/14 전 모양(body 없음)."""
    at = NOW - timedelta(minutes=ago)
    data = {"noteable_type": "Issue" if issue else "MergeRequest", "noteable_iid": issue or mr,
            "body_preview": body[:200], "discussion_id": discussion,
            "note_type": "DiffNote" if position else (None if first else "DiscussionNote"),
            "system": False, "prefix": None, "resolved_mark": resolved}
    if v14:
        data.update(body=body[:2000], position=position)
    return Event.objects.create(
        event_id=uuid.uuid4(), dedup_key=f"gitlab:note:{note_id}", schema_version=1, source="gitlab",
        event_type="note_created", project=project, actor_member=actor, mr_iid=mr, issue_iid=issue,
        data=data, occurred_at=at, received_at=at,
    )


def login(member):
    c = APIClient()
    c.force_authenticate(user=member.user)
    return c


@pytest.fixture
def other(db):
    from tests.conftest import make_member

    return make_member("가람", "garam", "garam", ["data"])


# ---- 로그인 · 없앤 API ----


@pytest.mark.django_db
def test_item_apis_require_login(client):
    for path in ("/api/me/items", "/api/team/items", "/api/items/1"):
        assert client.get(path).status_code == 401, path


@pytest.mark.django_db
def test_dismiss_button_api_is_gone(project, eunah, sunghyun):
    """v0.3: [관련 없어요] API 삭제. 항목을 닫는 건 GitLab뿐이다."""
    item = make_item(project, eunah, [sunghyun], key=f"review:{PID}:7:1")
    res = login(sunghyun).post(f"/api/items/{item.id}/actions", {"action": "dismiss"}, format="json")
    assert res.status_code == 404
    item.refresh_from_db()
    assert item.status == "waiting"


# ---- 4.1 나의 현황 ----


@pytest.mark.django_db
def test_me_items_splits_received_and_sent(project, eunah, sunghyun):
    to_me = make_item(project, sunghyun, [eunah], key=f"review:{PID}:7:2")  # 성현이 은아를 리뷰어로
    by_me = make_item(project, eunah, [sunghyun], key=f"issue:{PID}:12", kind="issue")  # 은아가 성현에게 이슈
    make_item(project, sunghyun, [sunghyun], key=f"review:{PID}:9:1", mr=9)  # 은아와 상관없음

    body = login(eunah).get("/api/me/items").json()
    assert [i["id"] for i in body["received"]] == [to_me.id]
    assert [i["id"] for i in body["sent"]] == [by_me.id]
    assert body["counts"] == {
        "received": {"all": 1, "review": 1, "comment": 0, "merge": 0, "issue": 0},
        "sent": {"all": 1, "review": 0, "comment": 0, "merge": 0, "issue": 1},
    }


@pytest.mark.django_db
def test_merge_is_received_by_approver_and_sent_by_author(project, eunah, sunghyun):
    """머지 대기: Approve한 리뷰어의 받은 것, MR 작성자의 보낸 것 (시나리오 v1.0 3)."""
    merge = make_item(project, sunghyun, [eunah], key=f"merge:{PID}:6", kind="merge", mr=6)

    mine = login(eunah).get("/api/me/items").json()
    assert ([i["id"] for i in mine["received"]], mine["sent"]) == ([merge.id], [])
    assert mine["received"][0]["go_text"] == "머지하러 가기"

    theirs = login(sunghyun).get("/api/me/items").json()
    assert (theirs["received"], [i["id"] for i in theirs["sent"]]) == ([], [merge.id])
    assert theirs["sent"][0]["go_text"] is None  # 보낸 것 카드에는 버튼 글자가 없다


@pytest.mark.django_db
def test_issue_comment_is_a_comment_group(project, eunah, sunghyun):
    item = make_item(project, eunah, [sunghyun], key=f"issue_comment:{PID}:16:d9", kind="issue_comment",
                     summary=["배포는 언제 하나요?"])
    got = login(sunghyun).get("/api/me/items").json()
    card = got["received"][0]
    assert (card["id"], card["kind"], card["group"]) == (item.id, "issue_comment", "comment")
    assert card["target"] == {"mr_iid": None, "issue_iid": 16, "branch": None, "url": f"{LAB}/-/issues/16"}
    assert card["todo_text"] == '답하고 그 코멘트에 답글로 "해결했어요"를 달아 주세요'
    assert got["counts"]["received"]["comment"] == 1


@pytest.mark.django_db
def test_me_items_item_shape_matches_spec(project, eunah, sunghyun):
    make_item(project, eunah, [sunghyun], key=f"review:{PID}:7:1", status="gap", gap_at=NOW)

    item = login(sunghyun).get("/api/me/items").json()["received"][0]
    assert set(item) == {
        "id", "project_id", "kind", "group", "subtype", "status", "title", "summary", "actor", "recipients", "target",
        "changed_at", "opened_at", "due_at", "gap_at", "resolved_at", "resolution", "go_text", "todo_text",
    }
    assert item["group"] == "review"
    assert item["actor"] == {"member_id": eunah.id, "name": "은아", "roles": ["backend"], "mm_username": "dmsdk702"}
    assert item["recipients"] == [{
        "member_id": sunghyun.id, "name": "성현", "roles": ["frontend", "data"], "reason": "reviewer",
        "dismissed": False,
    }]
    assert item["target"] == {"mr_iid": 7, "issue_iid": 12, "branch": "12-로그인-API",
                              "url": f"{LAB}/-/merge_requests/7"}
    assert item["changed_at"].endswith("Z") and "." not in item["changed_at"]
    assert item["resolution"] is None
    assert (item["go_text"], item["todo_text"]) == ("리뷰하러 가기", "MR을 보고 승인하거나 코멘트를 남겨 주세요")


@pytest.mark.django_db
def test_comment_url_points_to_the_note(project, eunah, sunghyun):
    make_item(project, eunah, [sunghyun], key=f"comment:{PID}:9:abc", kind="comment", mr=9)
    make_note(project, eunah, note_id=5521, discussion="abc", body="[필수] 빈 화면", ago=30, mr=9)
    make_note(project, sunghyun, note_id=5530, discussion="abc", body="네", ago=10, mr=9, first=False)

    card = login(sunghyun).get("/api/me/items").json()["received"][0]
    assert card["target"]["url"] == f"{LAB}/-/merge_requests/9#note_5521"


@pytest.mark.django_db
def test_extension_kinds_are_not_shown(project, eunah, sunghyun):
    """mm · unassigned · change는 MVP에서 끈다. DB에 남아 있어도 API는 안 내려준다."""
    hidden = [
        make_item(project, eunah, [sunghyun], key=f"mm:{PID}:p9:is17", kind="mm"),
        make_item(project, eunah, [sunghyun], key=f"unassigned:{PID}:14", kind="unassigned"),
        make_item(project, eunah, [sunghyun], key=f"change:{PID}:7:2", kind="change"),
        make_item(project, eunah, [sunghyun], key=f"mm:{PID}:p8:is3", kind="mm", status="resolved", resolved_at=NOW),
    ]
    c = login(sunghyun)
    body = c.get("/api/me/items").json()
    assert body["received"] == [] and body["recently_closed"] == []
    assert body["counts"]["received"]["all"] == 0
    assert c.get("/api/team/items").json()["member_counts"]["all"] == 0
    for item in hidden:
        assert c.get(f"/api/items/{item.id}").status_code == 404


@pytest.mark.django_db
def test_me_items_gap_first_then_oldest(project, eunah, sunghyun):
    old_wait = make_item(project, sunghyun, [eunah], key="review:1:1:1", ago=300)
    new_gap = make_item(project, sunghyun, [eunah], key="review:1:2:1", status="gap", ago=10)
    new_wait = make_item(project, sunghyun, [eunah], key="review:1:3:1", ago=5)
    old_gap = make_item(project, sunghyun, [eunah], key="review:1:4:1", status="gap", ago=200)

    ids = [i["id"] for i in login(eunah).get("/api/me/items").json()["received"]]
    assert ids == [old_gap.id, new_gap.id, old_wait.id, new_wait.id]


@pytest.mark.django_db
def test_me_items_group_filter_keeps_total_counts(project, eunah, sunghyun):
    make_item(project, sunghyun, [eunah], key="review:1:1:1")
    make_item(project, sunghyun, [eunah], key="comment:1:1:d1", kind="comment")
    make_item(project, sunghyun, [eunah], key="issue_comment:1:5:d2", kind="issue_comment")

    body = login(eunah).get("/api/me/items?group=comment").json()
    assert sorted(i["kind"] for i in body["received"]) == ["comment", "issue_comment"]
    assert body["counts"]["received"]["all"] == 3  # 탭 숫자는 필터와 상관없이 전체

    for bad in ("bogus", "mm", "issue_comment"):  # group은 4묶음 이름만
        res = login(eunah).get(f"/api/me/items?group={bad}")
        assert res.status_code == 400, bad
        assert res.json()["error"]["code"] == "validation_error"


@pytest.mark.django_db
def test_recipient_who_dropped_out_does_not_see_it(project, eunah, sunghyun, other):
    """리뷰어에서 빠지거나 담당자가 바뀐 사람(dismissed_at)은 받은 것에서 빠진다."""
    item = make_item(project, sunghyun, [eunah, other], key=f"issue:{PID}:3", kind="issue")
    ItemRecipient.objects.filter(item=item, member=eunah).update(dismissed_at=NOW)

    assert login(eunah).get("/api/me/items").json()["received"] == []
    assert [i["id"] for i in login(other).get("/api/me/items").json()["received"]] == [item.id]
    recs = {r["member_id"]: r["dismissed"] for r in login(sunghyun).get(f"/api/items/{item.id}").json()["recipients"]}
    assert recs == {eunah.id: True, other.id: False}


@pytest.mark.django_db
def test_me_items_recently_closed(project, eunah, sunghyun):
    make_item(project, sunghyun, [eunah], key="review:1:5:2", status="resolved", resolved_at=NOW - timedelta(hours=1),
              resolution_method="auto", resolution_signal="mr_approved", resolved_by_member=eunah, title="MR !5 리뷰")
    make_item(project, eunah, [sunghyun], key="comment:1:8:d1", kind="comment", status="dismissed",
              resolved_at=NOW - timedelta(hours=2), resolution_method="auto", resolution_signal="mr_closed",
              resolved_by_member=sunghyun)
    make_item(project, eunah, [sunghyun], key="comment:1:8:d2", kind="comment", status="resolved",
              resolved_at=NOW - timedelta(hours=3), resolution_method="auto", resolution_signal="resolved_reply",
              resolved_by_member=sunghyun)
    make_item(project, eunah, [sunghyun], key="issue:1:3", kind="issue", status="dismissed",
              resolved_at=NOW - timedelta(hours=4), resolution_method="auto", resolution_signal="unassigned")
    make_item(project, eunah, [sunghyun], key="issue:1:4", kind="issue", status="resolved",
              resolved_at=NOW - timedelta(hours=30), resolution_method="auto", resolution_signal="issue_closed")  # 24시간 지남

    closed = login(eunah).get("/api/me/items").json()["recently_closed"]
    assert [c["closed_text"] for c in closed] == [
        "내가 승인했어요",  # 12/20: 닫은 사람이 나면 "내가"
        "성현님이 MR을 머지하지 않고 닫았어요",
        '성현님이 "해결했어요"를 달았어요',
        "담당자에서 빠졌어요",
    ]
    assert closed[0]["resolution"]["by"]["name"] == "은아"
    assert set(closed[0]) == {"item_id", "kind", "group", "title", "status", "resolution", "resolved_at", "closed_text"}
    assert closed[1]["group"] == "comment"


@pytest.mark.django_db
def test_recently_closed_unassigned_reads_from_each_side(project, eunah, sunghyun):
    """12/20: 담당자에서 뺀 쪽(은아)에는 누구를 뺐는지, 빠진 쪽(성현)에는 빠졌다고."""
    item = make_item(project, eunah, [sunghyun], key="issue:1:39", kind="issue", status="dismissed",
                     resolved_at=NOW - timedelta(hours=1), resolution_method="auto", resolution_signal="unassigned",
                     resolved_by_member=eunah)
    item.recipients.update(dismissed_at=NOW - timedelta(hours=1))
    # 12/21: 열릴 때 문장("은아님이 나를 담당자로 지정했어요")과 짝이 맞게 누가 누구를 뺐는지
    assert login(eunah).get("/api/me/items").json()["recently_closed"][0]["closed_text"] == "내가 성현님을 담당자에서 뺐어요"
    assert login(sunghyun).get("/api/me/items").json()["recently_closed"][0]["closed_text"] == "은아님이 나를 담당자에서 뺐어요"
    assert presenters.closed_text(item) == "은아님이 성현님을 담당자에서 뺐어요"  # 상세 이력(보는 사람 없음)
    # 스스로 빠지면
    item.resolved_by_member = sunghyun
    item.save()
    assert login(sunghyun).get("/api/me/items").json()["recently_closed"][0]["closed_text"] == "내가 담당자에서 빠졌어요"
    assert login(eunah).get("/api/me/items").json()["recently_closed"][0]["closed_text"] == "성현님이 담당자에서 빠졌어요"


# ---- 4.2 팀 현황 ----


@pytest.mark.django_db
def test_team_items_per_member(project, eunah, sunghyun, other):
    gap = make_item(project, eunah, [sunghyun], key=f"review:{PID}:7:1", status="gap", ago=100)
    wait = make_item(project, eunah, [sunghyun], key=f"issue:{PID}:12", kind="issue", ago=50)
    mine = make_item(project, sunghyun, [eunah], key=f"merge:{PID}:6", kind="merge", mr=6)
    Member.objects.create(name="휴면", gitlab_username="sleepy", is_active=False)

    body = login(eunah).get("/api/team/items").json()
    # 로그인한 사람 먼저, 나머지는 이름순 (가람 < 성현)
    assert [m["member"]["name"] for m in body["members"]] == ["은아", "가람", "성현"]
    rows = {m["member"]["name"]: m for m in body["members"]}
    assert [i["id"] for i in rows["성현"]["items"]] == [gap.id, wait.id]  # 정체 먼저
    assert rows["성현"]["counts"] == {"gap": 1, "waiting": 1}
    assert [i["id"] for i in rows["은아"]["items"]] == [mine.id]
    assert rows["가람"] == {**rows["가람"], "items": [], "counts": {"gap": 0, "waiting": 0}}
    assert body["member_counts"] == {"all": 3, str(eunah.id): 1, str(other.id): 0, str(sunghyun.id): 2}
    # go_text는 로그인한 사람 기준: 남의 칸에서는 null, 내 칸에서는 채워진다
    assert rows["성현"]["items"][0]["go_text"] is None
    assert rows["은아"]["items"][0]["go_text"] == "머지하러 가기"


@pytest.mark.django_db
def test_team_items_member_filter(project, eunah, sunghyun):
    make_item(project, eunah, [sunghyun], key=f"review:{PID}:7:1")
    make_item(project, sunghyun, [eunah], key=f"review:{PID}:8:2", mr=8)

    c = login(eunah)
    body = c.get(f"/api/team/items?member_id={sunghyun.id}").json()
    assert [m["member"]["member_id"] for m in body["members"]] == [sunghyun.id]
    assert body["member_counts"]["all"] == 2  # 칩 숫자는 필터와 상관없이 전체

    for bad in ("abc", "999"):
        res = c.get(f"/api/team/items?member_id={bad}")
        assert res.status_code == 400, bad


# ---- 4.6 항목 상세 ----


@pytest.mark.django_db
def test_detail_of_mr_comment(project, eunah, sunghyun):
    """MR 코멘트: 차례 · 닫히는 조건 · 헷갈리는 것 · 스레드 · 같은 MR 코멘트 현황 · 이력."""
    this = make_item(project, eunah, [sunghyun], key=f"comment:{PID}:9:abc", kind="comment", subtype="required",
                     mr=9, summary=["빈 목록일 때 안내 문구 추가"], ago=120)
    done = make_item(project, eunah, [sunghyun], key=f"comment:{PID}:9:def", kind="comment", mr=9, ago=300,
                     summary=["카드 날짜를 상대 시간으로"], status="resolved", resolved_at=NOW,
                     resolution_method="auto", resolution_signal="resolved_reply", resolved_by_member=sunghyun)
    make_item(project, eunah, [sunghyun], key=f"comment:{PID}:10:zzz", kind="comment", mr=10)  # 다른 MR
    make_note(project, eunah, note_id=5521, discussion="abc", body="[필수] 빈 목록일 때 안내 문구 추가", ago=120, mr=9)
    make_note(project, sunghyun, note_id=5530, discussion="abc", body="어떤 문구가 좋을까요?", ago=60, mr=9, first=False)
    make_note(project, eunah, note_id=5600, discussion="def", body="[질문] 다른 스레드", ago=300, mr=9)

    body = login(sunghyun).get(f"/api/items/{this.id}").json()
    assert body["target"]["url"] == f"{LAB}/-/merge_requests/9#note_5521"
    d = body["detail"]
    assert set(d) == {"turn", "close_conditions", "close_note", "thread", "mr_comments", "history"}

    assert [(p["member"]["name"], p["role_text"]) for p in d["turn"]["now"]] == [("성현", "MR 작성자")]
    assert d["turn"]["now"][0]["why"] == "은아님이 [필수] 코멘트를 남겨서 확인이 필요해요"
    assert [(p["member"]["name"], p["role_text"]) for p in d["turn"]["waiting"]] == [("은아", "코멘트 단 사람")]

    assert d["close_conditions"] == [
        {"text": '그 코멘트에 "해결했어요" 답글', "met": False, "at": None},
        {"text": '질문한 사람이 "해결했어요" 답글', "met": False, "at": None},
        {"text": "MR이 머지 없이 닫힘", "met": False, "at": None},
    ]
    assert d["close_note"] == "은아님이 MR을 승인하거나 MR이 머지돼도 이 코멘트는 닫히지 않아요"

    assert d["thread"]["position"] is None
    assert [(n["author"]["name"], n["body"], n["resolved_mark"]) for n in d["thread"]["notes"]] == [
        ("은아", "[필수] 빈 목록일 때 안내 문구 추가", False),
        ("성현", "어떤 문구가 좋을까요?", False),
    ]
    assert d["mr_comments"] == [
        {"item_id": done.id, "prefix": "question", "text": "카드 날짜를 상대 시간으로", "status": "resolved",
         "resolved_at": body["detail"]["mr_comments"][0]["resolved_at"], "is_this": False},
        {"item_id": this.id, "prefix": "required", "text": "빈 목록일 때 안내 문구 추가", "status": "waiting",
         "resolved_at": None, "is_this": True},
    ]
    assert d["history"] == [{"at": body["changed_at"], "type": "detected", "text": "은아님 [필수] 코멘트 → 항목 생김"}]


@pytest.mark.django_db
def test_thread_uses_full_body_and_code_position(project, eunah, sunghyun):
    """정규화 v1.4: body(2000자) · position{file, line}. 파일 전체 코멘트는 line이 null."""
    long = "[필수] " + "가" * 500
    line = make_item(project, eunah, [sunghyun], key=f"comment:{PID}:9:aa", kind="comment", mr=9,
                     summary=[long[:200]])
    whole = make_item(project, eunah, [sunghyun], key=f"comment:{PID}:9:bb", kind="comment", mr=9)
    old = make_item(project, eunah, [sunghyun], key=f"comment:{PID}:9:cc", kind="comment", mr=9)
    make_note(project, eunah, note_id=1, discussion="aa", body=long, ago=30, mr=9,
              position={"file": "src/GapList.vue", "line": 42})
    make_note(project, eunah, note_id=2, discussion="bb", body="[질문] 이름", ago=30, mr=9,
              position={"file": "src/api.js", "line": None})
    make_note(project, eunah, note_id=3, discussion="cc", body="옛 " + "나" * 300, ago=30, mr=9, v14=False)

    c = login(sunghyun)
    d = c.get(f"/api/items/{line.id}").json()
    assert d["detail"]["thread"]["position"] == {"file": "src/GapList.vue", "line": 42}
    assert d["detail"]["thread"]["notes"][0]["body"] == long  # 200자에서 안 잘림
    assert d["summary"] == ["가" * 195]  # 카드 요약은 머리말을 뗀다 (머리말은 subtype으로)
    assert c.get(f"/api/items/{whole.id}").json()["detail"]["thread"]["position"] == {"file": "src/api.js",
                                                                                       "line": None}
    old_note = c.get(f"/api/items/{old.id}").json()["detail"]["thread"]
    assert (old_note["position"], len(old_note["notes"][0]["body"])) == (None, 200)  # 옛 이벤트는 body_preview


@pytest.mark.django_db
def test_thread_shows_latest_edit(project, eunah, sunghyun):
    """12/20: GitLab에서 고친 코멘트는 상세 스레드에도 마지막 수정본으로 보인다 (note_updated)."""
    item = make_item(project, eunah, [sunghyun], key=f"comment:{PID}:9:ed", kind="comment", mr=9)
    first = make_note(project, eunah, note_id=11, discussion="ed", body="[제안] 처음", ago=30, mr=9)
    for n, (body, ago) in enumerate([("[필수] 고침 1", 20), ("[필수] 고침 2", 10)]):
        at = NOW - timedelta(minutes=ago)
        Event.objects.create(event_id=uuid.uuid4(), dedup_key=f"gitlab:note:11:edit:{n}", schema_version=1,
                             source="gitlab", event_type="note_updated", project=project, actor_member=eunah,
                             mr_iid=9, data={**first.data, "body": body, "body_preview": body, "note_id": 11},
                             occurred_at=at, received_at=at)
    notes = login(sunghyun).get(f"/api/items/{item.id}").json()["detail"]["thread"]["notes"]
    assert [n["body"] for n in notes] == ["[필수] 고침 2"]


@pytest.mark.django_db
def test_detail_of_issue_comment_turn_by_reason(project, eunah, sunghyun):
    """이슈 코멘트: 담당자가 단 코멘트면 이슈 작성자 차례. 이슈가 닫혀도 안 닫힌다."""
    item = make_item(project, sunghyun, [], key=f"issue_comment:{PID}:16:q1", kind="issue_comment")
    ItemRecipient.objects.create(item=item, member=eunah, reason="author")

    d = login(eunah).get(f"/api/items/{item.id}").json()["detail"]
    assert [(p["member"]["name"], p["role_text"]) for p in d["turn"]["now"]] == [("은아", "이슈 작성자")]
    assert [c["text"] for c in d["close_conditions"]] == ['그 코멘트에 "해결했어요" 답글', '질문한 사람이 "해결했어요" 답글']
    assert d["close_note"] == "이슈가 닫혀도 이 코멘트는 닫히지 않아요"
    assert d["thread"] == {"position": None, "notes": []}  # 이벤트가 아직 없으면 빈 스레드
    assert d["mr_comments"] == []


@pytest.mark.django_db
def test_detail_of_review_with_gap_and_alert(project, eunah, sunghyun):
    item = make_item(project, eunah, [sunghyun], key=f"review:{PID}:7:1", status="gap", ago=1500)
    item.gap_at = item.due_at
    item.save()
    SentNotification.objects.create(message_id=f"gap_opened:{item.item_key}", item=item, item_key=item.item_key,
                                    type="gap_opened", status="sent", sent_at=item.gap_at)

    d = login(sunghyun).get(f"/api/items/{item.id}").json()["detail"]
    assert d["thread"] is None and d["close_note"] is None
    assert [c["text"] for c in d["close_conditions"]] == ["그 리뷰어 Approve", "MR 머지", "MR이 머지 없이 닫힘"]
    assert [h["type"] for h in d["history"]] == ["detected", "gap", "notified"]
    assert d["history"][1]["text"] == "기준 시간 24시간 지남 → 정체"


@pytest.mark.django_db
def test_detail_opens_closed_item_and_marks_the_met_condition(project, eunah, sunghyun):
    item = make_item(project, eunah, [sunghyun], key=f"review:{PID}:7:1", status="resolved", resolved_at=NOW,
                     resolution_method="auto", resolution_signal="mr_approved", resolved_by_member=sunghyun)
    body = login(eunah).get(f"/api/items/{item.id}").json()
    assert body["resolution"]["by"]["member_id"] == sunghyun.id
    assert (body["go_text"], body["todo_text"]) == (None, None)
    met = [c for c in body["detail"]["close_conditions"] if c["met"]]
    assert met == [{"text": "그 리뷰어 Approve", "met": True, "at": body["resolved_at"]}]
    assert body["detail"]["history"][-1] == {"at": body["resolved_at"], "type": "resolved", "text": "성현님이 승인했어요"}


@pytest.mark.django_db
@pytest.mark.parametrize("kind, signal, text", [
    ("issue", "unassigned", "담당자에서 빠짐"),
    ("review", "reviewer_removed", "리뷰어에서 빠짐"),
    ("merge", "mr_unapproved", "승인이 취소됨"),
    ("comment", "prefix_removed", "코멘트에서 머리말을 지움"),
])
def test_detail_shows_why_item_was_dismissed(project, eunah, sunghyun, kind, signal, text):
    """할 일이 없어져서 닫힌 항목은 그 이유가 충족된 줄로 하나 더 나온다. 열린 항목에는 안 나온다."""
    item = make_item(project, eunah, [sunghyun], key=f"{kind}:{PID}:40", kind=kind, status="dismissed",
                     resolved_at=NOW, resolution_method="auto", resolution_signal=signal, resolved_by_member=eunah)
    body = login(eunah).get(f"/api/items/{item.id}").json()
    met = [c for c in body["detail"]["close_conditions"] if c["met"]]
    assert met == [{"text": text, "met": True, "at": body["resolved_at"]}]
    item.status, item.resolution_signal, item.resolved_at = "waiting", None, None
    assert text not in [c["text"] for c in presenters.close_conditions(item)]


@pytest.mark.django_db
def test_detail_not_found(project, eunah):
    res = login(eunah).get("/api/items/999")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "not_found"


# ---- 가짜 데이터 명령 ----


@pytest.mark.django_db
def test_load_fixtures_and_clear(project, eunah, sunghyun, settings):
    settings.GITLAB_PROJECT_ID = PID
    real = make_item(project, eunah, [sunghyun], key=f"review:{PID}:7:{sunghyun.id}")  # Flink가 쓴 진짜 항목

    call_command("load_fixtures")
    call_command("load_fixtures")  # 두 번 돌려도 같은 개수
    fixtures = Item.objects.exclude(pk=real.pk)
    assert fixtures.count() == 10
    assert {i.kind for i in fixtures} == {"review", "comment", "issue_comment", "merge", "issue"}

    body = login(eunah).get("/api/me/items").json()
    assert body["counts"] == {
        "received": {"all": 2, "review": 0, "comment": 1, "merge": 1, "issue": 0},
        # 가짜 4개 + 위의 진짜 리뷰 1개
        "sent": {"all": 5, "review": 2, "comment": 2, "merge": 0, "issue": 1},
    }
    assert len(body["recently_closed"]) == 3
    for i in body["received"] + body["sent"]:
        assert i["target"]["url"], i["title"]
    comment = next(i for i in body["received"] if i["kind"] == "comment")
    assert "#note_99000001" in comment["target"]["url"]

    ic = fixtures.get(kind="issue_comment")
    notes = login(sunghyun).get(f"/api/items/{ic.id}").json()["detail"]["thread"]["notes"]
    assert [n["author"]["name"] for n in notes] == ["은아", "성현"]

    call_command("load_fixtures", "--clear")
    assert list(Item.objects.all()) == [real]
    assert not Event.objects.exists()


@pytest.mark.django_db
def test_asker_resolved_closed_text_and_condition(project, eunah, sunghyun):
    """판정규칙 v2.2: 질문한 사람(은아)의 "해결했어요" 답글로 닫힌 코멘트 항목."""
    item = make_item(project, eunah, [sunghyun], key=f"comment:{PID}:9:ask", kind="comment", mr=9, ago=300,
                     status="resolved", resolved_at=NOW, resolution_method="auto",
                     resolution_signal="asker_resolved", resolved_by_member=eunah)
    body = login(sunghyun).get(f"/api/items/{item.id}").json()
    assert presenters.closed_text(item) == '질문한 은아님이 "해결했어요"를 달았어요'  # 화면·MM 닫힘 알림 문구
    assert body["detail"]["history"][-1]["text"] == '질문한 은아님이 "해결했어요"를 달았어요'  # 상세 이력도 같은 문장
    assert [c["text"] for c in body["detail"]["close_conditions"] if c["met"]] == [
        '질문한 사람이 "해결했어요" 답글']
