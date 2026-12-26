"""pytest pipeline/normalizer -q"""

from datetime import datetime, timezone

from members import Members
from normalize import extract_refs, normalize, parse_ts, tick, to_ms

M = Members([
    {"member_id": 1, "name": "성현", "gitlab_username": "tjdgus1947", "gitlab_user_id": 32643,
     "mm_username": "sunghyun", "emails": ["sunghyun@example.com"]},
    {"member_id": 2, "name": "은아", "gitlab_username": "dmsdk702", "gitlab_user_id": 32665,
     "mm_username": "euna", "emails": ["euna@example.com"]},
])
AT = "2026-12-05T05:02:03Z"


def env(source_event, payload, source="gitlab"):
    return {"schema_version": 1, "source": source, "source_event": source_event,
            "delivery_id": "d1", "received_at": AT, "payload": payload}


PUSH = {
    "object_kind": "push", "ref": "refs/heads/feature/12-gap-api",
    "before": "b" * 40, "after": "a1b2c3d" + "0" * 33, "user_username": "dmsdk702",
    "project_id": 1234, "total_commits_count": 2,
    "commits": [
        {"id": "c1" + "0" * 38, "message": "응답 필드 정리\n", "timestamp": "2026-12-01T10:00:00+09:00",
         "author": {"name": "Euna", "email": "euna@example.com"},
         "added": [], "modified": ["docs/openapi.json"], "removed": []},
        {"id": "c2" + "0" * 38, "message": "봇 커밋", "timestamp": "2026-12-05T13:00:00+09:00",
         "author": {"name": "bot", "email": "bot@ci"},
         "added": ["x.txt"], "modified": [], "removed": []},
    ],
}


def test_push_splits_into_push_and_commits():
    evs = normalize(env("Push Hook", PUSH), M, 1234)
    assert [e["event_type"] for e in evs] == ["push", "commit", "commit"]
    push, c1, c2 = evs
    assert push["dedup_key"] == f"gitlab:push:1234:feature/12-gap-api:{PUSH['after']}"
    assert push["data"]["commit_shas"] == [c1["refs"]["commit_sha"], c2["refs"]["commit_sha"]]
    assert push["actor"]["member_id"] == 2
    # 판정 시각은 push 받은 시각. 커밋 작성 시각(12/1)이 아님
    assert c1["occurred_at"] == AT
    assert c1["dedup_key"] == "gitlab:commit:" + "c1" + "0" * 38
    assert c1["data"]["files"]["modified"] == ["docs/openapi.json"]
    assert c1["data"]["message"] == "응답 필드 정리"
    # 커밋 작성자가 팀원 표에 없으면 push한 사람으로
    assert c2["actor"]["member_id"] == 2


def test_event_id_is_stable():
    a = normalize(env("Push Hook", PUSH), M, 1234)
    b = normalize(env("Push Hook", PUSH), M, 1234)
    assert [e["event_id"] for e in a] == [e["event_id"] for e in b]


def test_branch_delete_push_is_ignored():
    assert normalize(env("Push Hook", {**PUSH, "after": "0" * 40}), M, 1234) == []


def test_unknown_pusher_is_bot():
    evs = normalize(env("Push Hook", {**PUSH, "user_username": "gitlab-ci", "commits": []}), M, 1234)
    assert evs[0]["actor"] == {"member_id": None, "gitlab_username": "gitlab-ci", "mm_username": None}


MR = {
    "object_kind": "merge_request", "user": {"username": "dmsdk702"}, "project": {"id": 1234},
    "object_attributes": {"iid": 7, "title": "정체 목록 API", "source_branch": "feature/12-gap-api",
                          "target_branch": "develop", "action": "open", "url": "https://lab/x/-/merge_requests/7",
                          "updated_at": "2026-12-05 05:10:00 UTC"},
    "reviewers": [{"username": "tjdgus1947"}, {"username": "outsider"}],
}


def test_mr_opened_with_reviewers():
    (e,) = normalize(env("Merge Request Hook", MR), M, 1234)
    assert e["event_type"] == "mr_opened"
    assert e["occurred_at"] == "2026-12-05T05:10:00Z"
    assert e["data"]["reviewers"] == [1]
    assert e["dedup_key"] == "gitlab:mr:7:open:2026-12-05T05:10:00Z"


def test_mr_actions():
    def kind(action):
        p = {**MR, "object_attributes": {**MR["object_attributes"], "action": action}}
        evs = normalize(env("Merge Request Hook", p), M, 1234)
        return evs[0]["event_type"] if evs else None
    assert kind("approved") == "mr_approved"
    assert kind("merge") == "mr_merged"
    assert kind("close") == "mr_closed"
    assert kind("unapproved") == "mr_unapproved"
    assert kind("approval") is None


def test_note_on_mr():
    p = {"object_kind": "note", "user": {"username": "tjdgus1947"}, "project": {"id": 1234},
         "object_attributes": {"id": 991, "note": "확인했어요 " * 50, "noteable_type": "MergeRequest",
                               "created_at": "2026-12-05T06:00:00Z"},
         "merge_request": {"iid": 7, "source_branch": "feature/12-gap-api"}}
    (e,) = normalize(env("Note Hook", p), M, 1234)
    assert (e["event_type"], e["refs"]["mr_iid"], e["refs"]["note_id"]) == ("note_created", 7, 991)
    assert e["refs"]["branch"] == "feature/12-gap-api"
    assert len(e["data"]["body_preview"]) == 200 and e["dedup_key"] == "gitlab:note:991"


def test_issue_changed():
    p = {"object_kind": "issue", "user": {"username": "tjdgus1947"}, "project": {"id": 1234},
         "object_attributes": {"iid": 12, "action": "close", "state": "closed", "milestone_id": 3,
                               "title": "로그인", "url": "u", "author_id": 32665, "assignee_ids": [32643],
                               "updated_at": "2026-12-05T07:00:00Z"}}
    (e,) = normalize(env("Issue Hook", p), M, 1234)
    assert e["data"] == {"iid": 12, "action": "close", "state": "closed", "milestone_id": 3,
                         "title": "로그인", "url": "u", "description": "", "author_member_id": 2, "assignees": [1]}
    # 최상위 assignees(username)가 있으면 그걸 쓴다
    p["assignees"] = [{"username": "dmsdk702"}]
    (e,) = normalize(env("Issue Hook", p), M, 1234)
    assert e["data"]["assignees"] == [2]


def test_issue_reassign_without_updated_at_is_not_a_duplicate():
    # 12/21 실제 웹훅: 성현 지정(updated_at 올라감) 직후 은아로 바꾸면 updated_at이 그대로고 changes에도 없다
    base = {"object_kind": "issue", "user": {"username": "dmsdk702"}, "project": {"id": 1234}}
    a = {"iid": 40, "action": "update", "state": "opened", "author_id": 32665,
         "updated_at": "2026-12-21T11:30:16.489+09:00"}
    first = {**base, "object_attributes": {**a, "assignee_ids": [32643]}, "assignees": [{"username": "tjdgus1947"}],
             "changes": {"updated_at": {"previous": "x", "current": "y"}, "assignees": {}}}
    second = {**base, "object_attributes": {**a, "assignee_ids": [32665]}, "assignees": [{"username": "dmsdk702"}],
              "changes": {"assignees": {}}}
    (e1,) = normalize(env("Issue Hook", first), M, 1234)
    (e2,) = normalize(env("Issue Hook", second), M, 1234)
    assert e1["dedup_key"] != e2["dedup_key"]
    assert e2["data"]["assignees"] == [2]
    # 같은 웹훅이 다시 와도(재전송) 한 번만
    (e3,) = normalize(env("Issue Hook", second), M, 1234)
    assert e3["dedup_key"] == e2["dedup_key"]


def test_note_prefix_and_resolved_mark():
    def note(body, ntype="MergeRequest"):
        p = {"object_kind": "note", "user": {"username": "dmsdk702"}, "project": {"id": 1234},
             "object_attributes": {"id": 5, "note": body, "noteable_type": ntype,
                                   "created_at": "2026-12-05T06:00:00Z"},
             "merge_request": {"iid": 7, "source_branch": "12-로그인", "author_id": 32643}}
        (e,) = normalize(env("Note Hook", p), M, 1234)
        return e["data"]
    d = note("[필수] 비밀번호를 해시해 주세요")
    assert d["prefix"] == "required" and d["resolved_mark"] is False and d["mr_author_member_id"] == 1
    assert note("  [질문] 왜요?")["prefix"] == "question"
    assert note("[제안] 분리하면 좋아요")["prefix"] == "suggestion"
    assert note("머리말 없는 코멘트")["prefix"] is None
    assert note("고쳤습니다. 해결했어요!")["resolved_mark"] is True


def test_mr_event_carries_current_state():
    a = {**MR["object_attributes"], "action": "update", "draft": True}
    p = {**MR, "object_attributes": a,
         "reviewers": [{"username": "dmsdk702", "state": "approved"}, {"username": "tjdgus1947", "state": "unreviewed"}]}
    (e,) = normalize(env("Merge Request Hook", p), M, 1234)
    assert e["data"]["draft"] is True and e["data"]["reviewers"] == [2, 1] and e["data"]["approved_by"] == [2]


def test_mattermost_extracts_refs():
    p = {"channel_id": "ch1", "post_id": "p1", "user_name": "euna", "timestamp": "1796360000000",
         "text": "@sunghyun !7 반영했어요 #12 https://lab.ssafy.com/a/b/-/merge_requests/9 색상은 #fff"}
    (e,) = normalize(env("outgoing", p, source="mattermost"), M, 1234)
    assert e["project_id"] == 1234 and e["actor"]["member_id"] == 2
    assert e["data"]["mr_iids"] == [7, 9]
    assert e["data"]["issue_iids"] == [12]
    assert e["data"]["mentions"] == ["sunghyun"]
    assert e["dedup_key"] == "mm:post:p1"


def test_mattermost_drops_bot_posts():
    """우리 봇이 올린 글(정체 알림·지금 공유하기)은 버린다. 안 그러면 글 속 #12가 방금 알린 정체를 닫는다."""
    for name in ("FlowLab", "소통 비서"):  # 소통 비서 = 12/21까지 쓰던 이름
        p = {"channel_id": "ch1", "post_id": "p2", "user_name": "euna", "timestamp": "1796360000000",
             "text": f"[{name}] @sunghyun 은아님이 바꿨어요: feat: API 수정 (#12)"}
        assert normalize(env("outgoing", p, source="mattermost"), M, 1234) == []


def test_extract_refs_ignores_url_fragments():
    assert extract_refs("https://x.com/page#3 와 a!2")["issue_iids"] == []
    assert extract_refs("https://x.com/page#3 와 a!2")["mr_iids"] == []


def test_unused_hooks_are_dropped():
    assert normalize(env("Pipeline Hook", {}), M, 1234) == []


def test_timestamps():
    assert parse_ts("2026-12-05T14:02:03+09:00") == datetime(2026, 12, 5, 5, 2, 3, tzinfo=timezone.utc)
    assert parse_ts("2026-12-05 05:02:03 UTC") == datetime(2026, 12, 5, 5, 2, 3, tzinfo=timezone.utc)
    assert parse_ts(1796360000) == parse_ts("1796360000000")
    assert to_ms(AT) == 1796446923000


def test_tick():
    t = tick(1234, datetime(2026, 12, 5, 8, 0, tzinfo=timezone.utc))
    assert t["event_type"] == "tick" and t["dedup_key"] == "tick:1234:2026-12-05T08:00:00Z"
    assert all(v is None for v in t["refs"].values())


def test_real_ssafy_mr_payload():
    """12/7 SSAFY GitLab에서 실제로 받은 MR 웹훅 (!5, 리뷰어 은아). 이메일은 가려져 있다."""
    import json
    from pathlib import Path
    p = json.loads((Path(__file__).parents[2] / "samples" / "gitlab_mr.json").read_text(encoding="utf-8"))
    real = Members([
        {"member_id": 1, "name": "성현", "gitlab_username": "tjdgus1947", "gitlab_user_id": 32643},
        {"member_id": 2, "name": "은아", "gitlab_username": "dmsdk702", "gitlab_user_id": 32665},
    ])
    (e,) = normalize(env("Merge Request Hook", p), real, 1515083)
    assert e["event_type"] == "mr_opened" and e["project_id"] == 1515083
    assert e["refs"]["mr_iid"] == 5 and e["refs"]["branch"] == "feature/4-detector-change"
    assert e["data"]["reviewers"] == [2]
    assert e["data"]["author_member_id"] == 1
    assert e["occurred_at"] == "2026-12-07T06:05:57Z"  # +09:00 -> UTC


def test_real_ssafy_mr_merge_payload():
    """12/7 실제 머지 웹훅 (!6, 은아가 머지). 이 이벤트는 시각이 '2026-12-07 15:59:18 +0900' 형식으로 온다."""
    import json
    from pathlib import Path
    p = json.loads((Path(__file__).parents[2] / "samples" / "gitlab_mr_merge.json").read_text(encoding="utf-8"))
    real = Members([
        {"member_id": 1, "name": "성현", "gitlab_username": "tjdgus1947", "gitlab_user_id": 32643},
        {"member_id": 2, "name": "은아", "gitlab_username": "dmsdk702", "gitlab_user_id": 32665},
    ])
    (e,) = normalize(env("Merge Request Hook", p), real, 1515083)
    assert e["event_type"] == "mr_merged" and e["refs"]["mr_iid"] == 6
    assert e["actor"]["member_id"] == 2  # 머지한 사람
    assert e["occurred_at"] == "2026-12-07T06:59:18Z"


def test_real_ssafy_push_envelope():
    """12/8 GitLab 웹훅 Test(Push events)로 실제 터널을 거쳐 받은 raw.gitlab 봉투. 이메일은 가렸다."""
    import json
    from pathlib import Path
    envelope = json.loads(
        (Path(__file__).parents[2] / "samples" / "raw_gitlab_push_real.json").read_text(encoding="utf-8"))
    events = normalize(envelope, M, 1515083)
    push, commits = events[0], events[1:]
    assert push["event_type"] == "push" and push["project_id"] == 1515083
    assert push["refs"]["branch"] == "develop"
    assert push["dedup_key"] == "gitlab:push:1515083:develop:c8b2b5a1ced89cd388fb81af544d57c0451d7845"
    assert {c["refs"]["commit_sha"] for c in commits} == {
        "c66a3a776dcbbfa3083c11d3fa4af45e2a3e7e9a",
        "49418e835c61117e64dcfb59c54ea20d05eb062c",
        "c8b2b5a1ced89cd388fb81af544d57c0451d7845",
    }
    assert all(c["event_type"] == "commit" for c in commits)


def test_real_ssafy_note_reply_thread():
    """12/8 실제 MR 답글 (!10, 은아 코멘트에 성현이 답글). GitLab 웹훅 로그의 요청 본문, 이메일은 가려져 있다."""
    import json
    from pathlib import Path
    p = json.loads((Path(__file__).parents[2] / "samples" / "gitlab_note_reply.json").read_text(encoding="utf-8"))
    (e,) = normalize(env("Note Hook", p), M, 1515083)
    assert e["event_type"] == "note_created" and e["refs"]["mr_iid"] == 10
    assert e["refs"]["branch"] == "feature/7-real-webhook"
    assert e["data"]["discussion_id"] == "3ffe4a251816f6751a71ec9ff04b001322194f76"  # 은아 코멘트와 같은 스레드
    assert e["data"]["note_type"] == "DiscussionNote"
    assert e["data"]["system"] is False
    assert e["occurred_at"] == "2026-12-08T08:44:20Z"


def test_note_on_issue_carries_author_assignees_and_full_body():
    # 12/14 v1.4: issue_comment 차례 판정용. Note Hook의 issue 객체는 GitLab 사용자 id
    p = {"object_kind": "note", "user": {"username": "tjdgus1947"}, "project": {"id": 1234},
         "object_attributes": {"id": 77, "note": "[질문] " + "가" * 2500, "noteable_type": "Issue",
                               "discussion_id": "d1", "created_at": "2026-12-05T06:00:00Z"},
         "issue": {"iid": 16, "author_id": 32665, "assignee_ids": [32643], "state": "opened",
                   "title": "API 에러", "url": "u16"}}
    (e,) = normalize(env("Note Hook", p), M, 1234)
    d = e["data"]
    assert (d["issue_author_member_id"], d["issue_assignees"], d["issue_state"]) == (2, [1], "opened")
    assert d["prefix"] == "question" and len(d["body"]) == 2000 and len(d["body_preview"]) == 200
    # MR 코멘트는 이슈 칸이 비어 있다
    p2 = {"object_kind": "note", "user": {"username": "tjdgus1947"}, "project": {"id": 1234},
          "object_attributes": {"id": 78, "note": "hi", "noteable_type": "MergeRequest",
                                "created_at": "2026-12-05T06:00:00Z"},
          "merge_request": {"iid": 7, "source_branch": "7-a"}}
    (e2,) = normalize(env("Note Hook", p2), M, 1234)
    assert e2["data"]["issue_assignees"] == [] and e2["data"]["body"] == "hi"


def test_note_position_only_for_diff_note():
    def mk(typ, pos):
        p = {"object_kind": "note", "user": {"username": "tjdgus1947"}, "project": {"id": 1234},
             "object_attributes": {"id": 79, "note": "[필수] 여기", "noteable_type": "MergeRequest", "type": typ,
                                   "position": pos, "created_at": "2026-12-05T06:00:00Z"},
             "merge_request": {"iid": 7, "source_branch": "7-a"}}
        (e,) = normalize(env("Note Hook", p), M, 1234)
        return e["data"]["position"]
    new = {"old_path": "src/a.vue", "new_path": "src/components/GapList.vue", "old_line": None, "new_line": 42}
    old = {"old_path": "src/old.vue", "new_path": "src/old.vue", "old_line": 7, "new_line": None}
    assert mk("DiffNote", new) == {"file": "src/components/GapList.vue", "line": 42}
    assert mk("DiffNote", old) == {"file": "src/old.vue", "line": 7}  # 지운 줄
    assert mk("DiscussionNote", new) is None and mk(None, None) is None


def test_approval_uses_received_time_not_mr_updated_at():
    """12/15 실제 데이터: 승인은 MR updated_at을 안 바꾼다. 받은 시각으로 판정해야 머지 대기가 바로 정체가 안 된다."""
    for action in ("approved", "unapproved"):
        p = {**MR, "object_attributes": {**MR["object_attributes"], "action": action}}
        e_env = env("Merge Request Hook", p)
        (e,) = normalize(e_env, M, 1234)
        assert e["occurred_at"] == e_env["received_at"] != MR["object_attributes"]["updated_at"]
    p = {**MR, "object_attributes": {**MR["object_attributes"], "action": "update"}}
    (e,) = normalize(env("Merge Request Hook", p), M, 1234)
    assert e["occurred_at"] == "2026-12-05T05:10:00Z"  # 나머지는 그대로 updated_at


def test_prefix_survives_rich_text_escaping():
    """GitLab 새 편집기는 "[질문]"을 "\\[질문\\]"으로 보낸다."""
    from normalize import comment_prefix
    assert comment_prefix(r"\[질문\] 감지 테스트예요") == "question"
    assert comment_prefix(r"**\[필수\]** 에러 처리") == "required"
    assert comment_prefix("  [제안] 그대로") == "suggestion"
    assert comment_prefix("> [제안] 인용 뒤") == "suggestion"
    assert comment_prefix("질문 [질문] 중간") is None
    p = {"object_kind": "note", "user": {"username": "tjdgus1947"}, "project": {"id": 1234},
         "object_attributes": {"id": 80, "note": r"\[제안\] 상수 분리", "noteable_type": "MergeRequest",
                               "created_at": "2026-12-05T06:00:00Z"},
         "merge_request": {"iid": 7, "source_branch": "7-a"}}
    (e,) = normalize(env("Note Hook", p), M, 1234)
    assert e["data"]["prefix"] == "suggestion" and e["data"]["body"] == "[제안] 상수 분리"


def test_edited_note_adds_note_updated():
    """12/20: 코멘트를 고치면 같은 Note Hook이 action=update로 다시 온다 -> note_created(같은 키) + note_updated."""
    import json
    from pathlib import Path
    p = json.loads((Path(__file__).parents[2] / "samples" / "gitlab_note_reply.json").read_text(encoding="utf-8"))
    a = p["object_attributes"]
    a.update(action="update", note="[필수] 고친 내용", updated_at="2026-12-08 17:50:00 +0900")
    created, edited = normalize(env("Note Hook", p), M, 1515083)
    assert created["event_type"] == "note_created" and created["dedup_key"] == "gitlab:note:3105401"
    assert edited["event_type"] == "note_updated"
    assert edited["dedup_key"] == "gitlab:note:3105401:edit:2026-12-08T08:50:00Z"
    assert edited["occurred_at"] == "2026-12-08T08:50:00Z" and edited["data"]["prefix"] == "required"
    assert edited["data"]["note_id"] == 3105401 and edited["refs"]["note_id"] == 3105401


def test_note_edit_without_action_uses_updated_at():
    from normalize import is_edit
    created = parse_ts("2026-12-08T08:00:00Z")
    assert is_edit({"updated_at": "2026-12-08T08:05:00Z"}, created)
    assert not is_edit({"updated_at": "2026-12-08T08:00:01Z"}, created)
    assert not is_edit({"action": "create", "updated_at": "2026-12-08T09:00:00Z"}, created)


def test_note_carries_mr_draft():
    # 12/22 v2.5: Draft MR에 단 코멘트는 감지기가 항목을 안 열도록 MR의 지금 상태를 싣는다
    from normalize import _mr_draft
    assert _mr_draft({"iid": 7, "draft": True}) is True
    assert _mr_draft({"iid": 7, "work_in_progress": False}) is False
    assert _mr_draft({"iid": 7}) is None and _mr_draft(None) is None
