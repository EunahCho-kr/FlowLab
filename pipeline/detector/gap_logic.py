"""정체 판정 (판정규칙 v2.2, 12/18). Flink와 상관없는 순수 함수라 pytest로 바로 테스트한다.

감지 대상은 "GitLab에서 누가 누구에게 요청했나" 하나다. 컨벤션을 지킨 경우만 감지한다.

| kind       | 열림                                                  | 받는 사람        | 닫힘                                       |
|------------|-------------------------------------------------------|------------------|--------------------------------------------|
| review     | 리뷰어 지정 (Ready일 때, Draft면 Ready 되는 순간, v2.5) | 리뷰어           | 그 리뷰어 Approve · 머지/닫힘 · 리뷰어 빠짐  |
| comment    | 작성자 아닌 사람의 [필수]/[질문]/[제안] 새 코멘트        | MR 작성자        | 같은 스레드에 작성자 또는 질문한 사람이 "해결했어요" 답글만 (머지로 안 닫힘) |
| issue_comment | 이슈의 [필수]/[질문]/[제안] 새 코멘트               | 작성자↔담당자 중 상대 | 같은 스레드에 받는 사람 또는 질문한 사람이 "해결했어요" 답글만 |
| mm         | MM 글에 @멘션 + 이슈/MR 번호                           | 멘션된 사람      | 그 사람이 그 MR에 코멘트·Approve / 이슈에 코멘트 |
| unassigned | 담당자 없는 열린 이슈                                  | 팀 전체          | 담당자 지정 · 이슈 닫힘                      |
| issue      | 이슈에 담당자 지정 (작성자 ≠ 담당자)                   | 담당자           | 이슈 닫힘                                    |
| merge      | MR이 Ready(Draft 아님) 이면서 Approve 받음             | Approve한 리뷰어 | 머지                                         |
| change     | Ready MR이 규칙 파일을 바꿨는데 그 역할의 리뷰어가 없음 | MR 작성자        | 그 역할의 사람이 리뷰어로 지정됨 · 머지/닫힘  |

v2.4 (12/20): 코멘트를 고치면(note_updated) 머리말이 바뀌면 같은 항목의 종류가 바뀌고, 지우면 닫히고(prefix_removed),
  머리말을 붙이면 새 항목이 열린다.
v2.3 (12/20): 머지된 MR에 새로 달린 머리말 코멘트도 항목을 연다. 머지 없이 닫힌 MR에는 안 연다.
v2.2 (12/18): 코멘트를 단 사람(질문한 사람)이 같은 스레드에 "해결했어요"를 달아도 닫힌다 (signal asker_resolved).
"비슷한 이전 논의"(추천)에서 답을 찾은 경우를 위해. 닫는 건 여전히 GitLab 답글로만 한다.

상태: waiting -> gap -> (resolved | dismissed). 정체되면 받는 사람에게 한 번 알리고,
알림이 나갔던 항목이 닫히면 닫힘 메시지를 보낸다. 닫힌 항목은 슬롯에서 지운다.
MR이 머지 없이 닫히면(mr_closed) 그 MR의 review·comment·merge는 전부 dismissed.
대시보드 버튼은 없다(v2.1). mm·unassigned·change는 확장이라 기본으로 끈다(ENABLED_KINDS).

슬롯 (Flink keyed state의 키)
  mr:{project}:{mr_iid}   review · comment · merge · mm(MR 링크)
  br:{project}:{branch}   change (push로 바뀐 파일을 모아둔다)
  is:{project}:{issue}    unassigned · issue · issue_comment · mm(이슈 링크)
슬롯 상태는 {item_key: item} 사전이고, 항목이 아닌 메모는 "_aux" 키에 둔다 (DB에 안 쓴다).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache

AUX = "_aux"
SKIP_BRANCHES = {"develop", "main", "master"}  # MR 없이 들어오는 기본 브랜치 push는 모으지 않는다
DEFAULT_WAIT_MIN = {"review": 1440, "comment": 1440, "mm": 1440, "unassigned": 2880,
                    "issue": 4320, "merge": 1440, "change": 120}
SUBTYPE_LABEL = {"api_breaking": "API 변경", "db_migration": "DB 변경", "dependency": "실행 환경 변경",
                 "env": "환경변수 변경", "model": "모델 변경"}
PREFIX_LABEL = {"required": "필수", "question": "질문", "suggestion": "제안"}
WAIT_OF = {"issue_comment": "comment"}  # issue_comment는 comment 대기 시간을 같이 쓴다
MVP_KINDS = "review,comment,merge,issue,issue_comment"
# 만들 kind. 확장(mm·unassigned·change)은 코드는 두고 끈다. 켜려면 DETECT_KINDS에 추가
ENABLED_KINDS = set(filter(None, os.environ.get("DETECT_KINDS", MVP_KINDS).replace(" ", "").split(",")))


# ---------- 시각 ----------

def to_ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def to_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------- 규칙 매칭 (변경) ----------

@lru_cache(maxsize=256)
def glob_to_regex(pattern: str) -> re.Pattern:
    """`**/`는 0개 이상의 폴더, `*`는 폴더 경계(/)를 넘지 않는 글자들, `?`는 한 글자."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def match_rules(files: list[str], rules: list[dict]) -> list[tuple[dict, list[str]]]:
    hits = []
    for rule in rules:
        if not rule.get("enabled", True):
            continue
        regs = [glob_to_regex(p) for p in rule["patterns"]]
        matched = [f for f in files if any(r.match(f) for r in regs)]
        if matched:
            hits.append((rule, matched))
    return hits


def commit_files(event: dict) -> list[str]:
    f = (event.get("data") or {}).get("files") or {}
    return list(dict.fromkeys(f.get("added", []) + f.get("modified", []) + f.get("removed", [])))


BRANCH_ISSUE = re.compile(r"^(?:[^/]+/)?(\d+)-")  # 12-로그인-기능, feature/12-gap-api -> 12


def issue_of_branch(branch: str | None) -> int | None:
    m = BRANCH_ISSUE.match(branch or "")
    return int(m.group(1)) if m else None


# ---------- 사람 ----------

def person(m: dict | None, member_id=None) -> dict:
    if m is None:
        return {"member_id": member_id, "name": None, "mm_username": None}
    return {"member_id": m["member_id"], "name": m["name"], "mm_username": m.get("mm_username")}


def _members_by_id(members):
    return {m["member_id"]: m for m in members}


def _recipient(m: dict | None, member_id, reason, role_code=None) -> dict:
    return {**person(m, member_id), "reason": reason, "role_code": role_code,
            "acked_at": None, "dismissed": False, "dismissed_at": None}


# ---------- 키 ----------

def mr_slot(project, iid) -> str:
    return f"mr:{project}:{iid}"


def branch_slot(project, branch) -> str:
    return f"br:{project}:{branch}"


def issue_slot(project, iid) -> str:
    return f"is:{project}:{iid}"


def slot_of_key(item_key: str, branch_of_mr=None) -> str | None:
    """item_key로 그 항목을 들고 있는 슬롯을 찾는다 (버튼 이벤트·재시작 복구용).
    change는 브랜치 슬롯에 있어서 MR 번호 -> 브랜치를 알아야 한다(branch_of_mr)."""
    parts = item_key.split(":")
    kind, project = parts[0], parts[1]
    if kind in ("review", "comment", "merge"):
        return mr_slot(project, parts[2])
    if kind in ("issue", "unassigned", "issue_comment"):
        return issue_slot(project, parts[2])
    if kind == "mm":
        target = parts[3]  # mr7 / is12
        return mr_slot(project, target[2:]) if target.startswith("mr") else issue_slot(project, target[2:])
    if kind == "change":
        branch = branch_of_mr(int(parts[2])) if branch_of_mr else None
        return branch_slot(project, branch) if branch else None
    return None


# ---------- 결과 ----------

@dataclass
class Result:
    messages: list[dict] = field(default_factory=list)   # gaps.events로 보낼 것
    add_timers: list[int] = field(default_factory=list)  # 남은 타이머가 울려도 할 일이 없으면 아무 일 없음
    closed: list[dict] = field(default_factory=list)     # 닫혀서 슬롯에서 빠진 항목 (DB 쓰기용)


def _wait_ms(cfg_waits: dict, kind: str) -> int:
    kind = WAIT_OF.get(kind, kind)
    return int(cfg_waits.get(kind, DEFAULT_WAIT_MIN[kind])) * 60_000


def _items(slot_items: dict):
    return {k: v for k, v in slot_items.items() if k != AUX}


def _aux(slot_items: dict) -> dict:
    return slot_items.setdefault(AUX, {"closed": []})


def _new_item(slot_items, res, *, key, kind, subtype, title, actor, recipients, ts, wait_ms, target,
              summary=(), files=()):
    """항목 하나를 대기 상태로 연다. 이미 열려 있거나 이 슬롯에서 닫힌 적 있으면 안 연다."""
    if kind not in ENABLED_KINDS or key in slot_items or key in _aux(slot_items)["closed"] or not recipients:
        return None
    item = slot_items[key] = {
        "item_key": key, "kind": kind, "subtype": subtype, "status": "waiting",
        "title": title, "summary": list(summary), "files": list(files),
        "actor": actor, "recipients": recipients, "target": target,
        "changed_at": ts, "due_at": ts + wait_ms, "gap_at": None,
    }
    res.add_timers.append(item["due_at"])
    return item


def _pending(item):
    return [r for r in item["recipients"] if not r["dismissed"] and r["acked_at"] is None]


def gap_message(kind: str, item: dict, at_ms: int, closed: dict | None = None) -> dict:
    notify = [] if kind == "gap_closed" else [person_of(r) for r in _pending(item)]
    actor = item["actor"]
    cc = [actor] if actor.get("member_id") is not None and \
        actor["member_id"] not in {n["member_id"] for n in notify} else []
    return {
        "schema_version": 1,
        "message_id": f"{kind}:{item['item_key']}",
        "type": kind,
        "occurred_at": to_iso(at_ms),
        "item": {
            "id": None,  # DB에 쓴 뒤 채운다 (store.fill_item_ids)
            "item_key": item["item_key"],
            "kind": item["kind"],
            "subtype": item["subtype"],
            "title": item["title"],
            "summary": item["summary"],
            "target": item["target"],
            "changed_at": to_iso(item["changed_at"]),
            "dashboard_path": None,
        },
        "notify": notify,
        "cc": cc,
        "closed": closed,
    }


def person_of(r: dict) -> dict:
    return {"member_id": r["member_id"], "name": r["name"], "mm_username": r.get("mm_username")}


def _catch_up(slot_items, key, res, ts):
    """신호 시각까지 울렸어야 할 타이머를 먼저 처리 (그 시각엔 이미 정체였으면 정체부터 확정)."""
    sub = on_timer({key: slot_items[key]}, ts)
    res.messages += sub.messages


def _close(slot_items, key, res, ts, status, signal, by: dict | None, method="auto"):
    if key not in slot_items:
        return
    _catch_up(slot_items, key, res, ts)
    item = slot_items.pop(key)
    closed = {"status": status, "method": method, "signal": signal, "by": by}
    if item["status"] == "gap":
        res.messages.append(gap_message("gap_closed", item, ts, closed))
    item.update(status=status, closed=closed, resolved_at=ts)
    res.closed.append(item)
    _aux(slot_items)["closed"].append(key)


def _ack(slot_items, key, res, ts, member_id, signal, by):
    """받는 사람 한 명의 반응. 모두 반응하면 해결."""
    item = slot_items.get(key)
    if item is None:
        return
    r = next((r for r in _pending(item) if r["member_id"] == member_id), None)
    if r is None:
        return
    _catch_up(slot_items, key, res, ts)
    r["acked_at"] = ts
    if not _pending(item):
        _close(slot_items, key, res, ts, "resolved", signal, by)


def _by_kind(slot_items, kind):
    return [k for k, v in _items(slot_items).items() if v["kind"] == kind]


# ---------- 타이머 ----------

def on_timer(slot_items: dict, ts: int) -> Result:
    res = Result()
    for item in _items(slot_items).values():
        if item["status"] == "waiting" and item["due_at"] <= ts:
            item["status"], item["gap_at"] = "gap", item["due_at"]
            res.messages.append(gap_message("gap_opened", item, item["due_at"]))
    return res


# ---------- 버튼 ----------

def on_action(slot_items: dict, event: dict, members: list[dict]) -> Result:
    """v2.1에서 대시보드 버튼이 없어졌다. 리플레이 데이터에 남은 item_action은 무시한다."""
    return Result()


def _on_action_v20(slot_items: dict, event: dict, members: list[dict]) -> Result:
    """(v2.0, 안 씀) [관련 없어요]: 누른 받는 사람만 빠진다. 모두 빠지면 dismissed."""
    data = event.get("data") or {}
    key, action = data.get("item_key"), data.get("action")
    by_id = (event.get("actor") or {}).get("member_id")
    res = Result()
    item = slot_items.get(key) if key != AUX else None
    if item is None or action != "dismiss":
        return res
    r = next((r for r in item["recipients"] if r["member_id"] == by_id and not r["dismissed"]), None)
    if r is None:
        return res
    ts = to_ms(event["occurred_at"])
    _catch_up(slot_items, key, res, ts)
    r["dismissed"], r["dismissed_at"] = True, ts
    who = person(_members_by_id(members).get(by_id), by_id)
    if not [x for x in item["recipients"] if not x["dismissed"]]:
        _close(slot_items, key, res, ts, "dismissed", "dismiss", who, "manual")
    elif not _pending(item):
        _close(slot_items, key, res, ts, "resolved", "acknowledge", who, "manual")
    return res


# ---------- MR 슬롯: review · comment · merge · mm ----------

def _mr_target(d: dict, project_id) -> dict:
    return {"mr_iid": d.get("iid"), "issue_iid": issue_of_branch(d.get("source_branch")),
            "branch": d.get("source_branch"), "url": d.get("url")}


def on_mr_event(slot_items: dict, event: dict, members: list[dict], waits: dict) -> Result:
    """MR 이벤트 하나 (열림·수정·승인·승인 취소·머지·닫힘). 이벤트에 MR의 현재 모습이 통째로 실려 온다."""
    d = event.get("data") or {}
    p, iid = event["project_id"], d["iid"]
    ts = to_ms(event["occurred_at"])
    by_id = (event.get("actor") or {}).get("member_id")
    mem = _members_by_id(members)
    by = person(mem.get(by_id), by_id)
    res = Result()
    aux = _aux(slot_items)
    aux["mr"] = {k: d.get(k) for k in ("iid", "title", "source_branch", "author_member_id", "url", "draft")}

    # 머지: 리뷰·머지 대기는 해결. 코멘트는 "해결했어요" 답글로만 닫히므로 남긴다 (v2.1)
    # 머지 없이 닫힘: 그 MR의 review·comment·merge 전부 dismissed (v2.1)
    if event["event_type"] in ("mr_merged", "mr_closed") or d.get("state") in ("merged", "closed"):
        merged = event["event_type"] == "mr_merged" or d.get("state") == "merged"
        for key in list(_items(slot_items)):
            kind = slot_items[key]["kind"]
            if merged and kind == "comment":
                continue
            if merged or kind == "mm":
                _close(slot_items, key, res, ts, "resolved", "mr_merged" if merged else "mr_closed", by)
            else:
                _close(slot_items, key, res, ts, "dismissed", "mr_closed", by)
        # v2.3 (12/20): 머지된 MR에 새로 달린 머리말 코멘트는 항목을 연다 (머지 전 코멘트가 머지 뒤에도 남는 것과 같게).
        # 머지 없이 닫힌 MR은 버려진 MR이라 그대로 안 연다
        aux["ended"] = "merged" if merged else "closed"
        return res
    aux.pop("ended", None)  # 닫았던 MR을 다시 열면 원래대로

    author = d.get("author_member_id")
    reviewers = [r for r in (d.get("reviewers") or []) if r != author]
    approved = set(d.get("approved_by") or [])
    target = _mr_target(d, p)
    title_base = f"MR !{iid} {d.get('title') or ''}".strip()

    # review: 리뷰어마다. Approve하면 닫히고, 리뷰어에서 빠지면 관련 없음
    for key in _by_kind(slot_items, "review"):
        rid = slot_items[key]["recipients"][0]["member_id"]
        if rid in approved:
            _close(slot_items, key, res, ts, "resolved", "mr_approved", person(mem.get(rid), rid))
        elif rid not in reviewers:
            _close(slot_items, key, res, ts, "dismissed", "reviewer_removed", by)
    # v2.5 (12/22): Draft인 동안은 리뷰 요청을 열지 않는다. Mark as ready가 되면 그때 지정돼 있는 리뷰어에게 연다
    # (Ready -> Draft로 되돌려도 이미 열린 리뷰는 그대로 둔다. 받은 요청이 사라지면 오히려 놓친다)
    for rid in ([] if d.get("draft") else reviewers):
        if rid in approved:
            continue
        key = f"review:{p}:{iid}:{rid}"
        if key in aux["closed"]:  # 승인 뒤 승인 취소 등으로 다시 리뷰가 필요하면 새로 연다
            aux["closed"].remove(key)
        _new_item(slot_items, res, key=key, kind="review", subtype="request", title=title_base,
                  actor=person(mem.get(author), author), recipients=[_recipient(mem.get(rid), rid, "reviewer")],
                  ts=ts, wait_ms=_wait_ms(waits, "review"), target=target)

    # merge: Ready(Draft 아님) + Approve 받음 -> Approve한 리뷰어 차례, 작성자는 보낸 것 (v2.1)
    merge_key = f"merge:{p}:{iid}"
    approvers = [r for r in reviewers if r in approved]
    if not d.get("draft") and approvers:
        if merge_key in slot_items:  # 승인한 사람이 늘거나 줄면 받는 사람을 맞춘다
            item = slot_items[merge_key]
            have = {r["member_id"] for r in item["recipients"]}
            for r in item["recipients"]:
                if r["member_id"] not in approvers and not r["dismissed"]:
                    r["dismissed"], r["dismissed_at"] = True, ts
                elif r["member_id"] in approvers and r["dismissed"]:
                    r["dismissed"], r["dismissed_at"] = False, None
            item["recipients"] += [_recipient(mem.get(a), a, "reviewer") for a in approvers if a not in have]
        else:
            _new_item(slot_items, res, key=merge_key, kind="merge", subtype=None, title=title_base,
                      actor=person(mem.get(author), author),
                      recipients=[_recipient(mem.get(a), a, "reviewer") for a in approvers], ts=ts,
                      wait_ms=_wait_ms(waits, "merge"), target=target)
    elif merge_key in slot_items:  # 승인 취소·Draft로 되돌림 -> 머지 대기 조건이 깨짐
        _close(slot_items, merge_key, res, ts, "dismissed", "mr_unapproved", by)
        aux["closed"].remove(merge_key)  # 다시 조건이 맞으면 새로 열 수 있게

    # mm: 멘션된 사람이 Approve -> 그 사람 확인
    if event["event_type"] == "mr_approved" and by_id is not None:
        for key in _by_kind(slot_items, "mm"):
            _ack(slot_items, key, res, ts, by_id, "mr_approved", by)
    return res


# ---------- 12/20 v2.4: 코멘트 수정 ----------

def _is_opener(item: dict, event: dict, by_id) -> bool:
    """고친 코멘트가 이 항목을 연 코멘트인가. 항목을 열 때 note_id를 적어 두고(잡을 다시 올리면 DB에서 스레드 첫
    코멘트로 채운다), 그것도 없으면 항목을 연 사람이 스레드 시작 코멘트를 고친 경우로 본다."""
    nid = (event.get("refs") or {}).get("note_id")
    if item.get("note_id") is not None:
        return item["note_id"] == nid
    d = event.get("data") or {}
    return by_id == _asker(item) and d.get("note_type") in (None, "DiffNote")


def _on_note_edit(slot_items: dict, key: str, event: dict, by: dict, res: "Result", title_of) -> bool:
    """note_updated 처리. 연 코멘트를 고친 거면 처리하고 True (호출한 쪽은 더 볼 게 없다).
    - 머리말이 바뀜([제안]→[필수]): 같은 항목의 종류·제목·인용만 바꾼다
    - 머리말을 지움: 항목을 닫는다 (prefix_removed, "머리말이 사라졌어요"). 다시 달면 다시 열린다
    그 밖(답글을 고침, 항목이 없던 스레드에 머리말을 붙임)은 False -> 새 코멘트처럼 처리한다."""
    d = event.get("data") or {}
    by_id = by.get("member_id")
    aux = _aux(slot_items)
    if key not in slot_items:
        if d.get("prefix") and key in aux.get("prefix_removed", []):  # 지웠던 머리말을 다시 닮
            aux["prefix_removed"].remove(key)
            if key in aux["closed"]:
                aux["closed"].remove(key)
        return False
    item = slot_items[key]
    if not _is_opener(item, event, by_id):
        return False
    ts = to_ms(event["occurred_at"])
    if not d.get("prefix"):
        _close(slot_items, key, res, ts, "dismissed", "prefix_removed", by)
        aux.setdefault("prefix_removed", []).append(key)
        return True
    item.update(subtype=d["prefix"], title=title_of(_strip_prefix(d.get("body_preview"))),
                summary=[d.get("body_preview") or ""])
    return True


def _mr_is_draft(note_data: dict, mr: dict) -> bool:
    """v2.5 (12/22): 코멘트가 달린 MR이 Draft인가. 코멘트 웹훅에 실린 MR 상태(mr_draft)를 먼저 보고,
    없으면(예전 이벤트) 마지막으로 본 MR 이벤트의 상태를 쓴다."""
    if note_data.get("mr_draft") is not None:
        return bool(note_data["mr_draft"])
    return bool(mr.get("draft"))


def on_mr_note(slot_items: dict, event: dict, members: list[dict], waits: dict) -> Result:
    """MR 코멘트 하나. 컨벤션: 리뷰 코멘트는 머리말, 해결하면 같은 스레드에 '해결했어요' 답글."""
    d = event.get("data") or {}
    if d.get("system"):
        return Result()
    p, iid = event["project_id"], d.get("noteable_iid")
    ts = to_ms(event["occurred_at"])
    by_id = (event.get("actor") or {}).get("member_id")
    mem = _members_by_id(members)
    by = person(mem.get(by_id), by_id)
    aux = _aux(slot_items)
    author = d.get("mr_author_member_id") or (aux.get("mr") or {}).get("author_member_id")
    res = Result()
    if by_id is None:
        return res
    disc = d.get("discussion_id")
    key = f"comment:{p}:{iid}:{disc}"
    mr = aux.get("mr") or {}

    def title_of(preview):
        return f"MR !{iid} {mr.get('title') or ''} — {preview[:60]}".replace("  ", " ")

    if event.get("event_type") == "note_updated" and _on_note_edit(slot_items, key, event, by, res, title_of):
        return res

    if key in slot_items:  # 열린 스레드의 답글
        if by_id == author and d.get("resolved_mark"):
            _close(slot_items, key, res, ts, "resolved", "resolved_reply", by)
        elif by_id == _asker(slot_items[key]) and d.get("resolved_mark"):  # v2.2
            _close(slot_items, key, res, ts, "resolved", "asker_resolved", by)
    elif d.get("prefix") and by_id != author and author is not None and disc and aux.get("ended") != "closed" \
            and not _mr_is_draft(d, mr):
        preview = _strip_prefix(d.get("body_preview"))
        item = _new_item(slot_items, res, key=key, kind="comment", subtype=d["prefix"], title=title_of(preview),
                         summary=[d.get("body_preview") or ""],
                         actor=by, recipients=[_recipient(mem.get(author), author, "author")], ts=ts,
                         wait_ms=_wait_ms(waits, "comment"),
                         target={"mr_iid": iid, "issue_iid": issue_of_branch((event.get("refs") or {}).get("branch")),
                                 "branch": (event.get("refs") or {}).get("branch"), "url": mr.get("url")})
        if item is not None:
            item["note_id"] = (event.get("refs") or {}).get("note_id")  # 이 코멘트를 고치면 항목도 따라간다 (v2.4)

    # mm: 멘션된 사람이 그 MR에 코멘트 -> 그 사람 확인
    for k in _by_kind(slot_items, "mm"):
        _ack(slot_items, k, res, ts, by_id, "mr_comment", by)
    return res


# ---------- MM 링크 (MR 슬롯·이슈 슬롯 공통) ----------

def _mentioned_ids(data: dict, members: list[dict]) -> list[int]:
    names = set(data.get("mentions") or [])
    return [m["member_id"] for m in members if m.get("mm_username") and m["mm_username"] in names]


def on_mm(slot_items: dict, event: dict, members: list[dict], waits: dict, target_kind: str, target_iid: int) -> Result:
    """MM 글에 @멘션 + 이 MR/이슈 번호 -> 멘션된 사람 차례 (시나리오 3)."""
    d = event.get("data") or {}
    p = event["project_id"]
    ts = to_ms(event["occurred_at"])
    by_id = (event.get("actor") or {}).get("member_id")
    res = Result()
    if by_id is None:
        return res
    mem = _members_by_id(members)
    mentioned = [i for i in _mentioned_ids(d, members) if i != by_id]
    post = (event.get("refs") or {}).get("post_id")
    code = "mr" if target_kind == "mr" else "is"
    text = (d.get("text") or "").replace("\n", " ")
    target = {"mr_iid": target_iid if code == "mr" else None,
              "issue_iid": target_iid if code == "is" else None, "branch": None, "url": None}
    _new_item(slot_items, res, key=f"mm:{p}:{post}:{code}{target_iid}", kind="mm", subtype=None,
              title=f"MM: {text[:60]}", actor=person(mem.get(by_id), by_id),
              recipients=[_recipient(mem.get(i), i, "mentioned") for i in mentioned], ts=ts,
              wait_ms=_wait_ms(waits, "mm"), target=target)
    return res


# ---------- 이슈 슬롯: unassigned · issue · mm ----------

def on_issue_event(slot_items: dict, event: dict, members: list[dict], waits: dict) -> Result:
    d = event.get("data") or {}
    p, iid = event["project_id"], d["iid"]
    ts = to_ms(event["occurred_at"])
    by_id = (event.get("actor") or {}).get("member_id")
    mem = _members_by_id(members)
    by = person(mem.get(by_id), by_id)
    res = Result()
    aux = _aux(slot_items)
    aux["issue"] = {"title": d.get("title"), "url": d.get("url")}
    if d.get("state") == "closed":
        for key in list(_items(slot_items)):
            if slot_items[key]["kind"] == "issue_comment":  # 코멘트는 답글로만 닫힌다 (v2.1)
                continue
            _close(slot_items, key, res, ts, "resolved", "issue_closed", by)
        aux["ended"] = True
        return res
    aux.pop("ended", None)

    author = d.get("author_member_id")
    assignees = d.get("assignees") or []
    target = {"mr_iid": None, "issue_iid": iid, "branch": None, "url": d.get("url")}
    title = f"#{iid} {d.get('title') or ''}".strip()

    # unassigned: 담당자 없는 열린 이슈 -> 팀 전체
    ukey = f"unassigned:{p}:{iid}"
    if not assignees:
        team = [_recipient(m, m["member_id"], "team") for m in members if m.get("is_active", True)]
        _new_item(slot_items, res, key=ukey, kind="unassigned", subtype=None, title=title,
                  actor=person(mem.get(author), author), recipients=team, ts=ts,
                  wait_ms=_wait_ms(waits, "unassigned"), target=target)
    elif ukey in slot_items:
        _close(slot_items, ukey, res, ts, "resolved", "assigned", by)

    # issue: 작성자가 아닌 담당자 차례. 이슈가 닫힐 때까지
    ikey = f"issue:{p}:{iid}"
    targets = [a for a in assignees if a != author]
    if ikey in slot_items:
        item = slot_items[ikey]
        have = {r["member_id"] for r in item["recipients"]}
        for r in item["recipients"]:  # 담당자에서 빠진 사람은 빠짐 처리
            if r["member_id"] not in targets and not r["dismissed"]:
                r["dismissed"], r["dismissed_at"] = True, ts
        item["recipients"] += [_recipient(mem.get(a), a, "assignee") for a in targets if a not in have]
        if not [r for r in item["recipients"] if not r["dismissed"]]:
            _close(slot_items, ikey, res, ts, "dismissed", "unassigned", by)
    elif targets:
        if ikey in aux["closed"]:  # 담당자에서 빠져 닫혔다가 다시 지정되면(또는 이슈를 다시 열면) 새로 연다 (12/20)
            aux["closed"].remove(ikey)
        _new_item(slot_items, res, key=ikey, kind="issue", subtype=None, title=title,
                  actor=person(mem.get(author), author),
                  recipients=[_recipient(mem.get(a), a, "assignee") for a in targets], ts=ts,
                  wait_ms=_wait_ms(waits, "issue"), target=target)
    return res


def _asker(item: dict):
    """코멘트 항목을 연 사람(질문한 사람). v2.2: 이 사람의 "해결했어요" 답글로도 닫힌다."""
    return (item.get("actor") or {}).get("member_id")


# 정규화(comment_prefix)와 같은 규칙: 앞의 공백·굵게·인용 표시(*, _, >)를 건너뛰고 머리말을 찾고,
# "**[질문]** 본문"의 닫는 표시(**)도 같이 뗀다. backend/items/presenters.py _PREFIX_HEAD와 같게 둔다
_PREFIX_HEAD = re.compile(r"^[\s*_>]*\[(필수|질문|제안)\][*_]*\s*")


def _strip_prefix(body: str | None) -> str:
    """제목용 미리보기. 머리말([질문] 등)은 subtype으로 따로 있어서 화면이 앞에 붙이므로 제목에서는 뺀다."""
    text = (body or "").replace("\n", " ").strip()
    return _PREFIX_HEAD.sub("", text, count=1)


def _issue_comment_recipient(by_id, author, assignees):
    """이슈 머리말 코멘트의 차례 (판정규칙 v2.1 4장): 작성자가 달면 담당자, 담당자가 달면 작성자,
    제3자가 달면 담당자(없으면 작성자). 정해진 사람이 코멘트 단 사람 자신이면 없음."""
    others = [a for a in assignees if a != by_id]
    if by_id == author:
        picks, reason = others, "assignee"
    elif by_id in assignees:
        picks, reason = ([author] if author is not None else []), "author"
    elif others:
        picks, reason = others, "assignee"
    else:
        picks, reason = ([author] if author is not None else []), "author"
    return [p for p in picks if p != by_id], reason


def on_issue_note(slot_items: dict, event: dict, members: list[dict], waits: dict | None = None) -> Result:
    """이슈 코멘트. 머리말 코멘트는 issue_comment를 열고, 같은 스레드에 받는 사람의 "해결했어요" 답글로 닫는다.
    MM 요청(mm)을 받은 사람이 그 이슈에 코멘트하면 그 사람 확인."""
    d = event.get("data") or {}
    res = Result()
    by_id = (event.get("actor") or {}).get("member_id")
    if d.get("system") or by_id is None:
        return res
    ts = to_ms(event["occurred_at"])
    mem = _members_by_id(members)
    by = person(mem.get(by_id), by_id)
    p, iid, disc = event["project_id"], d.get("noteable_iid"), d.get("discussion_id")
    aux = _aux(slot_items)
    key = f"issue_comment:{p}:{iid}:{disc}"
    info = aux.get("issue") or {}

    def title_of(preview):
        return f"#{iid} {d.get('issue_title') or info.get('title') or ''} — {preview[:60]}".replace("  ", " ")

    if event.get("event_type") == "note_updated" and _on_note_edit(slot_items, key, event, by, res, title_of):
        return res
    if key in slot_items:  # 열린 스레드의 답글
        mine = any(r["member_id"] == by_id and not r["dismissed"] for r in slot_items[key]["recipients"])
        if mine and d.get("resolved_mark"):
            _close(slot_items, key, res, ts, "resolved", "resolved_reply", by)
        elif by_id == _asker(slot_items[key]) and d.get("resolved_mark"):  # v2.2
            _close(slot_items, key, res, ts, "resolved", "asker_resolved", by)
    elif d.get("prefix") and disc and not aux.get("ended") and d.get("issue_state") != "closed":
        author = d.get("issue_author_member_id")
        picks, reason = _issue_comment_recipient(by_id, author, d.get("issue_assignees") or [])
        preview = _strip_prefix(d.get("body_preview"))
        item = _new_item(slot_items, res, key=key, kind="issue_comment", subtype=d["prefix"], title=title_of(preview),
                         summary=[d.get("body_preview") or ""], actor=by,
                         recipients=[_recipient(mem.get(x), x, reason) for x in picks], ts=ts,
                         wait_ms=_wait_ms(waits or {}, "issue_comment"),
                         target={"mr_iid": None, "issue_iid": iid, "branch": None,
                                 "url": d.get("issue_url") or info.get("url")})
        if item is not None:
            item["note_id"] = (event.get("refs") or {}).get("note_id")
    for k in _by_kind(slot_items, "mm"):
        _ack(slot_items, k, res, ts, by_id, "issue_comment", by)
    return res


# ---------- 브랜치 슬롯: change ----------

def on_push(slot_items: dict, event: dict, members: list[dict], rules: list[dict], waits: dict) -> Result:
    """브랜치 push의 커밋 하나: 바뀐 파일을 모아두고, Ready MR이 있으면 변경 항목을 다시 본다."""
    aux = _aux(slot_items)
    aux["files"] = list(dict.fromkeys(aux.get("files", []) + commit_files(event)))
    if aux.get("mr") is None:
        return Result()
    return _evaluate_change(slot_items, event["project_id"], to_ms(event["occurred_at"]), members, rules, waits)


def on_branch_mr(slot_items: dict, event: dict, members: list[dict], rules: list[dict], waits: dict) -> Result:
    """이 브랜치의 MR 이벤트: MR 모습을 기억하고 변경 항목을 다시 본다."""
    d = event.get("data") or {}
    ts = to_ms(event["occurred_at"])
    aux = _aux(slot_items)
    res = Result()
    if event["event_type"] in ("mr_merged", "mr_closed") or d.get("state") in ("merged", "closed"):
        signal = "mr_merged" if (event["event_type"] == "mr_merged" or d.get("state") == "merged") else "mr_closed"
        by_id = (event.get("actor") or {}).get("member_id")
        by = person(_members_by_id(members).get(by_id), by_id)
        for key in list(_items(slot_items)):
            _close(slot_items, key, res, ts, "resolved", signal, by)
        slot_items.pop(AUX, None)  # 브랜치 작업 끝: 모아둔 파일 버림
        return res
    aux["mr"] = {k: d.get(k) for k in ("iid", "title", "source_branch", "author_member_id", "url",
                                        "draft", "reviewers")}
    return _evaluate_change(slot_items, event["project_id"], ts, members, rules, waits)


def _evaluate_change(slot_items, project_id, ts, members, rules, waits) -> Result:
    """Ready MR이 규칙 파일을 바꿨는데, 그 규칙이 정한 역할의 사람(작성자 제외)이 리뷰어에 없음 -> 작성자 차례."""
    aux = _aux(slot_items)
    mr, res = aux["mr"], Result()
    if mr.get("draft"):
        return res
    mem = _members_by_id(members)
    author, iid = mr.get("author_member_id"), mr.get("iid")
    reviewers = set(mr.get("reviewers") or [])
    for rule, files in match_rules(aux.get("files", []), rules):
        need = [m for m in members if m["member_id"] != author and m.get("is_active", True)
                and (rule.get("notify_all") or set(m.get("roles", [])) & set(rule.get("notify_roles", [])))]
        if not need:
            continue
        key = f"change:{project_id}:{iid}:{rule['id']}"
        if reviewers & {m["member_id"] for m in need}:
            if key in slot_items:
                added = next(m for m in need if m["member_id"] in reviewers)
                _close(slot_items, key, res, ts, "resolved", "reviewer_added", person(added))
            continue
        label = SUBTYPE_LABEL.get(rule["subtype"], rule["subtype"])
        names = ", ".join(f"{m['name']}님" for m in need)
        item = _new_item(slot_items, res, key=key, kind="change", subtype=rule["subtype"],
                         title=f"MR !{iid} {mr.get('title') or ''}".strip(),
                         summary=[f"{label} 파일({files[0]}{' 외 %d개' % (len(files) - 1) if len(files) > 1 else ''})인데 "
                                  f"리뷰어가 없어요. {names}을 리뷰어로 추가해 주세요"]
                         + ([rule["notice_text"]] if rule.get("notice_text") else []),
                         files=files, actor=person(mem.get(author), author),
                         recipients=[_recipient(mem.get(author), author, "author")], ts=ts,
                         wait_ms=_wait_ms(waits, "change"),
                         target={"mr_iid": iid, "issue_iid": issue_of_branch(mr.get("source_branch")),
                                 "branch": mr.get("source_branch"), "url": mr.get("url")})
        if item is not None:
            item["suggest"] = [m["member_id"] for m in need]
        elif key in slot_items:  # 열려 있으면 파일 목록만 갱신
            slot_items[key]["files"] = files
    return res
