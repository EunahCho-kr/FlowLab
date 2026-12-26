"""samples/detector_events.jsonl을 Flink 없이 흘려 본다. detector.py와 같은 길(슬롯 나누기)로 보내고,
이벤트 시간 순서대로 타이머를 울린다. Kafka 리플레이(README)와 같은 결과가 나와야 한다."""

from pathlib import Path
import json

import gap_logic as gl

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "detector_events.jsonl"
MEMBERS = [{"member_id": 1, "name": "성현", "roles": ["frontend", "data"], "mm_username": "tjdgus1947", "is_active": True},
           {"member_id": 2, "name": "은아", "roles": ["backend"], "mm_username": "dmsdk702", "is_active": True}]


def route(e):
    """detector.Route.flat_map에서 MVP 5종에 쓰는 길만."""
    p, d = e["project_id"], e.get("data") or {}
    et = e["event_type"]
    if et.startswith("mr_"):
        return gl.mr_slot(p, d["iid"]), "mr"
    if et == "note_created":
        if d["noteable_type"] == "MergeRequest":
            return gl.mr_slot(p, d["noteable_iid"]), "mr_note"
        return gl.issue_slot(p, d["noteable_iid"]), "issue_note"
    if et == "issue_changed":
        return gl.issue_slot(p, d["iid"]), "issue"
    return None, None


def replay(monkeypatch_kinds=None):
    events = [json.loads(line.split("|", 1)[1]) for line in SAMPLE.read_text(encoding="utf-8").splitlines()
              if line and not line.startswith("#")]
    slots, timers, out, closed = {}, [], [], []
    waits = dict(gl.DEFAULT_WAIT_MIN)

    def take(res, slot):
        out.extend(res.messages)
        closed.extend(res.closed)
        timers.extend((t, slot) for t in res.add_timers)

    def fire_until(ts):
        while True:
            due = sorted(t for t in timers if t[0] <= ts)
            if not due:
                return
            t = due[0]
            timers.remove(t)
            take(gl.on_timer(slots[t[1]], t[0]), t[1])

    for e in events:
        ts = gl.to_ms(e["occurred_at"])
        fire_until(ts - 1)
        slot, kind = route(e)
        items = slots.setdefault(slot, {})
        fn = {"mr": lambda: gl.on_mr_event(items, e, MEMBERS, waits),
              "mr_note": lambda: gl.on_mr_note(items, e, MEMBERS, waits),
              "issue": lambda: gl.on_issue_event(items, e, MEMBERS, waits),
              "issue_note": lambda: gl.on_issue_note(items, e, MEMBERS, waits)}[kind]
        take(fn(), slot)
    fire_until(float("inf"))  # 유한 입력: 끝에서 남은 타이머가 다 울린다
    return out, closed, slots


def test_sample_v21(monkeypatch):
    monkeypatch.setattr(gl, "ENABLED_KINDS", set(gl.MVP_KINDS.split(",")))  # 실제 잡의 기본값
    out, closed, slots = replay()
    h = lambda iso: round((gl.to_ms(iso) - gl.to_ms("2026-12-15T00:00:00Z")) / 3_600_000, 2)
    got = sorted((h(m["occurred_at"]), m["type"], m["item"]["item_key"]) for m in out)
    assert got == [
        (24.0, "gap_opened", "review:1234:7:1"),
        (25.0, "gap_closed", "review:1234:7:1"),
        (25.17, "gap_opened", "issue_comment:1234:16:d16a"),
        (27.0, "gap_opened", "comment:1234:7:d7b"),
        (27.5, "gap_closed", "issue_comment:1234:16:d16a"),
        (28.0, "gap_opened", "review:1234:8:2"),
        (30.0, "gap_closed", "review:1234:8:2"),
        (49.0, "gap_opened", "merge:1234:7"),
        (50.0, "gap_closed", "merge:1234:7"),
        (51.0, "gap_closed", "comment:1234:7:d7b"),
    ]
    assert not [k for s in slots.values() for k in gl._items(s)], "끝에 열린 항목이 남으면 안 된다"
    by = {c["item_key"]: (c["status"], c["closed"]["signal"]) for c in closed}
    assert by == {
        "issue:1234:12": ("resolved", "issue_closed"),
        "review:1234:7:1": ("resolved", "mr_approved"),
        "comment:1234:7:d7a": ("resolved", "resolved_reply"),
        "issue:1234:16": ("resolved", "issue_closed"),
        "issue_comment:1234:16:d16a": ("resolved", "resolved_reply"),
        "review:1234:8:2": ("dismissed", "mr_closed"),
        "merge:1234:7": ("resolved", "mr_merged"),
        "comment:1234:7:d7b": ("resolved", "resolved_reply"),
    }
    merge = next(m for m in out if m["item"]["item_key"] == "merge:1234:7" and m["type"] == "gap_opened")
    assert [n["member_id"] for n in merge["notify"]] == [1] and [c["member_id"] for c in merge["cc"]] == [2]
