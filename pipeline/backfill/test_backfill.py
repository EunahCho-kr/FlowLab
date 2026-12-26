"""pytest pipeline/backfill -q

가짜 GitLab API로 백필 봉투를 만들고, 실제 정규화(normalize.py)와 판정(gap_logic.py)에 흘려서
"웹훅으로 받았을 때"와 열린 항목이 같은지 본다. Kafka·Flink 없이 돈다.
"""

import copy
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "normalizer"), str(ROOT / "detector")]

import gap_logic as gl  # noqa: E402
from members import Members  # noqa: E402
from normalize import normalize  # noqa: E402

import backfill as bf  # noqa: E402

P = 1234
SH = {"id": 32643, "username": "tjdgus1947"}   # 성현
EA = {"id": 32665, "username": "dmsdk702"}     # 은아
M = Members([
    {"member_id": 1, "name": "성현", "gitlab_username": "tjdgus1947", "gitlab_user_id": 32643,
     "mm_username": "sunghyun", "emails": []},
    {"member_id": 2, "name": "은아", "gitlab_username": "dmsdk702", "gitlab_user_id": 32665,
     "mm_username": "euna", "emails": []},
])
MEMBERS = [{"member_id": 1, "name": "성현", "mm_username": "sunghyun", "is_active": True},
           {"member_id": 2, "name": "은아", "mm_username": "euna", "is_active": True}]
T0 = datetime(2026, 12, 16, 1, 0, tzinfo=timezone.utc)
DISC = "d" * 40


def at(minutes):
    return bf.iso(T0 + timedelta(minutes=minutes))


# ---------- 같은 상황을 두 길로 ----------
# MR !7 (성현) 0분 열림 -> 60분 은아 리뷰어 지정 -> 120분 은아 [질문] 코멘트 -> 180분 은아 승인
# 이슈 #12 (성현) 0분 열림 -> 30분 은아 담당자 지정

def wh(event, payload, received):
    return {"schema_version": 1, "source": "gitlab", "source_event": event, "delivery_id": "w",
            "received_at": received, "payload": payload}


def wh_mr(action, minutes, reviewers):
    attrs = {"iid": 7, "action": action, "state": "opened", "title": "감지 API", "url": "u/7",
             "source_branch": "feature/12-gap-api", "target_branch": "develop", "draft": False,
             "author_id": SH["id"], "updated_at": at(min(minutes, 60))}  # 승인은 updated_at을 안 바꾼다
    return wh("Merge Request Hook", {"object_kind": "merge_request", "user": EA if action == "approved" else SH,
                                     "project": {"id": P}, "object_attributes": attrs,
                                     "reviewers": reviewers}, at(minutes))


def wh_note(minutes):
    attrs = {"id": 501, "note": "\\[질문\\] 타임아웃은 왜 30초예요?", "noteable_type": "MergeRequest",
             "created_at": at(minutes), "discussion_id": DISC, "type": "DiscussionNote", "system": False}
    return wh("Note Hook", {"object_kind": "note", "user": EA, "project": {"id": P}, "object_attributes": attrs,
                            "merge_request": {"iid": 7, "source_branch": "feature/12-gap-api",
                                              "author_id": SH["id"]}}, at(minutes))


def wh_issue(action, minutes, assignees):
    attrs = {"iid": 12, "action": action, "state": "opened", "title": "감지 API", "url": "u/12",
             "author_id": SH["id"], "assignee_ids": [a["id"] for a in assignees], "updated_at": at(minutes)}
    return wh("Issue Hook", {"object_kind": "issue", "user": SH, "project": {"id": P},
                             "object_attributes": attrs, "assignees": assignees}, at(minutes))


WEBHOOKS = [
    wh_mr("open", 0, []),
    wh_issue("open", 0, []),
    wh_issue("update", 30, [EA]),
    wh_mr("update", 60, [{**EA, "state": "unreviewed"}]),
    wh_note(120),
    wh_mr("approved", 180, [{**EA, "state": "approved"}]),
]


def sys_note(nid, minutes, body, author=SH):
    return {"id": "s", "individual_note": True,
            "notes": [{"id": nid, "body": body, "system": True, "created_at": at(minutes), "author": author}]}


class FakeAPI:
    """GitLab API 응답 모양 (lab.ssafy.com v4)."""

    def __init__(self, merged=False):
        self.mr = {"iid": 7, "title": "감지 API", "state": "merged" if merged else "opened", "draft": False,
                   "source_branch": "feature/12-gap-api", "target_branch": "develop", "web_url": "u/7",
                   "author": SH, "reviewers": [EA], "updated_at": at(240 if merged else 60),
                   "merged_at": at(240) if merged else None, "merge_user": SH if merged else None}
        self.issue = {"iid": 12, "title": "감지 API", "state": "opened", "web_url": "u/12", "author": SH,
                      "assignees": [EA], "updated_at": at(30), "closed_at": None}
        self.mr_disc = [
            sys_note(901, 60, "requested review from @dmsdk702"),
            {"id": DISC, "individual_note": False, "notes": [
                {"id": 501, "type": "DiscussionNote", "body": "\\[질문\\] 타임아웃은 왜 30초예요?",
                 "system": False, "created_at": at(120), "author": EA, "position": None}]},
            sys_note(902, 180, "approved this merge request", EA),
        ]
        self.issue_disc = [sys_note(903, 30, "assigned to @dmsdk702")]
        self.calls = []
        self.pushes = []

    def push_events(self, after):
        return copy.deepcopy(self.pushes)

    def compare(self, frm, to):
        return [c for c in PUSH_COMMITS if (frm, to) == ("b" * 40, "c2" * 20)]

    def commits(self, ref, n):
        return list(reversed(PUSH_COMMITS))[:n] if ref == "c2" * 20 else []

    def commit_diff(self, sha):
        return DIFFS[sha]


    def merge_requests(self, **kw):
        self.calls.append(("mrs", kw))
        if kw.get("state") == "opened":
            return [] if self.mr["state"] != "opened" else [copy.deepcopy(self.mr)]
        return [copy.deepcopy(self.mr)] if self.mr["updated_at"] >= kw["updated_after"] else []

    def mr_discussions(self, iid):
        return copy.deepcopy(self.mr_disc)

    def mr_approvals(self, iid):
        return {"approved_by": [{"user": EA}]}

    def issues(self, **kw):
        if kw.get("state") == "opened":
            return [copy.deepcopy(self.issue)]
        return [copy.deepcopy(self.issue)] if self.issue["updated_at"] >= kw["updated_after"] else []

    def issue_discussions(self, iid):
        return copy.deepcopy(self.issue_disc)


# ---------- push ----------
# 은아가 feature/12-gap-api에 커밋 2개를 push (기존 브랜치, 90분)

PUSH_COMMITS = [
    {"id": "c1" * 20, "message": "응답 필드 정리\n", "created_at": "2026-12-16T10:00:00.000+09:00",
     "author_name": "Euna", "author_email": "euna@example.com"},
    {"id": "c2" * 20, "message": "이름 바꾸기", "created_at": "2026-12-16T10:20:00.000+09:00",
     "author_name": "Euna", "author_email": "euna@example.com"},
]
DIFFS = {
    "c1" * 20: [{"new_path": "docs/openapi.json", "old_path": "docs/openapi.json"},
                {"new_path": "x.txt", "old_path": "x.txt", "new_file": True}],
    "c2" * 20: [{"new_path": "b.py", "old_path": "a.py", "renamed_file": True},
                {"new_path": "old.txt", "old_path": "old.txt", "deleted_file": True}],
}
PUSH_EVENT = {"created_at": "2026-12-16T10:30:05.123+09:00", "author": EA, "action_name": "pushed to",
              "push_data": {"commit_count": 2, "action": "pushed", "ref_type": "branch", "ref": "feature/12-gap-api",
                            "commit_from": "b" * 40, "commit_to": "c2" * 20}}
WEBHOOK_PUSH = wh("Push Hook", {
    "object_kind": "push", "ref": "refs/heads/feature/12-gap-api", "before": "b" * 40, "after": "c2" * 20,
    "user_username": "dmsdk702", "project_id": P, "total_commits_count": 2,
    "commits": [
        {"id": "c1" * 20, "message": "응답 필드 정리\n", "timestamp": "2026-12-16T10:00:00+09:00",
         "author": {"name": "Euna", "email": "euna@example.com"},
         "added": ["x.txt"], "modified": ["docs/openapi.json"], "removed": []},
        {"id": "c2" * 20, "message": "이름 바꾸기", "timestamp": "2026-12-16T10:20:00+09:00",
         "author": {"name": "Euna", "email": "euna@example.com"},
         "added": ["b.py"], "modified": [], "removed": ["a.py", "old.txt"]},
    ]}, "2026-12-16T01:30:06Z")


def test_push_same_as_webhook():
    """push·commit은 dedup_key와 data가 웹훅과 같다 (via만 다름). 시각은 push 시각"""
    api = FakeAPI()
    api.pushes = [PUSH_EVENT]
    envs = [e for e in backfill(-60, api) if e["source_event"] == "Push Hook"]
    by_bf = normalize(json.loads(json.dumps(envs[0])), M, P)
    by_wh = normalize(WEBHOOK_PUSH, M, P)
    assert [e["dedup_key"] for e in by_bf] == [e["dedup_key"] for e in by_wh]
    for b, w in zip(by_bf, by_wh):
        b_data = {k: v for k, v in b["data"].items() if k != "via"}
        assert b_data == w["data"] and b["actor"] == w["actor"] and b["refs"] == w["refs"]
        assert b["occurred_at"] == "2026-12-16T01:30:05Z"  # push 시각 (웹훅은 받은 시각 01:30:06)
        assert b["data"]["via"] == "backfill"


def test_push_new_branch_and_deleted_skipped():
    api = FakeAPI()
    new = copy.deepcopy(PUSH_EVENT)
    new["push_data"].update(commit_from=None, action="created")
    gone = copy.deepcopy(PUSH_EVENT)
    gone["push_data"].update(commit_to=None, action="removed")
    tag = copy.deepcopy(PUSH_EVENT)
    tag["push_data"]["ref_type"] = "tag"
    api.pushes = [new, gone, tag]
    envs = [e for e in backfill(-60, api) if e["source_event"] == "Push Hook"]
    # 새 브랜치는 push 때의 커밋 수만큼 거슬러 올라간다 (지금 기본 브랜치와 비교하면 머지된 브랜치는 0개)
    assert len(envs) == 1 and [c["id"] for c in envs[0]["payload"]["commits"]] == ["c1" * 20, "c2" * 20]


# ---------- 정규화 + 감지 단계 흉내 (detector.Dedup -> Route -> gap_logic) ----------

class Pipeline:
    def __init__(self):
        self.seen, self.slots, self.events = set(), {}, []

    def feed(self, envelopes):
        for env in envelopes:
            env = json.loads(json.dumps(env))  # Kafka를 지난 것처럼
            for e in normalize(env, M, P):
                if e["dedup_key"] in self.seen:
                    continue
                self.seen.add(e["dedup_key"])
                self.events.append(e)
                self._detect(e)
        return self

    def _detect(self, e):
        d, w = e["data"], gl.DEFAULT_WAIT_MIN
        if e["event_type"].startswith("mr_"):
            gl.on_mr_event(self.slots.setdefault(gl.mr_slot(P, d["iid"]), {}), e, MEMBERS, w)
        elif e["event_type"] == "note_created" and d["noteable_type"] == "MergeRequest":
            gl.on_mr_note(self.slots.setdefault(gl.mr_slot(P, d["noteable_iid"]), {}), e, MEMBERS, w)
        elif e["event_type"] == "note_created":
            gl.on_issue_note(self.slots.setdefault(gl.issue_slot(P, d["noteable_iid"]), {}), e, MEMBERS, w)
        elif e["event_type"] == "issue_changed":
            gl.on_issue_event(self.slots.setdefault(gl.issue_slot(P, d["iid"]), {}), e, MEMBERS, w)

    def open_items(self):
        """비교할 것: 열린 항목의 키·종류·받는 사람·연 시각."""
        return {k: (v["kind"], sorted(r["member_id"] for r in gl._pending(v)), gl.to_iso(v["changed_at"]))
                for items in self.slots.values() for k, v in gl._items(items).items()}


NOW = T0 + timedelta(hours=8)


def backfill(since_min, api=None):
    return bf.plan(api or FakeAPI(), P, T0 + timedelta(minutes=since_min), NOW)


# ---------- 테스트 ----------

def test_whole_outage_same_open_items_as_webhooks():
    """웹훅을 하나도 못 받은 경우: 백필만으로 열린 항목이 웹훅으로 받은 것과 같다"""
    by_webhook = Pipeline().feed(WEBHOOKS).open_items()
    by_backfill = Pipeline().feed(backfill(-60)).open_items()
    assert by_webhook == {
        "comment:1234:7:" + DISC: ("comment", [1], at(120)),
        "merge:1234:7": ("merge", [2], at(180)),
        "issue:1234:12": ("issue", [2], at(30)),
    }
    assert by_backfill == by_webhook


def test_partial_outage_then_backfill():
    """리뷰어 지정까지만 웹훅으로 받고 끊김 -> 코멘트·승인은 백필로"""
    p = Pipeline().feed(WEBHOOKS[:4]).feed(backfill(90))
    assert p.open_items() == Pipeline().feed(WEBHOOKS).open_items()


def test_note_key_same_as_webhook_and_rerun_is_noop():
    """코멘트는 웹훅과 dedup_key가 같다. 백필을 두 번 돌려도 두 번째는 전부 버려진다"""
    p = Pipeline().feed(WEBHOOKS)
    before = len(p.events)
    p.feed(backfill(-60))
    first = len(p.events) - before
    p.feed(backfill(-60))
    assert len(p.events) - before == first  # 두 번째 백필은 새 이벤트 0
    keys = {e["dedup_key"] for e in p.events}
    assert "gitlab:note:501" in keys
    assert sum(k.startswith("gitlab:note:501") for k in keys) == 1
    assert p.open_items() == Pipeline().feed(WEBHOOKS).open_items()  # 이미 받은 위에 백필해도 그대로


def test_backfilled_events_marked():
    evs = [e for env in backfill(-60) for e in normalize(env, M, P)]
    assert evs and all(e["data"]["via"] == "backfill" for e in evs)
    assert {e["event_type"] for e in evs} == {"note_created", "mr_updated", "issue_changed"}


def test_merged_during_outage_keeps_comment():
    """끊긴 동안 [질문] 코멘트 뒤에 머지 -> 코멘트는 남고(v2.1) 리뷰·머지 대기는 닫힘"""
    p = Pipeline().feed(WEBHOOKS[:4]).feed(backfill(90, FakeAPI(merged=True)))
    assert p.open_items() == {"comment:1234:7:" + DISC: ("comment", [1], at(120)),
                              "issue:1234:12": ("issue", [2], at(30))}  # 이슈는 상관없이 그대로


def test_unchanged_mr_not_touched():
    """구간 안에서 모습이 안 바뀐 열린 MR·이슈는 스냅샷을 안 넣는다 (오래된 항목에 갑자기 알림 방지)"""
    envs = backfill(200)
    assert envs == []


def test_approval_only_change_is_caught():
    """승인은 updated_at을 안 바꾼다. 열린 MR은 updated_after와 상관없이 보고, 시스템 노트 시각으로 잡는다"""
    envs = backfill(150)  # MR updated_at(60분)은 구간 밖, 승인(180분)은 구간 안
    mr = [e for e in envs if e["source_event"] == "Merge Request Hook"]
    assert len(mr) == 1 and mr[0]["payload"]["object_attributes"]["updated_at"] == at(180)
    assert mr[0]["payload"]["reviewers"] == [{"username": "dmsdk702", "id": EA["id"], "state": "approved"}]


def test_comment_goes_before_snapshot():
    envs = backfill(-60)
    mr_part = [e["source_event"] for e in envs if "merge_request" in e["payload"] or
               e["source_event"] == "Merge Request Hook"]
    assert mr_part == ["Note Hook", "Merge Request Hook"]


def test_parse_since():
    now = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)
    assert bf.parse_since("12h", now) == now - timedelta(hours=12)
    assert bf.parse_since("2d", now) == now - timedelta(days=2)
    assert bf.parse_since("2026-12-16T22:00:00+09:00", now) == datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc)


def test_window_over_6_days_rejected(monkeypatch):
    monkeypatch.setenv("GITLAB_API_TOKEN", "x")
    assert bf.main(["--since", "7d", "--dry-run"]) == 2


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
