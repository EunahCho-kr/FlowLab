"""코멘트 항목의 스레드를 events 테이블에서 찾는다 (API 명세 v0.3 4.6 thread, ERD 확인 필요 8).

코멘트 본문은 items에 없고, Flink가 쌓아 둔 events의 note_created에 있다.
같은 discussion_id인 note_created를 시간순으로 모으면 스레드(시작 코멘트 + 답글)가 된다.
12/20: 고친 코멘트는 note_updated의 마지막 수정본으로 본문을 바꿔 보여준다.
본문은 data.body(2000자까지, Kafka 명세 v1.4)를 쓰고, 12/14 전 이벤트처럼 없으면 body_preview(200자)를 쓴다.
"""

from collections import defaultdict

from members.models import ROLES_PREFETCH

from .models import Event, Item, Kind
from .presenters import COMMENT_KINDS, MR_KINDS, discussion_id, iso, strip_prefix


def notes_for(items) -> dict[tuple[int, str], list[Event]]:
    """{(project_id, discussion_id): [note_created 이벤트, 시간순]}. 코멘트 항목이 없으면 쿼리를 안 한다."""
    wanted = {(i.project_id, d) for i in items if (d := discussion_id(i))}
    if not wanted:
        return {}
    events = (
        Event.objects.filter(
            event_type="note_created",
            project_id__in={p for p, _ in wanted},
            data__discussion_id__in=[d for _, d in wanted],
        )
        .select_related("actor_member")
        .prefetch_related(f"actor_member__{ROLES_PREFETCH}")
        .order_by("occurred_at", "id")
    )
    edits = latest_edits(wanted)
    found = defaultdict(list)
    for e in events:
        key = (e.project_id, e.data.get("discussion_id"))
        if key in wanted:
            if (n := note_id(e)) in edits.get(e.project_id, {}):
                e.data = edits[e.project_id][n]  # 12/20: 고친 코멘트는 마지막 수정본 (DB에는 안 쓴다)
            found[key].append(e)
    return found


def latest_edits(wanted) -> dict[int, dict[int, dict]]:
    """{project_id: {note_id: 마지막 수정본 data}}. 정규화가 고친 코멘트를 note_updated로 남긴다 (Kafka 명세 v1.5)."""
    rows = (
        Event.objects.filter(
            event_type="note_updated",
            project_id__in={p for p, _ in wanted},
            data__discussion_id__in=[d for _, d in wanted],
        )
        .order_by("occurred_at", "id")
        .values("project_id", "data")
    )
    out: dict[int, dict[int, dict]] = defaultdict(dict)
    for r in rows:
        if (n := r["data"].get("note_id")) is not None:
            out[r["project_id"]][n] = r["data"]  # 시간순이라 마지막 것이 남는다
    return out


def note_id(event: Event) -> int | None:
    """dedup_key gitlab:note:{note_id} (Kafka 명세 5장)."""
    tail = event.dedup_key.rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else None


def first_note_id(item_key: str) -> int | None:
    """item_key 하나로 스레드 첫 코멘트 note_id를 찾는다.

    알림의 [코멘트로 가기] 링크용이라 DB에 항목이 아직 없어도 된다.
    """
    parts = item_key.split(":", 3)
    if parts[0] not in COMMENT_KINDS or len(parts) != 4 or not parts[1].isdigit():
        return None
    first = (
        Event.objects.filter(
            event_type="note_created", project_id=int(parts[1]), data__discussion_id=parts[3]
        )
        .order_by("occurred_at", "id")
        .first()
    )
    return note_id(first) if first else None


def first_note_ids(items, notes=None) -> dict[int, int]:
    """{item_id: 스레드 첫 코멘트 note_id}. target.url의 #note_… 에 쓴다."""
    notes = notes_for(items) if notes is None else notes
    ids = {}
    for i in items:
        thread = notes.get((i.project_id, discussion_id(i)))
        if thread and (n := note_id(thread[0])) is not None:
            ids[i.id] = n
    return ids


def _position(data: dict) -> dict | None:
    """코드 줄 코멘트(DiffNote)의 파일·줄. 정규화가 position을 실어 줄 때만 채운다."""
    pos = data.get("position")
    if data.get("note_type") != "DiffNote" or not isinstance(pos, dict) or not pos.get("file"):
        return None
    return {"file": pos["file"], "line": pos.get("line")}


def thread(item, notes) -> dict | None:
    """코멘트 항목만. 나머지 kind는 None."""
    if item.kind not in COMMENT_KINDS:
        return None
    events = notes.get((item.project_id, discussion_id(item)), [])
    return {
        "position": _position(events[0].data) if events else None,
        "notes": [
            {
                "author": e.actor_member,
                "at": iso(e.occurred_at),
                "body": e.data.get("body") or e.data.get("body_preview") or "",
                "resolved_mark": bool(e.data.get("resolved_mark")),
            }
            for e in events
        ],
    }


def mr_comments(item) -> list[dict]:
    """같은 MR의 머리말 코멘트 항목. MR 항목(review · comment · merge)만, 나머지는 []."""
    if item.kind not in MR_KINDS or item.target_mr_iid is None:
        return []
    rows = Item.objects.filter(
        project_id=item.project_id, kind=Kind.COMMENT, target_mr_iid=item.target_mr_iid
    ).order_by("changed_at", "id")
    return [
        {
            "item_id": c.id,
            "prefix": c.subtype,
            "text": strip_prefix((c.summary or [c.title])[0]),
            "status": c.status,
            "resolved_at": iso(c.resolved_at),
            "is_this": c.id == item.id,
        }
        for c in rows
    ]
