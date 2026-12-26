"""DB 행 만들기·복구 테스트 (DB 없이). 실제 쓰기는 README의 'DB까지 리플레이'로 확인한다."""

from datetime import datetime, timezone

import gap_logic as gl
import store
from test_gap_logic import MEMBERS, RULES, T, W, commit, inote, issue, mm, mr, ms, note

NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)


def db_round_trip(item):
    """item_row·recipient_rows로 쓴 걸 DB에서 읽었다고 치고 item_from_db로 되돌린다."""
    row = store.item_row(item, NOW)
    rcpts = [{**r, "item_id": 1} for r in store.recipient_rows(item)]
    return store.item_from_db(row, rcpts, MEMBERS)


def test_review_item_row():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    row = store.item_row(s["review:1234:7:1"], NOW)
    assert (row["project_id"], row["kind"], row["status"], row["actor_member_id"]) == (1234, "review", "waiting", 2)
    assert row["target_mr_iid"] == 7 and row["target_branch"] == "12-login"
    assert row["due_at"] == store.dt(ms(1440))
    assert store.recipient_rows(s["review:1234:7:1"])[0]["reason"] == "reviewer"


def test_closed_row_has_resolution():
    s = {}
    gl.on_mr_note(s, note(T(0), actor=1, body_prefix="required"), MEMBERS, W)
    r = gl.on_mr_note(s, note(T(10), actor=2, resolved=True), MEMBERS, W)
    row = store.item_row(r.closed[0], NOW)
    assert (row["status"], row["resolution_method"], row["resolution_signal"], row["resolved_by_member_id"]) == \
        ("resolved", "auto", "resolved_reply", 2)
    assert row["subtype"] == "required"


def test_dismissed_recipient_row():
    s = {}
    gl.on_issue_event(s, issue(T(0), author=1, assignees=[2, 3]), MEMBERS, W)
    gl.on_issue_event(s, issue(T(1), author=1, assignees=[3]), MEMBERS, W)  # 담당자에서 빠짐
    rows = store.recipient_rows(s["issue:1234:12"])
    assert [(r["member_id"], r["dismissed_at"] is not None) for r in rows] == [(2, True), (3, False)]


def test_round_trip_every_kind():
    slots = {}
    gl.on_mr_event(slots.setdefault("mr", {}), mr(T(0), reviewers=[1], approved=[1]), MEMBERS, W)
    gl.on_mr_event(slots["mr"], mr(T(1), reviewers=[1, 3], approved=[1]), MEMBERS, W)
    gl.on_mr_note(slots["mr"], note(T(2), actor=1, body_prefix="question"), MEMBERS, W)
    gl.on_mm(slots["mr"], mm(T(3), mr_iids=[7]), MEMBERS, W, "mr", 7)
    gl.on_issue_event(slots.setdefault("is", {}), issue(T(0)), MEMBERS, W)
    gl.on_issue_event(slots.setdefault("is2", {}), issue(T(0), assignees=[2], iid=13), MEMBERS, W)
    gl.on_issue_note(slots["is2"], inote(T(1), 1, "question", iid=13), MEMBERS, W)
    gl.on_push(slots.setdefault("br", {}), commit(T(0), ["docs/openapi.json"]), MEMBERS, RULES, W)
    gl.on_branch_mr(slots["br"], mr(T(1)), MEMBERS, RULES, W)
    expect = {"review:1234:7:3": "mr:1234:7", "merge:1234:7": "mr:1234:7", "comment:1234:7:d1": "mr:1234:7",
              "mm:1234:p1:mr7": "mr:1234:7", "unassigned:1234:12": "is:1234:12", "issue:1234:13": "is:1234:13",
              "change:1234:7:1": "br:1234:12-login", "issue_comment:1234:13:t1": "is:1234:13"}
    items = {k: v for slot in slots.values() for k, v in gl._items(slot).items()}
    assert set(items) == set(expect)
    for key, item in items.items():
        got = db_round_trip(item)
        assert got["slot"] == expect[key], key
        back = got["item"]
        for f in ("item_key", "kind", "subtype", "status", "title", "summary", "files", "changed_at", "due_at"):
            assert back[f] == item[f], (key, f)
        assert [r["member_id"] for r in back["recipients"]] == [r["member_id"] for r in item["recipients"]]
        assert back["target"]["mr_iid"] == item["target"]["mr_iid"], key
        assert back["target"]["issue_iid"] == item["target"]["issue_iid"], key


def test_restored_item_keeps_working():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    restored = {"review:1234:7:1": db_round_trip(s["review:1234:7:1"])["item"]}
    assert gl.on_timer(restored, ms(1440)).messages[0]["type"] == "gap_opened"
    r = gl.on_mr_event(restored, mr(T(1500), "mr_approved", actor=1, reviewers=[1], approved=[1]), MEMBERS, W)
    assert r.messages[0]["type"] == "gap_closed"


def test_restored_gap_item_does_not_reopen():
    s = {}
    gl.on_mr_event(s, mr(T(0), reviewers=[1]), MEMBERS, W)
    gl.on_timer(s, ms(1440))
    restored = {"review:1234:7:1": db_round_trip(s["review:1234:7:1"])["item"]}
    assert restored["review:1234:7:1"]["status"] == "gap"
    assert gl.on_timer(restored, ms(1500)).messages == []


def test_old_format_items_skipped():
    old_change = {"item_key": "change:1234:2:" + "a" * 40, "kind": "change", "subtype": "db_migration",
                  "status": "gap", "title": "x", "actor_member_id": 2, "changed_at": NOW, "due_at": NOW}
    old_review = {**old_change, "item_key": "review:1234:7:1:x", "kind": "review"}
    assert store.item_from_db(old_change, [], MEMBERS) is None
    assert store.item_from_db({**old_change, "kind": "shared"}, [], MEMBERS) is None
    assert store.item_from_db({**old_review, "item_key": "review:1234:7:1"}, [], MEMBERS) is not None


def test_event_row_skips_tick_and_fixes_short_id():
    assert store.event_row({"event_type": "tick"}, NOW) is None
    e = {"event_id": "e01", "dedup_key": "gitlab:commit:a1", "source": "gitlab", "event_type": "commit",
         "project_id": 1234, "occurred_at": "2026-12-05T05:00:00Z", "actor": {"member_id": 2},
         "refs": {"commit_sha": "a1", "branch": "b"}, "data": {"x": 1}}
    row = store.event_row(e, NOW)
    assert row["event_id"] == str(store.uuid.uuid5(store.EVENT_NS, "gitlab:commit:a1"))
    assert row["received_at"] == row["occurred_at"] and row["stored_at"] == NOW


def test_fill_item_ids():
    msgs = [{"item": {"item_key": "k1", "id": None, "dashboard_path": None}},
            {"item": {"item_key": "k2", "id": None, "dashboard_path": None}}]
    store.fill_item_ids(msgs, {"k1": 7})
    assert msgs[0]["item"]["id"] == 7 and msgs[0]["item"]["dashboard_path"] == "/items/7"
    assert msgs[1]["item"]["id"] is None


