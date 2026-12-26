"""raw 봉투 1개 -> events.collab 공통 스키마 이벤트 N개 (순수 함수, Kafka 몰라도 됨).

형식은 기술 정의서 Kafka 메시지 탭 3~5장을 따른다.
GitLab API로 붙이는 필드(reviewers 재조회, spec_diff, contains_item_ids)는 다음 단위에서 enrich.py로 붙인다.
지금은 웹훅 본문에 있는 정보만 쓴다.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone

from members import Members

SCHEMA_VERSION = 1
ZERO_SHA = "0" * 40
EVENT_NS = uuid.UUID("6b1d6f0e-3c1a-4f4e-9a65-2b7c1d0e5a10")  # event_id = uuid5(이 값, dedup_key)


# ---------- 시각 ----------

def parse_ts(value) -> datetime:
    """GitLab은 '2026-12-05T05:02:03Z', '2026-12-05T05:02:03.123+09:00', 옛 형식 '2026-12-05 05:02:03 UTC'를 섞어 쓴다.
    MM은 epoch(초 또는 밀리초)."""
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        n = int(value)
        return datetime.fromtimestamp(n / 1000 if n > 10**12 else n, tz=timezone.utc)
    s = str(value).strip()
    if s.endswith(" UTC"):
        s = s[:-4].replace(" ", "T") + "+00:00"
    s = s.replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_ms(iso_str: str) -> int:
    return int(parse_ts(iso_str).timestamp() * 1000)


# ---------- 공통 틀 ----------

def _refs(**kw):
    base = {k: None for k in ("commit_sha", "branch", "mr_iid", "note_id", "issue_iid", "post_id", "item_id")}
    base.update(kw)
    return base


def make_event(*, dedup_key, source, event_type, project_id, occurred_at, received_at, actor, refs, data):
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": str(uuid.uuid5(EVENT_NS, dedup_key)),  # 같은 사건을 다시 처리해도 같은 ID
        "dedup_key": dedup_key,
        "source": source,
        "event_type": event_type,
        "project_id": project_id,
        "occurred_at": occurred_at,
        "received_at": received_at,
        "actor": actor,
        "refs": refs,
        "data": data,
    }


def _branch(ref: str | None):
    return ref[len("refs/heads/"):] if ref and ref.startswith("refs/heads/") else ref


# ---------- GitLab ----------

def from_push(env, p, members: Members):
    """push 1개 -> push 이벤트 1개 + commit 이벤트 N개.
    판정 시각은 push를 받은 시각(received_at). 커밋 작성 시각은 오래됐을 수 있어서 안 쓴다."""
    project_id = p.get("project_id") or (p.get("project") or {}).get("id")
    branch = _branch(p.get("ref"))
    after = p.get("after")
    if not after or after == ZERO_SHA:  # 브랜치 삭제 push
        return []
    # 백필은 push 시각(GitLab Events API의 created_at)을 pushed_at으로 따로 싣는다. 받은 시각은 백필을 돌린 시각이라
    at = iso(parse_ts(p["pushed_at"])) if p.get("pushed_at") else env["received_at"]
    pusher = members.by_gitlab(p.get("user_username"))
    commits = p.get("commits") or []
    # 웹훅에는 최근 20개 커밋만 온다(total_commits_count가 더 클 수 있음). 나머지는 확장 백필에서 채운다

    events = [make_event(
        dedup_key=f"gitlab:push:{project_id}:{branch}:{after}",
        source="gitlab", event_type="push", project_id=project_id,
        occurred_at=at, received_at=env["received_at"], actor=pusher,
        refs=_refs(commit_sha=after, branch=branch),
        data={"branch": branch, "before_sha": p.get("before"), "after_sha": after,
              "commit_shas": [c["id"] for c in commits],
              "total_commits_count": p.get("total_commits_count", len(commits)),
              "contains_item_ids": []},  # enrich 단계에서 채움
    )]
    for c in commits:
        author = members.by_email((c.get("author") or {}).get("email")) or pusher
        events.append(make_event(
            dedup_key=f"gitlab:commit:{c['id']}",
            source="gitlab", event_type="commit", project_id=project_id,
            occurred_at=at, received_at=env["received_at"], actor=author,
            refs=_refs(commit_sha=c["id"], branch=branch),
            data={"message": (c.get("message") or "").strip(),
                  "files": {"added": c.get("added", []), "modified": c.get("modified", []),
                            "removed": c.get("removed", [])},
                  "spec_diff": None},  # enrich 단계에서 채움
        ))
    return events


MR_ACTIONS = {
    "open": "mr_opened", "reopen": "mr_opened",
    "update": "mr_updated",
    "approved": "mr_approved",
    "unapproved": "mr_unapproved",  # 승인 취소 -> 머지 대기 조건이 깨짐
    "merge": "mr_merged",
    "close": "mr_closed",
}


SYNC = "sync"  # 백필(pipeline/backfill)이 GitLab API로 만든 "지금 모습" 한 장. 웹훅에는 없는 action


def _fingerprint(*parts) -> str:
    """백필 스냅샷의 dedup_key용. 같은 시각·같은 모습이면 같은 값 -> 백필을 여러 번 돌려도 한 번만 처리"""
    return hashlib.sha1(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def _sync_mr_type(state):
    return {"merged": "mr_merged", "closed": "mr_closed"}.get(state, "mr_updated")


def from_merge_request(env, p, members: Members):
    a = p.get("object_attributes") or {}
    action = a.get("action")
    event_type = _sync_mr_type(a.get("state")) if action == SYNC else MR_ACTIONS.get(action)
    if event_type is None:  # approval·unapproval 등 나머지는 판정에 안 씀
        return []
    project_id = (p.get("project") or {}).get("id") or a.get("target_project_id")
    if a.get("action") in ("approved", "unapproved"):
        # 12/15 실제 데이터로 확인: 승인·승인 취소는 MR의 updated_at을 안 바꾼다. updated_at을 쓰면 승인 시각이
        # MR을 마지막으로 고친 시각(몇 시간 전)이 되고, 머지 대기가 열리자마자 정체된다. 받은 시각을 쓴다
        updated = env["received_at"]
    else:
        updated = iso(parse_ts(a.get("updated_at") or env["received_at"]))
    iid = a.get("iid")
    reviewers = p.get("reviewers") or []
    # 모든 MR 이벤트에 MR의 현재 모습을 통째로 싣는다 (12/14). Flink가 MR 정보를 따로 기억하지 않아도
    # 이벤트 하나만 보고 리뷰·머지 대기·변경(리뷰어 없음)을 판정할 수 있게
    data = {
        "iid": iid, "url": a.get("url"),
        "title": a.get("title"),
        # 12/18: 논의 문서(docs)·검색·추천의 본문
        "description": (a.get("description") or "")[:BODY_MAX],
        "source_branch": a.get("source_branch"),
        "target_branch": a.get("target_branch"),
        "state": a.get("state"),  # opened / merged / closed
        # Draft 여부. 옛 GitLab은 work_in_progress만 보낸다
        "draft": bool(a.get("draft", a.get("work_in_progress", False))),
        # MR 작성자. user는 '이 이벤트를 일으킨 사람'이라 update 때는 작성자가 아닐 수 있다
        "author_member_id": members.by_gitlab_id(a.get("author_id")),
        # SSAFY GitLab은 최상위 reviewers 배열을 보내준다 (12/7 실제 payload로 확인). state=approved면 승인한 리뷰어
        "reviewers": [m for m in (members.by_gitlab(r.get("username"))["member_id"]
                                  for r in reviewers) if m is not None],
        "approved_by": [m for m in (members.by_gitlab(r.get("username"))["member_id"]
                                    for r in reviewers if r.get("state") == "approved") if m is not None],
    }
    if action == SYNC:
        # 웹훅 키(action:updated_at)와 겹치지 않게 모습까지 넣는다. 승인은 updated_at을 안 바꾸므로 시각만으로는 부족
        key = f"gitlab:mr:{iid}:{SYNC}:{updated}:" + _fingerprint(
            data["state"], data["draft"], sorted(data["reviewers"]), sorted(data["approved_by"]))
    else:
        key = f"gitlab:mr:{iid}:{action}:{updated}"
    return [make_event(
        dedup_key=key,
        source="gitlab", event_type=event_type, project_id=project_id,
        occurred_at=updated, received_at=env["received_at"],
        actor=members.by_gitlab((p.get("user") or {}).get("username")),
        refs=_refs(mr_iid=iid, branch=a.get("source_branch")),
        data=data,
    )]


PREFIXES = {"[필수]": "required", "[질문]": "question", "[제안]": "suggestion"}
RESOLVED_MARK = "해결했어요"  # 컨벤션: 고쳤으면 그 코멘트에 이 말을 넣어 답글


BODY_MAX = 2000  # events.data.body 최대 길이 (상세 화면 코멘트 스레드)


def unescape_md(text: str | None) -> str:
    """GitLab 새 편집기(rich text)는 대괄호를 마크다운 이스케이프해서 보낸다: "[질문]" -> "\\[질문\\]".
    12/15 실제 데이터로 확인(events 244: "\\[질문\\] 감지 테스트예요"). 화면·판정에 쓰기 전에 되돌린다."""
    return re.sub(r"\\([\[\]])", r"\1", text or "")


def comment_prefix(body: str | None) -> str | None:
    """코멘트 맨 앞의 머리말. 컨벤션을 지킨 코멘트만 항목을 연다 (정체 시나리오 2).
    앞에 붙은 굵게·인용 표시(**, __, >)와 공백은 건너뛴다."""
    head = re.sub(r"^[\s*_>]+", "", unescape_md(body))
    return next((code for tag, code in PREFIXES.items() if head.startswith(tag)), None)


def _mr_draft(mr: dict | None) -> bool | None:
    """웹훅의 merge_request 객체에서 Draft 여부. 정보가 없으면 None(모름)."""
    if not mr or ("draft" not in mr and "work_in_progress" not in mr):
        return None
    return bool(mr.get("draft", mr.get("work_in_progress")))


def from_note(env, p, members: Members):
    a = p.get("object_attributes") or {}
    ntype = a.get("noteable_type")
    refs = _refs(note_id=a.get("id"))
    if ntype == "MergeRequest":
        mr = p.get("merge_request") or {}
        iid = mr.get("iid")
        refs["mr_iid"] = iid
        refs["branch"] = mr.get("source_branch")  # 변경 항목 자동 해결이 브랜치로 MR을 찾는다
    elif ntype == "Issue":
        iid = (p.get("issue") or {}).get("iid")
        refs["issue_iid"] = iid
    elif ntype == "Commit":
        iid = (p.get("commit") or {}).get("id")
        refs["commit_sha"] = iid
    else:  # Snippet 등
        return []
    created_dt = parse_ts(a.get("created_at") or env["received_at"])
    created = iso(created_dt)
    note = unescape_md(a.get("note"))
    events = [make_event(
        dedup_key=f"gitlab:note:{a.get('id')}",  # 처음 받은 모습. 수정본이 와도 같은 키라 한 번만 (없던 코멘트면 채워진다)
        source="gitlab", event_type="note_created",
        project_id=(p.get("project") or {}).get("id") or a.get("project_id"),
        occurred_at=created, received_at=env["received_at"],
        actor=members.by_gitlab((p.get("user") or {}).get("username")),
        refs=refs,
        data={"noteable_type": ntype, "noteable_iid": iid, "body_preview": note[:200],
              # 스레드 정보 (12/8 실제 payload로 확인). 같은 스레드의 코멘트·답글은 discussion_id가 같다
              # note_type: None = 스레드 시작(일반 코멘트), "DiscussionNote" = 스레드 안 답글, "DiffNote" = 코드 줄 코멘트
              "discussion_id": a.get("discussion_id"), "note_type": a.get("type"),
              "system": bool(a.get("system")),
              # 12/14 컨벤션: 리뷰 코멘트 머리말, 해결 답글 표시 (본문 전체에서 판정. body_preview는 200자라)
              "prefix": comment_prefix(note),
              "resolved_mark": RESOLVED_MARK in note,
              "mr_author_member_id": members.by_gitlab_id((p.get("merge_request") or {}).get("author_id"))
              if ntype == "MergeRequest" else None,
              # 12/22 v2.5: Draft MR에 단 코멘트는 항목을 안 연다. 코멘트 웹훅에 실린 MR의 지금 상태
              "mr_draft": _mr_draft(p.get("merge_request")) if ntype == "MergeRequest" else None,
              # 12/14 v1.4: 상세 화면 스레드용 본문 (2000자까지)
              "body": note[:BODY_MAX],
              # 12/14: 코드 줄에 단 코멘트(DiffNote)의 위치. 상세 화면 스레드에 "파일 42번째 줄"로 보여준다
              "position": _note_position(a),
              # 12/14 v1.4: 이슈 코멘트(issue_comment) 차례 판정용
              **(_issue_of_note(p, members) if ntype == "Issue" else
                 {"issue_author_member_id": None, "issue_assignees": [], "issue_state": None})},
    )]
    # 12/20: 코멘트를 고치면 GitLab이 같은 Note Hook을 다시 보낸다. 수정본은 note_updated로 따로 남긴다
    # (머리말이 바뀌거나 지워지면 판정이 항목을 옮기거나 닫는다. 화면 스레드·논의 문서도 수정본을 쓴다)
    if is_edit(a, created_dt):
        updated = iso(parse_ts(a["updated_at"]))
        events.append(make_event(
            dedup_key=f"gitlab:note:{a.get('id')}:edit:{updated}",
            source="gitlab", event_type="note_updated",
            project_id=events[0]["project_id"], occurred_at=updated, received_at=env["received_at"],
            actor=events[0]["actor"], refs=refs, data={**events[0]["data"], "note_id": a.get("id")},
        ))
    return events


EDIT_MIN_SECONDS = 2  # 만들 때도 updated_at이 created_at과 조금 다를 수 있어서


def is_edit(a: dict, created) -> bool:
    """수정 웹훅인가. GitLab이 action(create·update)을 주면 그걸 믿고, 없으면 updated_at이 created_at보다 늦은지 본다."""
    if a.get("action") in ("create", "update"):
        return a["action"] == "update"
    if not a.get("updated_at"):
        return False
    return (parse_ts(a["updated_at"]) - created).total_seconds() >= EDIT_MIN_SECONDS


def _note_position(a: dict) -> dict | None:
    """DiffNote만 {file, line}. 새 줄(추가·그대로)은 new_path·new_line, 지운 줄은 old_path·old_line."""
    pos = a.get("position") or {}
    if a.get("type") != "DiffNote" or not pos:
        return None
    if pos.get("new_line") is not None:
        return {"file": pos.get("new_path"), "line": pos["new_line"]}
    if pos.get("old_line") is not None:
        return {"file": pos.get("old_path"), "line": pos["old_line"]}
    return {"file": pos.get("new_path") or pos.get("old_path"), "line": None}  # 파일 전체에 단 코멘트


def _issue_of_note(p, members: Members) -> dict:
    """Note Hook의 issue 객체: author_id·assignee_ids는 GitLab 사용자 id다."""
    i = p.get("issue") or {}
    ids = i.get("assignee_ids")
    if ids is None and i.get("assignee_id"):
        ids = [i["assignee_id"]]
    assignees = [m for m in (members.by_gitlab_id(x) for x in (ids or [])) if m is not None]
    return {"issue_author_member_id": members.by_gitlab_id(i.get("author_id")),
            "issue_assignees": assignees, "issue_state": i.get("state"),
            "issue_title": i.get("title"), "issue_url": i.get("url")}


def from_issue(env, p, members: Members):
    a = p.get("object_attributes") or {}
    updated = iso(parse_ts(a.get("updated_at") or env["received_at"]))
    assignees = _issue_assignees(p, a, members)
    key = f"gitlab:issue:{a.get('iid')}:{a.get('action')}:{updated}"
    if a.get("action") == SYNC:
        key += ":" + _fingerprint(a.get("state"), sorted(assignees))
    elif a.get("action") == "update" and "updated_at" not in (p.get("changes") or {}):
        # 12/21: GitLab은 담당자를 연달아 바꾸면 두 번째부터 updated_at을 안 올린다 (changes에 updated_at 없음).
        # 그대로면 앞 웹훅과 키가 같아 중복으로 버려진다 -> 바뀐 모습을 키에 넣고, 시각은 받은 시각으로
        key += ":" + _fingerprint(a.get("state"), sorted(assignees))
        updated = iso(parse_ts(env["received_at"]))
    return [make_event(
        dedup_key=key,
        source="gitlab", event_type="issue_changed",
        project_id=(p.get("project") or {}).get("id") or a.get("project_id"),
        occurred_at=updated, received_at=env["received_at"],
        actor=members.by_gitlab((p.get("user") or {}).get("username")),
        refs=_refs(issue_iid=a.get("iid")),
        data={"iid": a.get("iid"), "action": a.get("action"), "state": a.get("state"),
              "milestone_id": a.get("milestone_id"),
              # 12/14: 이슈 처리 대기·이슈 방치 판정용
              "title": a.get("title"), "url": a.get("url"),
              "description": (a.get("description") or "")[:BODY_MAX],  # 12/18: 논의 문서 본문
              "author_member_id": members.by_gitlab_id(a.get("author_id")),
              "assignees": assignees},
    )]


def _issue_assignees(p, a, members: Members) -> list[int]:
    """담당자 member_id 목록. 최상위 assignees(username)를 먼저 보고, 없으면 assignee_ids(GitLab id)."""
    if p.get("assignees") is not None:
        ids = [members.by_gitlab(u.get("username"))["member_id"] for u in p["assignees"]]
    else:
        ids = [members.by_gitlab_id(i) for i in (a.get("assignee_ids") or [])]
    return [i for i in ids if i is not None]


GITLAB_HANDLERS = {
    "Push Hook": from_push,
    "Merge Request Hook": from_merge_request,
    "Note Hook": from_note,
    "Issue Hook": from_issue,
}


# ---------- Mattermost ----------

MR_PATTERNS = [re.compile(r"(?<![\w/])!(\d+)\b"), re.compile(r"/-/merge_requests/(\d+)")]
ISSUE_PATTERNS = [re.compile(r"(?<![\w/&])#(\d+)\b"), re.compile(r"/-/(?:issues|work_items)/(\d+)")]
MENTION = re.compile(r"(?<![\w.])@([A-Za-z0-9._-]+)")


def _all(patterns, text):
    found = []
    for pat in patterns:
        found += [int(x) for x in pat.findall(text)]
    return sorted(set(found))


def extract_refs(text: str):
    """'!7 반영했어요', '#12', MR·이슈 URL에서 번호를 뽑는다. 해결 조건 ③과 팀 약속 2번이 이걸로 판정된다."""
    return {"mr_iids": _all(MR_PATTERNS, text), "issue_iids": _all(ISSUE_PATTERNS, text),
            "mentions": sorted(set(MENTION.findall(text)))}


# 12/21에 이름을 FlowLab으로 바꿈. 아직 예전 코드로 도는 notifier가 있을 수 있어 옛 머리말도 버린다
BOT_PREFIXES = ("[FlowLab]", "[소통 비서]")  # 우리 알림 봇이 올리는 글. 다시 읽으면 알림이 자기 정체를 닫을 수 있어서 버린다


def from_mattermost(env, p, members: Members, mm_project):
    """mm_project: channel_id -> project_id 함수(v0.4, projects.Projects.mm_project) 또는 고정 프로젝트 id."""
    text = p.get("text") or ""
    if text.lstrip().startswith(BOT_PREFIXES):
        return []
    project_id = mm_project(p.get("channel_id")) if callable(mm_project) else mm_project
    if project_id is None:  # 어느 프로젝트에도 없는 채널 (수신에서 거른 뒤 프로젝트를 끈 경우 등)
        return []
    occurred = iso(parse_ts(p["timestamp"])) if p.get("timestamp") else env["received_at"]
    refs_found = extract_refs(text)
    return [make_event(
        dedup_key=f"mm:post:{p.get('post_id')}",
        source="mattermost", event_type="mm_message", project_id=project_id,
        occurred_at=occurred, received_at=env["received_at"],
        actor=members.by_mm(p.get("user_name")),
        refs=_refs(post_id=p.get("post_id")),
        data={"channel_id": p.get("channel_id"), "text": text, **refs_found},
    )]


# ---------- 하트비트 ----------

def tick(project_id, now: datetime | None = None):
    """조용한 시간에도 워터마크가 흐르게 하는 시계 이벤트 (Kafka 메시지 탭 4장)."""
    at = iso(now or datetime.now(timezone.utc))
    return make_event(
        dedup_key=f"tick:{project_id}:{at}",
        source="app", event_type="tick", project_id=project_id,
        occurred_at=at, received_at=at,
        actor={"member_id": None, "gitlab_username": None, "mm_username": None},
        refs=_refs(), data={},
    )


# ---------- 입구 ----------

def normalize(envelope: dict, members: Members, mm_project) -> list[dict]:
    """raw 봉투 하나를 공통 스키마 이벤트 리스트로. 판정에 안 쓰는 웹훅이면 빈 리스트.
    mm_project: MM 글의 프로젝트를 찾는 함수(channel_id -> project_id) 또는 고정 id. GitLab은 본문의 id를 쓴다."""
    if envelope.get("source") == "gitlab":
        handler = GITLAB_HANDLERS.get(envelope.get("source_event"))
        events = handler(envelope, envelope["payload"], members) if handler else []
        if envelope.get("backfill"):  # GitLab API로 메운 것 (pipeline/backfill). 지연 측정에서 뺄 수 있게 표시
            for ev in events:
                ev["data"]["via"] = "backfill"
        return events
    if envelope.get("source") == "mattermost":
        return from_mattermost(envelope, envelope["payload"], members, mm_project)
    return []
