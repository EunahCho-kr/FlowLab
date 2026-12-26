"""gap_logic 테스트 (판정규칙 v2.2). Flink 없이 슬롯 사전에 이벤트를 하나씩 넣어 본다.
시간 표기: T(분) = 2026-12-15 00:00 UTC + 분."""

from datetime import datetime, timedelta, timezone

import gap_logic as gl

MEMBERS = [
    {"member_id": 1, "name": "성현", "roles": ["frontend", "data"], "mm_username": "sh", "is_active": True},
    {"member_id": 2, "name": "은아", "roles": ["backend"], "mm_username": "ea", "is_active": True},
    {"member_id": 3, "name": "민수", "roles": ["frontend"], "mm_username": "ms", "is_active": True},
]
RULES = [
    {"id": 1, "patterns": ["docs/openapi.json"], "subtype": "api_breaking", "notify_roles": ["frontend"],
     "notify_all": False, "enabled": True},
    {"id": 2, "patterns": ["**/migrations/*.py"], "subtype": "db_migration", "notify_roles": [],
     "notify_all": True, "notice_text": "pull 후 migrate 필요", "enabled": True},
]
W = dict(gl.DEFAULT_WAIT_MIN)
BASE = datetime(2026, 12, 15, tzinfo=timezone.utc)


def T(minutes):
    return (BASE + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def ms(minutes):
    return gl.to_ms(T(minutes))


def mr(at, et="mr_updated", actor=2, author=2, reviewers=(), approved=(), draft=False, state="opened",
       iid=7, branch="12-login"):
    return {"event_type": et, "project_id": 1234, "occurred_at": at, "actor": {"member_id": actor},
            "refs": {"mr_iid": iid, "branch": branch},
            "data": {"iid": iid, "title": "로그인", "url": f"https://lab/mr/{iid}", "source_branch": branch,
                     "target_branch": "develop", "state": state, "draft": draft, "author_member_id": author,
                     "reviewers": list(reviewers), "approved_by": list(approved)}}


def note(at, actor, body_prefix=None, resolved=False, disc="d1", iid=7, author=2, noteable="MergeRequest"):
    return {"event_type": "note_created", "project_id": 1234, "occurred_at": at, "actor": {"member_id": actor},
            "refs": {"mr_iid": iid, "branch": "12-login"},
            "data": {"noteable_type": noteable, "noteable_iid": iid, "discussion_id": disc,
                     "prefix": body_prefix, "resolved_mark": resolved, "mr_author_member_id": author,
                     "body_preview": "여기 null 체크 필요해요", "system": False}}


def issue(at, actor=1, author=1, assignees=(), state="opened", iid=12):
    return {"event_type": "issue_changed", "project_id": 1234, "occurred_at": at, "actor": {"member_id": actor},
            "refs": {"issue_iid": iid},
            "data": {"iid": iid, "title": "로그인 기능", "url": f"https://lab/is/{iid}", "state": state,
                     "author_member_id": author, "assignees": list(assignees)}}


def commit(at, files, branch="12-login", actor=2):
    return {"event_type": "commit", "project_id": 1234, "occurred_at": at, "actor": {"member_id": actor},
            "refs": {"branch": branch, "commit_sha": "a" * 40},
            "data": {"files": {"added": files, "modified": [], "removed": []}}}


def mm(at, actor=1, mentions=("ea",), post="p1", mr_iids=(), issue_iids=()):
    return {"event_type": "mm_message", "project_id": 1234, "occurred_at": at, "actor": {"member_id": actor},
            "refs": {"post_id": post},
            "data": {"text": "@ea !7 봐주세요", "mentions": list(mentions), "mr_iids": list(mr_iids),
                     "issue_iids": list(issue_iids)}}


def action(at, key, actor):
    return {"event_type": "item_action", "project_id": 1234, "occurred_at": at, "actor": {"member_id": actor},
            "data": {"item_key": key, "action": "dismiss"}}


def types(res):
    return [(m["type"], m["item"]["kind"]) for m in res.messages]


# ---------- 공통 ----------

def test_branch_issue_number():
    assert gl.issue_of_branch("12-로그인-기능") == 12
    assert gl.issue_of_branch("feature/12-gap-api") == 12
    assert gl.issue_of_branch("develop") is None
    assert gl.issue_of_branch("fix-12") is None


def test_glob():
    hits = gl.match_rules(["backend/a/migrations/0001.py", "README.md"], RULES)
    assert [(r["id"], f) for r, f in hits] == [(2, ["backend/a/migrations/0001.py"])]


def test_slot_of_key():
    assert gl.slot_of_key("review:1234:7:1") == "mr:1234:7"
    assert gl.slot_of_key("comment:1234:7:abc") == "mr:1234:7"
    assert gl.slot_of_key("issue:1234:12") == "is:1234:12"
    assert gl.slot_of_key("mm:1234:p1:mr7") == "mr:1234:7"
    assert gl.slot_of_key("mm:1234:p1:is12") == "is:1234:12"
    assert gl.slot_of_key("change:1234:7:2", lambda iid: "12-login") == "br:1234:12-login"
    assert gl.slot_of_key("change:1234:7:2") is None


# ---------- 1. review ----------

def test_review_opens_gap_and_closes_on_approve():
    s = {}
    r = gl.on_mr_event(s, mr(T(0), "mr_opened", reviewers=[1]), MEMBERS, W)
    assert "review:1234:7:1" in s and r.add_timers == [ms(1440)]
    assert types(gl.on_timer(s, ms(1440))) == [("gap_opened", "review")]
    r = gl.on_mr_event(s, mr(T(1500), "mr_approved", actor=1, reviewers=[1], approved=[1]), MEMBERS, W)
    assert types(r) == [("gap_closed", "review")]
    assert r.messages[0]["closed"]["signal"] == "mr_approved"
    assert r.closed[0]["status"] == "resolved" and "review:1234:7:1" not in s


def test_review_closed_before_due_sends_nothing():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    r = gl.on_mr_event(s, mr(T(30), "mr_approved", actor=1, reviewers=[1], approved=[1]), MEMBERS, W)
    assert not [m for m in r.messages if m["item"]["kind"] == "review"]
    assert r.closed[0]["item_key"] == "review:1234:7:1"


def test_review_removed_reviewer_dismissed():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1, 3]), MEMBERS, W)
    r = gl.on_mr_event(s, mr(T(10), reviewers=[3]), MEMBERS, W)
    assert [c["item_key"] for c in r.closed] == ["review:1234:7:1"]
    assert r.closed[0]["status"] == "dismissed"
    assert "review:1234:7:3" in s


def test_review_author_not_reviewer_of_self():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[2]), MEMBERS, W)
    assert not gl._items(s)


def test_review_reopens_after_unapprove():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    gl.on_mr_event(s, mr(T(10), "mr_approved", actor=1, reviewers=[1], approved=[1]), MEMBERS, W)
    gl.on_mr_event(s, mr(T(20), "mr_unapproved", actor=1, reviewers=[1]), MEMBERS, W)
    assert s["review:1234:7:1"]["changed_at"] == ms(20)


def test_mr_merged_closes_review_but_comment_stays():
    """v2.1: 머지로 리뷰는 해결되지만 코멘트는 "해결했어요" 답글로만 닫힌다."""
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    gl.on_mr_note(s, note(T(5), actor=1, body_prefix="required"), MEMBERS, W)
    gl.on_timer(s, ms(1445))
    r = gl.on_mr_event(s, mr(T(1500), "mr_merged", reviewers=[1], state="merged"), MEMBERS, W)
    assert types(r) == [("gap_closed", "review")]
    assert list(gl._items(s)) == ["comment:1234:7:d1"]
    # 머지 뒤 작성자가 답글로 닫는다
    r = gl.on_mr_note(s, note(T(1600), actor=2, resolved=True), MEMBERS, W)
    assert types(r) == [("gap_closed", "comment")] and r.closed[0]["closed"]["signal"] == "resolved_reply"
    # v2.3: 머지된 MR에 새로 단 머리말 코멘트도 항목을 만든다
    gl.on_mr_note(s, note(T(1700), actor=1, body_prefix="question", disc="d9"), MEMBERS, W)
    assert list(gl._items(s)) == ["comment:1234:7:d9"]


def test_mr_closed_without_merge_dismisses_all():
    """v2.1: MR이 머지 없이 닫히면 review·comment·merge 전부 dismissed (signal mr_closed)."""
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1, 3]), MEMBERS, W)
    gl.on_mr_event(s, mr(T(1), "mr_approved", actor=3, reviewers=[1, 3], approved=[3]), MEMBERS, W)
    gl.on_mr_note(s, note(T(5), actor=1, body_prefix="required"), MEMBERS, W)
    r = gl.on_mr_event(s, mr(T(10), "mr_closed", reviewers=[1, 3], approved=[3], state="closed"), MEMBERS, W)
    got = sorted((c["kind"], c["status"], c["closed"]["signal"]) for c in r.closed)
    assert got == [("comment", "dismissed", "mr_closed"), ("merge", "dismissed", "mr_closed"),
                   ("review", "dismissed", "mr_closed")]
    assert not gl._items(s)


# ---------- 2. comment ----------

def test_comment_prefix_opens_and_resolved_reply_closes():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    gl.on_mr_note(s, note(T(10), actor=1, body_prefix="question"), MEMBERS, W)
    key = "comment:1234:7:d1"
    assert s[key]["subtype"] == "question" and s[key]["recipients"][0]["member_id"] == 2
    gl.on_mr_note(s, note(T(20), actor=2), MEMBERS, W)  # 작성자 답글이지만 "해결했어요" 없음
    assert key in s
    gl.on_mr_note(s, note(T(30), actor=3, resolved=True), MEMBERS, W)  # 상관없는 사람의 "해결했어요" -> 무시
    assert key in s
    r = gl.on_mr_note(s, note(T(40), actor=2, resolved=True), MEMBERS, W)
    assert key not in s and r.closed[0]["closed"]["signal"] == "resolved_reply"


def test_comment_closed_by_asker_v22():
    """v2.2: 질문한 사람이 비슷한 이전 논의에서 답을 찾아 "해결했어요"를 달면 닫힌다 (정체였으면 닫힘 알림)"""
    s = {}
    key = "comment:1234:7:d1"
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    gl.on_mr_note(s, note(T(10), actor=1, body_prefix="question"), MEMBERS, W)
    gl.on_timer(s, ms(10 + 1440))
    assert s[key]["status"] == "gap"
    r = gl.on_mr_note(s, note(T(1500), actor=1, resolved=True), MEMBERS, W)
    assert key not in s and types(r) == [("gap_closed", "comment")]
    assert r.closed[0]["closed"]["signal"] == "asker_resolved" and r.closed[0]["closed"]["by"]["member_id"] == 1
    gl.on_mr_note(s, note(T(1600), actor=3, body_prefix="question"), MEMBERS, W)  # 같은 스레드에 다시 머리말 -> 안 열림
    assert key not in s


def test_comment_without_prefix_or_by_author_ignored():
    s = {}
    gl.on_mr_note(s, note(T(0), actor=1), MEMBERS, W)
    gl.on_mr_note(s, note(T(1), actor=2, body_prefix="required", disc="d2"), MEMBERS, W)
    assert not gl._items(s)


def test_title_strips_decorated_prefix():
    # 정규화가 머리말로 인식하는 꾸밈(굵게·인용)은 제목에서도 같이 뗀다
    assert gl._strip_prefix("[질문] 여기 null이면?") == "여기 null이면?"
    assert gl._strip_prefix("**[질문]** 여기 null이면?") == "여기 null이면?"
    assert gl._strip_prefix("> __[필수]__ 꼭 고쳐 주세요") == "꼭 고쳐 주세요"
    assert gl._strip_prefix("**굵게** 시작") == "**굵게** 시작"  # 머리말이 없으면 그대로
    assert gl._strip_prefix("본문 [질문] 중간") == "본문 [질문] 중간"


def test_comment_after_merge_opens_item():
    # v2.3: 머지된 MR에도 머리말 코멘트가 새로 달리면 요청으로 본다
    s = {}
    gl.on_mr_event(s, mr(T(0), "mr_merged", state="merged"), MEMBERS, W)
    gl.on_mr_note(s, note(T(1), actor=1, body_prefix="required"), MEMBERS, W)
    assert len(gl._items(s)) == 1


def test_comment_after_close_without_merge_ignored():
    s = {}
    gl.on_mr_event(s, mr(T(0), "mr_closed", state="closed"), MEMBERS, W)
    gl.on_mr_note(s, note(T(1), actor=1, body_prefix="required"), MEMBERS, W)
    assert not gl._items(s)


def test_comment_threads_are_separate():
    s = {}
    gl.on_mr_note(s, note(T(0), actor=1, body_prefix="required", disc="d1"), MEMBERS, W)
    gl.on_mr_note(s, note(T(1), actor=1, body_prefix="suggestion", disc="d2"), MEMBERS, W)
    gl.on_mr_note(s, note(T(2), actor=2, resolved=True, disc="d1"), MEMBERS, W)
    assert list(gl._items(s)) == ["comment:1234:7:d2"]


def test_comment_gap_then_close():
    s = {}
    gl.on_mr_note(s, note(T(0), actor=1, body_prefix="required"), MEMBERS, W)
    r = gl.on_timer(s, ms(1440))
    assert r.messages[0]["notify"][0]["member_id"] == 2
    assert r.messages[0]["cc"][0]["member_id"] == 1  # 코멘트 단 사람
    r = gl.on_mr_note(s, note(T(1500), actor=2, resolved=True), MEMBERS, W)
    assert types(r) == [("gap_closed", "comment")]


# ---------- 3. mm ----------

def test_mm_mention_mr_acked_by_comment():
    s = {}
    gl.on_mm(s, mm(T(0), mr_iids=[7]), MEMBERS, W, "mr", 7)
    key = "mm:1234:p1:mr7"
    assert s[key]["recipients"][0]["member_id"] == 2
    gl.on_mr_note(s, note(T(5), actor=3), MEMBERS, W)  # 다른 사람 코멘트 -> 그대로
    assert key in s
    r = gl.on_mr_note(s, note(T(10), actor=2), MEMBERS, W)
    assert key not in s and r.closed[0]["closed"]["signal"] == "mr_comment"


def test_mm_mention_mr_acked_by_approve():
    s = {}
    gl.on_mm(s, mm(T(0), actor=2, mentions=["sh"], mr_iids=[7]), MEMBERS, W, "mr", 7)
    r = gl.on_mr_event(s, mr(T(10), "mr_approved", actor=1, reviewers=[1], approved=[1]), MEMBERS, W)
    assert "mm:1234:p1:mr7" not in s
    assert any(c["item_key"] == "mm:1234:p1:mr7" for c in r.closed)


def test_mm_two_mentions_need_both():
    s = {}
    gl.on_mm(s, mm(T(0), actor=1, mentions=["ea", "ms"], issue_iids=[12]), MEMBERS, W, "issue", 12)
    key = "mm:1234:p1:is12"
    gl.on_issue_note(s, note(T(5), actor=2, noteable="Issue", iid=12), MEMBERS)
    assert key in s
    gl.on_timer(s, ms(1440))
    assert [n["member_id"] for n in gl.gap_message("x", s[key], 0)["notify"]] == [3]  # 남은 사람만
    gl.on_issue_note(s, note(T(1500), actor=3, noteable="Issue", iid=12), MEMBERS)
    assert key not in s


def test_mm_self_mention_ignored():
    s = {}
    gl.on_mm(s, mm(T(0), actor=1, mentions=["sh"], mr_iids=[7]), MEMBERS, W, "mr", 7)
    assert not gl._items(s)


# ---------- 4·5. issue ----------

def test_unassigned_then_assigned():
    s = {}
    gl.on_issue_event(s, issue(T(0)), MEMBERS, W)
    key = "unassigned:1234:12"
    assert [r["member_id"] for r in s[key]["recipients"]] == [1, 2, 3]
    assert s[key]["due_at"] == ms(2880)
    r = gl.on_issue_event(s, issue(T(10), assignees=[2]), MEMBERS, W)
    assert key not in s and r.closed[0]["closed"]["signal"] == "assigned"
    assert "issue:1234:12" in s and s["issue:1234:12"]["due_at"] == ms(10 + 4320)


def test_self_assigned_issue_no_item():
    s = {}
    gl.on_issue_event(s, issue(T(0), assignees=[1]), MEMBERS, W)
    assert not gl._items(s)


def test_issue_closes_only_on_issue_close():
    s = {}
    gl.on_issue_event(s, issue(T(0), assignees=[2]), MEMBERS, W)
    gl.on_issue_note(s, note(T(5), actor=2, noteable="Issue", iid=12), MEMBERS)
    assert "issue:1234:12" in s
    assert types(gl.on_timer(s, ms(4320))) == [("gap_opened", "issue")]
    r = gl.on_issue_event(s, issue(T(5000), assignees=[2], state="closed"), MEMBERS, W)
    assert types(r) == [("gap_closed", "issue")]


def test_issue_reassigned():
    s = {}
    gl.on_issue_event(s, issue(T(0), assignees=[2]), MEMBERS, W)
    gl.on_issue_event(s, issue(T(5), assignees=[3]), MEMBERS, W)
    rs = s["issue:1234:12"]["recipients"]
    assert [(r["member_id"], r["dismissed"]) for r in rs] == [(2, True), (3, False)]


# ---------- 6. merge ----------

def test_merge_wait_after_ready_and_approved():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1], draft=True), MEMBERS, W)
    gl.on_mr_event(s, mr(T(10), "mr_approved", actor=1, reviewers=[1], approved=[1], draft=True), MEMBERS, W)
    assert "merge:1234:7" not in s  # 아직 Draft
    gl.on_mr_event(s, mr(T(20), reviewers=[1], approved=[1]), MEMBERS, W)
    item = s["merge:1234:7"]
    # v2.1: Approve한 리뷰어만 받는 사람, 작성자는 보낸 것(actor)
    assert [(r["member_id"], r["reason"]) for r in item["recipients"]] == [(1, "reviewer")]
    assert item["actor"]["member_id"] == 2
    assert types(gl.on_timer(s, ms(20 + 1440))) == [("gap_opened", "merge")]
    r = gl.on_mr_event(s, mr(T(1500), "mr_merged", actor=1, reviewers=[1], approved=[1], state="merged"),
                       MEMBERS, W)
    assert types(r) == [("gap_closed", "merge")]


def test_merge_wait_cancelled_by_unapprove_and_reopens():
    s = {}
    gl.on_mr_event(s, mr(T(0), "mr_approved", actor=1, reviewers=[1], approved=[1]), MEMBERS, W)
    assert "merge:1234:7" in s
    gl.on_mr_event(s, mr(T(5), "mr_unapproved", actor=1, reviewers=[1]), MEMBERS, W)
    assert "merge:1234:7" not in s
    gl.on_mr_event(s, mr(T(9), "mr_approved", actor=1, reviewers=[1], approved=[1]), MEMBERS, W)
    assert s["merge:1234:7"]["changed_at"] == ms(9)


# ---------- 7. change ----------

def test_change_needs_reviewer_with_role():
    s = {}
    gl.on_push(s, commit(T(0), ["docs/openapi.json"]), MEMBERS, RULES, W)
    assert not gl._items(s)  # MR 전에는 안 연다
    gl.on_branch_mr(s, mr(T(5), "mr_opened", draft=True), MEMBERS, RULES, W)
    assert not gl._items(s)  # Draft
    gl.on_branch_mr(s, mr(T(10)), MEMBERS, RULES, W)
    item = s["change:1234:7:1"]
    assert item["recipients"][0]["member_id"] == 2 and item["suggest"] == [1, 3]
    assert "성현님, 민수님" in item["summary"][0]
    r = gl.on_branch_mr(s, mr(T(20), reviewers=[3]), MEMBERS, RULES, W)
    assert "change:1234:7:1" not in s and r.closed[0]["closed"]["by"]["member_id"] == 3


def test_change_already_has_reviewer():
    s = {}
    gl.on_push(s, commit(T(0), ["docs/openapi.json"]), MEMBERS, RULES, W)
    gl.on_branch_mr(s, mr(T(10), reviewers=[1]), MEMBERS, RULES, W)
    assert not gl._items(s)


def test_change_push_after_mr_and_notify_all_rule():
    s = {}
    gl.on_branch_mr(s, mr(T(0), reviewers=[1]), MEMBERS, RULES, W)
    gl.on_push(s, commit(T(5), ["backend/a/migrations/0002.py"]), MEMBERS, RULES, W)
    assert not gl._items(s)  # notify_all이라 작성자 빼고 누구든 리뷰어면 됨
    s2 = {}
    gl.on_branch_mr(s2, mr(T(0)), MEMBERS, RULES, W)
    gl.on_push(s2, commit(T(5), ["backend/a/migrations/0002.py"]), MEMBERS, RULES, W)
    assert s2["change:1234:7:2"]["summary"][1] == "pull 후 migrate 필요"


def test_change_merge_clears_branch():
    s = {}
    gl.on_push(s, commit(T(0), ["docs/openapi.json"]), MEMBERS, RULES, W)
    gl.on_branch_mr(s, mr(T(1)), MEMBERS, RULES, W)
    gl.on_branch_mr(s, mr(T(2), "mr_merged", state="merged"), MEMBERS, RULES, W)
    assert s == {}


# ---------- 버튼·타이머 ----------

def test_item_action_is_ignored():
    """v2.1: 대시보드 버튼이 없다. 리플레이에 남은 item_action은 아무것도 안 바꾼다."""
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    gl.on_timer(s, ms(1440))
    r = gl.on_action(s, action(T(1500), "review:1234:7:1", 1), MEMBERS)
    assert not r.closed and not r.messages and "review:1234:7:1" in s


def test_late_signal_catches_up_gap_first():
    """워터마크가 늦어 타이머보다 해결 신호가 먼저 와도, 마감 뒤 신호면 정체 -> 닫힘 순서로 나간다."""
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    r = gl.on_mr_event(s, mr(T(1500), "mr_approved", actor=1, reviewers=[1], approved=[1]), MEMBERS, W)
    assert types(r)[:2] == [("gap_opened", "review"), ("gap_closed", "review")]


def test_timer_only_once():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    assert len(gl.on_timer(s, ms(1440)).messages) == 1
    assert gl.on_timer(s, ms(1500)).messages == []


def test_message_shape():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    m = gl.on_timer(s, ms(1440)).messages[0]
    assert m["message_id"] == "gap_opened:review:1234:7:1"
    assert m["item"]["target"] == {"mr_iid": 7, "issue_iid": 12, "branch": "12-login", "url": "https://lab/mr/7"}
    assert [n["member_id"] for n in m["notify"]] == [1] and [c["member_id"] for c in m["cc"]] == [2]



# ---------- v2.1: 머지 대기 받는 사람 ----------

def test_merge_recipients_follow_approvers():
    s = {}
    gl.on_mr_event(s, mr(T(0), "mr_approved", actor=1, reviewers=[1, 3], approved=[1]), MEMBERS, W)
    rs = lambda: [(r["member_id"], r["dismissed"]) for r in s["merge:1234:7"]["recipients"]]
    assert rs() == [(1, False)]
    gl.on_mr_event(s, mr(T(5), "mr_approved", actor=3, reviewers=[1, 3], approved=[1, 3]), MEMBERS, W)
    assert rs() == [(1, False), (3, False)]
    gl.on_mr_event(s, mr(T(9), "mr_unapproved", actor=1, reviewers=[1, 3], approved=[3]), MEMBERS, W)
    assert rs() == [(1, True), (3, False)]  # 한 명만 취소하면 그 사람만 빠짐
    r = gl.on_mr_event(s, mr(T(20), "mr_merged", actor=2, reviewers=[1, 3], approved=[3], state="merged"),
                       MEMBERS, W)
    assert [c["status"] for c in r.closed if c["kind"] == "merge"] == ["resolved"]  # 누가 머지해도 닫힘


# ---------- v2.1: issue_comment ----------

def inote(at, actor, prefix=None, resolved=False, disc="t1", author=1, assignees=(2,), state="opened", iid=16):
    return {"event_type": "note_created", "project_id": 1234, "occurred_at": at, "actor": {"member_id": actor},
            "refs": {"issue_iid": iid},
            "data": {"noteable_type": "Issue", "noteable_iid": iid, "discussion_id": disc, "prefix": prefix,
                     "resolved_mark": resolved, "body_preview": ("[질문] " if prefix else "") + "API 에러 응답 형식이 뭔가요?", "system": False,
                     "issue_author_member_id": author, "issue_assignees": list(assignees),
                     "issue_state": state, "issue_title": "API 에러", "issue_url": "https://lab/is/16"}}


def test_issue_comment_turns():
    key = "issue_comment:1234:16:t1"
    cases = [  # (단 사람, 작성자, 담당자, 받는 사람, reason)
        (1, 1, (2,), [2], "assignee"),   # 작성자가 달면 담당자
        (2, 1, (2,), [1], "author"),     # 담당자가 달면 작성자
        (3, 1, (2,), [2], "assignee"),   # 제3자는 담당자
        (3, 1, (), [1], "author"),       # 담당자 없으면 작성자
    ]
    for by, author, assignees, want, reason in cases:
        s = {}
        gl.on_issue_note(s, inote(T(0), by, "question", author=author, assignees=assignees), MEMBERS, W)
        item = s[key]
        assert [r["member_id"] for r in item["recipients"]] == want and item["recipients"][0]["reason"] == reason
        assert item["kind"] == "issue_comment" and item["subtype"] == "question"
        assert item["actor"]["member_id"] == by and item["due_at"] == ms(W["comment"])
        assert item["target"]["issue_iid"] == 16 and item["summary"] == ["[질문] API 에러 응답 형식이 뭔가요?"]
        assert item["title"] == "#16 API 에러 — API 에러 응답 형식이 뭔가요?"


def test_issue_comment_self_and_no_prefix_make_nothing():
    s = {}
    gl.on_issue_note(s, inote(T(0), 1, "question", author=1, assignees=(1,)), MEMBERS, W)  # 자기 이슈를 자기가 맡음
    gl.on_issue_note(s, inote(T(1), 2, None, disc="t2"), MEMBERS, W)  # 머리말 없음
    gl.on_issue_note(s, inote(T(2), 2, "required", disc="t3", state="closed"), MEMBERS, W)  # 닫힌 이슈
    assert not gl._items(s)


def test_issue_comment_closed_only_by_recipient_reply_not_issue_close():
    s = {}
    key = "issue_comment:1234:16:t1"
    gl.on_issue_event(s, issue(T(0), actor=1, author=1, assignees=[2], iid=16), MEMBERS, W)
    gl.on_issue_note(s, inote(T(1), 1, "required"), MEMBERS, W)  # 작성자(1) -> 담당자(2) 차례
    gl.on_timer(s, ms(1 + 1440))
    assert s[key]["status"] == "gap"
    gl.on_issue_note(s, inote(T(1500), 3, resolved=True), MEMBERS, W)  # 받는 사람도 질문한 사람도 아닌 사람
    assert key in s
    r = gl.on_issue_event(s, issue(T(1600), actor=2, author=1, assignees=[2], state="closed", iid=16), MEMBERS, W)
    assert [c["kind"] for c in r.closed] == ["issue"] and key in s  # 이슈가 닫혀도 남음
    r = gl.on_issue_note(s, inote(T(1700), 2, resolved=True), MEMBERS, W)
    assert types(r) == [("gap_closed", "issue_comment")] and r.closed[0]["closed"]["signal"] == "resolved_reply"
    assert gl.slot_of_key(key) == "is:1234:16"


def test_issue_comment_keeps_recipient_when_assignee_changes():
    s = {}
    gl.on_issue_event(s, issue(T(0), actor=1, author=1, assignees=[2], iid=16), MEMBERS, W)
    gl.on_issue_note(s, inote(T(1), 1, "question"), MEMBERS, W)
    gl.on_issue_event(s, issue(T(2), actor=1, author=1, assignees=[3], iid=16), MEMBERS, W)
    assert [r["member_id"] for r in s["issue_comment:1234:16:t1"]["recipients"]] == [2]


# ---------- v2.1: 확장 kind는 기본으로 끔 ----------

def test_extension_kinds_off_by_default(monkeypatch):
    monkeypatch.setattr(gl, "ENABLED_KINDS", set(gl.MVP_KINDS.split(",")))
    s = {}
    gl.on_issue_event(s, issue(T(0), assignees=[]), MEMBERS, W)  # unassigned 안 생김
    assert not gl._items(s)
    s = {}
    gl.on_push(s, commit(T(0), ["docs/openapi.json"]), MEMBERS, RULES, W)
    gl.on_branch_mr(s, mr(T(1)), MEMBERS, RULES, W)  # change 안 생김
    assert not gl._items(s)
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)  # review는 생김
    assert list(gl._items(s)) == ["review:1234:7:1"]


def test_issue_comment_closed_by_asker_v22():
    s = {}
    key = "issue_comment:1234:16:t1"
    gl.on_issue_note(s, inote(T(0), 1, "question", author=1, assignees=(2,)), MEMBERS, W)  # 1이 질문 -> 2 차례
    r = gl.on_issue_note(s, inote(T(30), 1, resolved=True), MEMBERS, W)
    assert key not in s and r.closed[0]["closed"]["signal"] == "asker_resolved"


def test_issue_reassigned_back_reopens():
    # 12/20 시나리오 S5: 담당자를 작성자로 바꿔 닫힌 뒤 다시 지정하면 이슈 항목이 새로 열린다
    s = {}
    gl.on_issue_event(s, issue(T(0), author=1, assignees=[2]), MEMBERS, W)
    r = gl.on_issue_event(s, issue(T(1), author=1, assignees=[1]), MEMBERS, W)
    assert r.closed and r.closed[0]["status"] == "dismissed" and not gl._items(s)
    gl.on_issue_event(s, issue(T(2), author=1, assignees=[2]), MEMBERS, W)
    assert list(gl._items(s)) == ["issue:1234:12"]


# ---------- v2.4 (12/20) 코멘트 수정 ----------

def edited(ev, prefix, note_id=501, body="여기 null 체크 필요해요"):
    e = {**ev, "event_type": "note_updated", "refs": {**ev["refs"], "note_id": note_id},
         "data": {**ev["data"], "prefix": prefix, "body_preview": (f"[{prefix}] " if prefix else "") + body}}
    return e


def opened_comment(s):
    gl.on_mr_event(s, mr(T(0)), MEMBERS, W)
    first = note(T(1), actor=1, body_prefix="suggestion")
    first["refs"]["note_id"] = 501
    gl.on_mr_note(s, first, MEMBERS, W)
    return first


def test_edit_changes_prefix_in_place():
    s = {}
    first = opened_comment(s)
    r = gl.on_mr_note(s, edited(first, "required"), MEMBERS, W)
    item = s["comment:1234:7:d1"]
    assert item["subtype"] == "required" and item["summary"] == ["[required] 여기 null 체크 필요해요"]
    assert not r.closed and len(gl._items(s)) == 1


def test_edit_removing_prefix_closes_and_readding_reopens():
    s = {}
    first = opened_comment(s)
    r = gl.on_mr_note(s, edited(first, None, body="그냥 메모"), MEMBERS, W)
    assert r.closed[0]["closed"]["signal"] == "prefix_removed" and r.closed[0]["status"] == "dismissed"
    assert not gl._items(s)
    gl.on_mr_note(s, edited(first, "question"), MEMBERS, W)  # 실수였으면 다시 달면 다시 열린다
    assert s["comment:1234:7:d1"]["subtype"] == "question"


def test_edit_adding_prefix_opens_item():
    s = {}
    gl.on_mr_event(s, mr(T(0)), MEMBERS, W)
    plain = note(T(1), actor=1)
    plain["refs"]["note_id"] = 700
    gl.on_mr_note(s, plain, MEMBERS, W)
    assert not gl._items(s)
    gl.on_mr_note(s, edited(plain, "required", note_id=700), MEMBERS, W)
    assert s["comment:1234:7:d1"]["note_id"] == 700


def test_edit_of_other_reply_does_not_touch_item():
    s = {}
    first = opened_comment(s)
    reply = edited(first, None, note_id=999, body="참고로 이것도")  # 같은 스레드의 다른 답글을 고침
    r = gl.on_mr_note(s, reply, MEMBERS, W)
    assert not r.closed and s["comment:1234:7:d1"]["subtype"] == "suggestion"


def test_issue_comment_edit_prefix_removed():
    s = {}
    gl.on_issue_event(s, issue(T(0), author=1, assignees=[2]), MEMBERS, W)
    q = inote(T(1), actor=2, prefix="question", author=1, assignees=(2,))
    q["refs"]["note_id"] = 41
    gl.on_issue_note(s, q, MEMBERS, W)
    key = "issue_comment:1234:16:t1"
    assert key in s
    r = gl.on_issue_note(s, edited(q, None, note_id=41), MEMBERS, W)
    assert r.closed[0]["closed"]["signal"] == "prefix_removed"


# ---------- v2.5 (12/22): Draft인 동안은 리뷰·코멘트 항목을 열지 않는다 ----------

def test_draft_review_opens_only_after_ready():
    s = {}
    r = gl.on_mr_event(s, mr(T(0), "mr_opened", reviewers=[1], draft=True), MEMBERS, W)
    assert "review:1234:7:1" not in s and not r.add_timers  # Draft: 리뷰어를 지정해도 안 열림
    r = gl.on_mr_event(s, mr(T(30), reviewers=[1]), MEMBERS, W)  # Mark as ready
    assert "review:1234:7:1" in s and r.add_timers == [ms(30 + 1440)]  # 기다리는 시간은 Ready부터
    gl.on_mr_event(s, mr(T(40), reviewers=[1], draft=True), MEMBERS, W)  # 다시 Draft로 되돌려도
    assert "review:1234:7:1" in s  # 이미 열린 리뷰는 그대로


def test_draft_mr_comment_does_not_open():
    s = {}
    gl.on_mr_event(s, mr(T(0), "mr_opened", reviewers=[1], draft=True), MEMBERS, W)
    ev = note(T(5), actor=1, body_prefix="question")
    ev["data"]["mr_draft"] = True
    gl.on_mr_note(s, ev, MEMBERS, W)
    assert not [k for k in s if k.startswith("comment:")]
    # 코멘트 웹훅에 상태가 없으면 마지막으로 본 MR 상태(Draft)를 쓴다
    gl.on_mr_note(s, note(T(6), actor=1, body_prefix="question", disc="d2"), MEMBERS, W)
    assert not [k for k in s if k.startswith("comment:")]
    # Ready 뒤에 단 코멘트는 연다
    gl.on_mr_event(s, mr(T(10), reviewers=[1]), MEMBERS, W)
    gl.on_mr_note(s, note(T(11), actor=1, body_prefix="question", disc="d3"), MEMBERS, W)
    assert "comment:1234:7:d3" in s
