"""항목을 화면에 보여줄 때 쓰는 계산 (API 명세서 v0.3 2장 · 4.1 · 4.6).

DB 값을 바꾸지 않고 읽어서 만들기만 한다. 항목 상태는 Flink만 바꾼다.
"""

import re
from datetime import UTC

from members.models import Member

from .models import GROUP, Kind, ResolutionMethod, Signal, Status

OPEN = (Status.WAITING, Status.GAP)
CLOSED = (Status.RESOLVED, Status.DISMISSED)

# 컨벤션 브랜치 이름: 12-로그인-기능, feature/12-gap-api -> 12 (Flink gap_logic.BRANCH_ISSUE와 같은 규칙)
BRANCH_ISSUE = re.compile(r"^(?:[^/]+/)?(\d+)-")

PREFIX_LABEL = {"required": "필수", "question": "질문", "suggestion": "제안"}
COMMENT_KINDS = (Kind.COMMENT, Kind.ISSUE_COMMENT)
MR_KINDS = (Kind.REVIEW, Kind.COMMENT, Kind.MERGE)


# 정규화(comment_prefix)와 같은 규칙: 앞의 공백·굵게·인용 표시(*, _, >)를 건너뛰고 머리말을 찾는다.
# "**[질문]** 본문"처럼 머리말만 굵게 했으면 닫는 표시(**)도 같이 뗀다.
# pipeline/detector/gap_logic.py _PREFIX_HEAD와 같게 둔다
_PREFIX_HEAD = re.compile(r"^[\s*_>]*\[(필수|질문|제안)\][*_]*\s*")


def strip_prefix(text: str) -> str:
    """코멘트 본문 앞의 머리말([필수] 등)을 뗀다. 머리말은 subtype으로 따로 보여준다.
    머리말이 없으면 앞의 꾸밈 표시도 건드리지 않는다."""
    return _PREFIX_HEAD.sub("", text or "", count=1)


def summary(item) -> list[str]:
    """Flink는 코멘트 항목 summary[0]에 머리말까지 든 본문을 넣는다. 화면에는 머리말을 떼고 준다."""
    if item.kind in COMMENT_KINDS and item.summary:
        return [strip_prefix(item.summary[0]), *item.summary[1:]]
    return list(item.summary or [])


def iso(at) -> str | None:
    """명세서 1장 시각 형식: UTC, 초 단위, Z로 끝남."""
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if at else None


def group(item) -> str | None:
    return GROUP.get(item.kind)


def find_recipient(item, member: Member):
    # prefetch된 recipients를 쓰려고 filter 대신 파이썬에서 찾는다
    return next((r for r in item.recipients.all() if r.member_id == member.id), None)


def is_pending(rec) -> bool:
    """아직 빠지지 않은 받는 사람 (acknowledged_at은 확장 mm용, MVP에서는 비어 있다)."""
    return rec is not None and rec.acknowledged_at is None and rec.dismissed_at is None


def pending_recipients(item) -> list:
    return [r for r in item.recipients.all() if is_pending(r)]


# ---- 받은 것 카드의 버튼 글자 · 할 일 (명세서 2장 표) ----

_GO_TODO = {
    Kind.REVIEW: ("리뷰하러 가기", "MR을 보고 승인하거나 코멘트를 남겨 주세요"),
    Kind.COMMENT: ("답하러 가기", '고친 뒤 그 코멘트에 답글로 "해결했어요"를 달아 주세요'),
    Kind.ISSUE_COMMENT: ("답하러 가기", '답하고 그 코멘트에 답글로 "해결했어요"를 달아 주세요'),
    Kind.MERGE: ("머지하러 가기", "승인하셨어요. 머지해 주세요"),
    Kind.ISSUE: ("이슈 보기", "처리하고 이슈를 닫아 주세요 (연결된 MR이 머지되면 자동으로 닫혀요)"),
}


def go_todo(item, viewer: Member | None) -> tuple[str | None, str | None]:
    """로그인한 사람이 지금 차례(받는 사람)인 열린 항목만 채운다."""
    if viewer is None or item.status not in OPEN or not is_pending(find_recipient(item, viewer)):
        return None, None
    return _GO_TODO.get(item.kind, (None, None))


# ---- 번호 · 링크 ----


def issue_iid(item) -> int | None:
    """item_key에서 이슈 번호를 꺼낸다 (items 테이블에 칸이 없어서).

    issue · issue_comment · unassigned: {kind}:{project}:{issue}[:…], mm: mm:{project}:{post}:is{issue},
    나머지(MR 항목)는 소스 브랜치 이름 앞 숫자.
    """
    parts = item.item_key.split(":")
    by_issue = item.kind in (Kind.ISSUE, Kind.ISSUE_COMMENT, Kind.UNASSIGNED)
    if by_issue and len(parts) >= 3 and parts[2].isdigit():
        return int(parts[2])
    if item.kind == Kind.MM and len(parts) >= 4 and parts[3].startswith("is") and parts[3][2:].isdigit():
        return int(parts[3][2:])
    m = BRANCH_ISSUE.match(item.target_branch or "")
    return int(m.group(1)) if m else None


def discussion_id(item) -> str | None:
    """코멘트 항목의 스레드 id: {kind}:{project}:{mr 또는 issue}:{discussion_id}."""
    if item.kind not in COMMENT_KINDS:
        return None
    parts = item.item_key.split(":", 3)
    return parts[3] if len(parts) == 4 else None


def gitlab_url(item, note_id: int | None = None) -> str | None:
    """target.url. 코멘트 항목은 그 코멘트(#note_…), MR 항목은 MR, 이슈 항목은 이슈."""
    base = item.project.web_url.rstrip("/")
    anchor = f"#note_{note_id}" if note_id and item.kind in COMMENT_KINDS else ""
    if item.target_mr_iid is not None:
        return f"{base}/-/merge_requests/{item.target_mr_iid}{anchor}"
    if item.kind in (Kind.ISSUE, Kind.ISSUE_COMMENT, Kind.UNASSIGNED, Kind.MM):
        n = issue_iid(item)
        if n is not None:
            return f"{base}/-/issues/{n}{anchor}"
    if item.target_commit_sha:
        return f"{base}/-/commit/{item.target_commit_sha}"
    return None


def resolution(item) -> dict | None:
    if item.status not in CLOSED:
        return None
    return {
        "method": item.resolution_method,
        "signal": item.resolution_signal,
        "by": item.resolved_by_member,  # 시리얼라이저가 Member 객체로 바꾼다
    }


# ---- 닫힘 문구 (명세서 4.1 표). MM 닫힘 알림도 같은 문장을 쓴다 ----

_CLOSED_WITH_BY = {
    Signal.MR_APPROVED: "{by}님이 승인했어요",
    Signal.RESOLVED_REPLY: '{by}님이 "해결했어요"를 달았어요',
    Signal.ASKER_RESOLVED: '질문한 {by}님이 "해결했어요"를 달았어요',  # v2.2
    Signal.MR_MERGED: "{by}님이 머지했어요",
    Signal.ISSUE_CLOSED: "{by}님이 이슈를 닫았어요",
    Signal.MR_CLOSED: "{by}님이 MR을 머지하지 않고 닫았어요",
    # 아래는 확장 kind · 12/14 전 항목
    Signal.MR_COMMENT: "{by}님이 MR에 답했어요",
    Signal.ISSUE_COMMENT: "{by}님이 이슈에 답했어요",
    Signal.REVIEWER_ADDED: "{by}님이 리뷰어로 지정됐어요",
    Signal.ACKNOWLEDGE: "{by}님이 확인했어요",
}
# 닫은 사람을 모를 때(또는 문장에 사람이 없을 때)
_CLOSED_NO_BY = {
    Signal.MR_MERGED: "MR이 머지됐어요",
    Signal.ISSUE_CLOSED: "이슈가 닫혔어요",
    Signal.MR_CLOSED: "MR이 머지 없이 닫혔어요",
    Signal.REVIEWER_REMOVED: "리뷰어에서 빠졌어요",
    Signal.UNASSIGNED: "담당자에서 빠졌어요",
    Signal.MR_UNAPPROVED: "승인이 취소됐어요",
    Signal.ASSIGNED: "담당자가 정해졌어요",
    Signal.ASKER_RESOLVED: "질문한 사람이 해결했어요",
    Signal.PREFIX_REMOVED: "머리말이 사라졌어요",  # v2.4: 실수로 지웠으면 다시 달면 다시 열린다
}


def closed_sentence(status: str, method: str | None, signal: str | None, by_name: str | None) -> str:
    """누가 어떻게 닫았는지 한 문장. 항목 화면(closed_text)과 MM 닫힘 알림(gaps.events)이 같이 쓴다."""
    if signal in _CLOSED_WITH_BY and by_name:
        return _CLOSED_WITH_BY[signal].format(by=by_name)
    if signal in _CLOSED_NO_BY:
        return _CLOSED_NO_BY[signal]
    if status == Status.DISMISSED:
        return "관련 없는 항목으로 닫혔어요"  # 12/14 전 [관련 없어요]·cleanup_v1_items.sql
    return "자동으로 닫혔어요" if method == ResolutionMethod.AUTO else "해결됐어요"


# 12/21: 담당자·리뷰어에서 뺀 일은 "누가 누구를 뺐는지"로 쓴다.
# 열릴 때 문장("은아님이 나를 담당자로 지정했어요")과 짝이 맞게: "은아님이 나를 담당자에서 뺐어요" / 뺀 사람이 보면 "내가 성현님을 담당자에서 뺐어요"
_REMOVED_ROLE = {Signal.UNASSIGNED: "담당자", Signal.REVIEWER_REMOVED: "리뷰어"}


def _removed_text(item, signal, viewer_id) -> str | None:
    role = _REMOVED_ROLE[signal]
    by = item.resolved_by_member
    gone = [r.member for r in item.recipients.all() if r.dismissed_at]
    if not gone:
        return None

    def subj(m):
        return "내가" if m.id == viewer_id else f"{m.name}님이"

    if by is None or (len(gone) == 1 and gone[0].id == by.id):  # 뺀 사람을 모르거나, 스스로 빠짐
        who = by or (gone[0] if len(gone) == 1 else None)
        return f"{subj(who)} {role}에서 빠졌어요" if who else f"{role}에서 빠졌어요"
    if any(m.id == viewer_id for m in gone) and len(gone) == 1:
        obj = "나를"
    else:
        obj = "·".join("나" if m.id == viewer_id else m.name for m in gone) + "님을"
    return f"{subj(by)} {obj} {role}에서 뺐어요"


def closed_text(item, viewer=None) -> str | None:
    """닫힌 이유 한 문장. viewer(지금 보는 팀원)를 주면 그 사람 입장으로 바꾼다 (최근 닫힘 목록).

    - 담당자·리뷰어에서 뺌: "은아님이 나를 담당자에서 뺐어요" / "내가 성현님을 담당자에서 뺐어요" (12/21)
    - 닫은 사람이 자기 자신이면: "성현님이 승인했어요" 대신 "내가 승인했어요"
    """
    if item.status not in CLOSED:
        return None
    by = item.resolved_by_member
    by_name = by.name if by else None
    signal = item.resolution_signal
    viewer_id = getattr(viewer, "id", viewer) if viewer is not None else None
    if signal in _REMOVED_ROLE:
        text = _removed_text(item, signal, viewer_id)
        if text:
            return text
    if viewer_id is not None and by and by.id == viewer_id and signal in _CLOSED_WITH_BY:
        if signal == Signal.ASKER_RESOLVED:
            return '내가 "해결했어요"를 달았어요'
        return _CLOSED_WITH_BY[signal].replace("{by}님이", "내가")
    return closed_sentence(item.status, item.resolution_method, signal, by_name)


# ---- 상세: 차례 · 닫히는 조건 (명세서 4.6) ----

# 받는 사람의 역할 이름. issue_comment는 reason(author · assignee)으로 정한다
_NOW_ROLE = {
    Kind.REVIEW: "리뷰어",
    Kind.COMMENT: "MR 작성자",
    Kind.MERGE: "승인한 리뷰어",
    Kind.ISSUE: "담당자",
}
_ISSUE_ROLE = {"author": "이슈 작성자", "assignee": "담당자"}
_ACTOR_ROLE = {
    Kind.REVIEW: "MR 작성자",
    Kind.COMMENT: "코멘트 단 사람",
    Kind.ISSUE_COMMENT: "코멘트 단 사람",
    Kind.MERGE: "MR 작성자",
    Kind.ISSUE: "이슈 작성자",
}


def _comment_tag(item) -> str:
    tag = PREFIX_LABEL.get(item.subtype)
    return f"[{tag}] " if tag else ""


def _why_now(item) -> str:
    actor = item.actor_member.name
    if item.kind == Kind.REVIEW:
        return f"{actor}님이 리뷰를 요청했어요"
    if item.kind in COMMENT_KINDS:
        return f"{actor}님이 {_comment_tag(item)}코멘트를 남겨서 확인이 필요해요"
    if item.kind == Kind.MERGE:
        return "MR을 승인해서 머지할 차례예요"
    if item.kind == Kind.ISSUE:
        return f"{actor}님이 담당자로 지정했어요"
    return "새 요청이 왔어요"


def turn(item) -> dict:
    """지금 차례인 사람(받는 사람)과 기다리는 사람(actor)."""
    now = []
    for r in pending_recipients(item):
        if item.kind == Kind.ISSUE_COMMENT:
            role = _ISSUE_ROLE.get(r.reason, "받는 사람")
        else:
            role = _NOW_ROLE.get(item.kind, "받는 사람")
        now.append({"member": r.member, "role_text": role, "why": _why_now(item)})
    waiting = [
        {
            "member": item.actor_member,
            "role_text": _ACTOR_ROLE.get(item.kind, "요청한 사람"),
            "why": "답을 기다리는 중",
        }
    ]
    return {"now": now, "waiting": waiting}


# kind별 닫히는 조건: (문장, 그 조건으로 닫혔을 때의 signal). 질문한 사람의 답글은 판정규칙 v2.2 (12/18)
_CLOSE_CONDITIONS = {
    Kind.REVIEW: [
        ("그 리뷰어 Approve", Signal.MR_APPROVED),
        ("MR 머지", Signal.MR_MERGED),
        ("MR이 머지 없이 닫힘", Signal.MR_CLOSED),
    ],
    Kind.COMMENT: [
        ('그 코멘트에 "해결했어요" 답글', Signal.RESOLVED_REPLY),
        ('질문한 사람이 "해결했어요" 답글', Signal.ASKER_RESOLVED),
        ("MR이 머지 없이 닫힘", Signal.MR_CLOSED),
    ],
    Kind.ISSUE_COMMENT: [
        ('그 코멘트에 "해결했어요" 답글', Signal.RESOLVED_REPLY),
        ('질문한 사람이 "해결했어요" 답글', Signal.ASKER_RESOLVED),
    ],
    Kind.MERGE: [("누군가 머지", Signal.MR_MERGED), ("MR이 머지 없이 닫힘", Signal.MR_CLOSED)],
    Kind.ISSUE: [("이슈 닫힘 (직접 Close 또는 Closes # MR 머지)", Signal.ISSUE_CLOSED)],
}


# 할 일이 없어져서 닫힌 이유. 위 조건에 없으므로 그렇게 닫힌 항목에만 한 줄 더한다 (열린 항목에는 안내하지 않는다)
_GONE_CONDITIONS = {
    Signal.UNASSIGNED: "담당자에서 빠짐",
    Signal.REVIEWER_REMOVED: "리뷰어에서 빠짐",
    Signal.MR_UNAPPROVED: "승인이 취소됨",
    Signal.PREFIX_REMOVED: "코멘트에서 머리말을 지움",
}


def close_conditions(item) -> list[dict]:
    rows = []
    for text, signal in _CLOSE_CONDITIONS.get(item.kind, []):
        met = item.status in CLOSED and item.resolution_signal == signal
        rows.append({"text": text, "met": met, "at": iso(item.resolved_at) if met else None})
    if item.status in CLOSED and item.resolution_signal in _GONE_CONDITIONS:
        text = _GONE_CONDITIONS[item.resolution_signal]
        rows.append({"text": text, "met": True, "at": iso(item.resolved_at)})
    return rows


def close_note(item) -> str | None:
    """헷갈리기 쉬운 것 한 줄."""
    if item.kind == Kind.COMMENT:
        return f"{item.actor_member.name}님이 MR을 승인하거나 MR이 머지돼도 이 코멘트는 닫히지 않아요"
    if item.kind == Kind.ISSUE_COMMENT:
        return "이슈가 닫혀도 이 코멘트는 닫히지 않아요"
    return None


# ---- 처리 이력: 따로 저장하지 않고 항목·알림 기록에서 만든다 (ERD 4장 마지막) ----

_DETECTED = {
    Kind.REVIEW: "{actor}님이 리뷰어 지정 → 항목 생김",
    Kind.COMMENT: "{actor}님 {tag}코멘트 → 항목 생김",
    Kind.ISSUE_COMMENT: "{actor}님 {tag}코멘트 → 항목 생김",
    Kind.MERGE: "승인됨 → 머지 대기 시작",
    Kind.ISSUE: "{actor}님이 담당자 지정 → 항목 생김",
}


def history(item, notifications) -> list[dict]:
    detected = _DETECTED.get(item.kind, "감지").format(actor=item.actor_member.name, tag=_comment_tag(item))
    rows = [{"at": item.changed_at, "type": "detected", "text": detected}]
    if item.gap_at:
        hours = round((item.due_at - item.changed_at).total_seconds() / 3600, 1)
        rows.append({"at": item.gap_at, "type": "gap", "text": f"기준 시간 {hours:g}시간 지남 → 정체"})
    for n in notifications:
        if n.sent_at:
            text = "MM 알림 발송" if n.type == "gap_opened" else "MM 닫힘 알림 발송"
            rows.append({"at": n.sent_at, "type": "notified", "text": text})
    if item.status in CLOSED and item.resolved_at:
        rows.append({"at": item.resolved_at, "type": item.status, "text": closed_text(item)})
    rows.sort(key=lambda r: r["at"])
    return [{**r, "at": iso(r["at"])} for r in rows]
