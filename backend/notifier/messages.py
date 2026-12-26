"""알림 문구와 조용한 시간 계산 (판정규칙 v2.1 6장). DB에 쓰지 않는다.

입력은 gaps.events 메시지 그대로(Kafka 명세 v1.4 7장). 누구를 멘션하고 cc할지는 Flink가 정해서 보낸다.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings

from items.models import Kind
from items.presenters import closed_sentence, strip_prefix
from items.threads import first_note_id
from members.models import Project

KST = ZoneInfo(settings.QUIET_HOURS_TZ)


def parse_at(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


# ---- 조용한 시간 ----


def in_quiet_hours(now: datetime, start, end) -> bool:
    """start~end(한국 시간) 안이면 True. 22:00~08:00처럼 자정을 넘어도 된다.

    start == end면 조용한 시간이 없다.
    """
    if start == end:
        return False
    t = now.astimezone(KST).time()
    return start <= t < end if start < end else (t >= start or t < end)


def quiet_end_after(now: datetime, end) -> datetime:
    """now 다음에 오는 end 시각 (한국 시간 기준)."""
    local = now.astimezone(KST)
    candidate = local.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate


# ---- 문구 조각 ----


def mention(person: dict) -> str:
    if person.get("mm_username"):
        return f"@{person['mm_username']}"
    return person.get("name") or "알 수 없는 사람"


def mentions(people: list[dict]) -> str:
    return " ".join(mention(p) for p in people)


def link(label: str, url: str | None) -> str:
    return f"[{label}]({url})" if url else ""


def waited(changed_at: datetime, now: datetime) -> str:
    """기다린 시간. 1시간 미만은 분, 하루 미만은 시간, 그 이상은 일."""
    minutes = max(int((now - changed_at).total_seconds() // 60), 0)
    if minutes < 60:
        return f"{minutes}분째"
    if minutes < 24 * 60:
        return f"{minutes // 60}시간째"
    return f"{minutes // (24 * 60)}일째"


def clock(at: datetime, now: datetime) -> str:
    """바꾼 시각. 오늘이면 14:02, 다른 날이면 12/9 14:02 (한국 시간)."""
    local, today = at.astimezone(KST), now.astimezone(KST).date()
    return local.strftime("%H:%M") if local.date() == today else f"{local.month}/{local.day} {local:%H:%M}"


def project_url(item_key: str) -> str:
    """item_key 두 번째 칸이 project_id (change:{pid}:… · review:{pid}:…)."""
    parts = item_key.split(":")
    pid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    project = Project.objects.filter(pk=pid).first() if pid else None
    if project:
        return project.web_url.rstrip("/")
    return f"{settings.GITLAB_BASE_URL.rstrip('/')}/{settings.GITLAB_PROJECT_PATH}"


def mr_url(item: dict) -> str | None:
    mr_iid = (item.get("target") or {}).get("mr_iid")
    return f"{project_url(item['item_key'])}/-/merge_requests/{mr_iid}" if mr_iid is not None else None


def gitlab_url(item: dict) -> str | None:
    """Flink가 넣어준 target.url이 있으면 그걸, 없으면(MM 항목·재시작 복구 항목) 번호로 만든다."""
    target = item.get("target") or {}
    if target.get("url"):
        url = target["url"]
        # 코멘트 항목: Flink는 MR·이슈 주소를 준다. 그 코멘트로 바로 가게 #note_…를 붙인다
        if "#" not in url and (n := first_note_id(item.get("item_key") or "")):
            url = f"{url}#note_{n}"
        return url
    if target.get("mr_iid") is not None:
        return mr_url(item)
    if target.get("issue_iid") is not None:
        return f"{project_url(item['item_key'])}/-/issues/{target['issue_iid']}"
    return None


def ref(item: dict) -> str:
    """MR !7 / #12. MR이 있으면 MR 쪽."""
    target = item.get("target") or {}
    if target.get("mr_iid") is not None:
        return f"MR !{target['mr_iid']}"
    if target.get("issue_iid") is not None:
        return f"#{target['issue_iid']}"
    return item.get("title") or "항목"


def dashboard_url(item: dict) -> str | None:
    base, path = settings.FRONTEND_BASE_URL, item.get("dashboard_path")
    return f"{base.rstrip('/')}{path}" if base and path else None


def _join(*parts: str) -> str:
    return " ".join(p for p in parts if p)


# ---- 정체 알림 ----


BOT = "[FlowLab]"  # 봇 글은 모두 이걸로 시작한다. 정규화가 이 글을 다시 읽지 않게 (판정규칙 v2.1 6장)
PREFIX_LABEL = {"required": "필수", "question": "질문", "suggestion": "제안"}
QUOTE_MAX = 100  # 코멘트 인용 글자 수 (MM에서 2줄 안팎). 전문은 "코멘트로 가기"로 본다
_NATIVE_DAYS = {1: "하루째", 2: "이틀째", 3: "사흘째", 4: "나흘째"}
# 숫자를 읽었을 때 받침이 있는지 (영·일·삼·육·칠·팔·십·백·천)
_DIGIT_BATCHIM = {
    "0": True,
    "1": True,
    "2": False,
    "3": True,
    "4": False,
    "5": False,
    "6": True,
    "7": True,
    "8": True,
    "9": False,
}


def waited_text(changed_at: datetime, now: datetime) -> str:
    """알림 문장용 기다린 시간. 하루 이상은 하루째·이틀째·사흘째 (판정규칙 6장 예시)."""
    minutes = max(int((now - changed_at).total_seconds() // 60), 0)
    days = minutes // (24 * 60)
    return _NATIVE_DAYS.get(days, waited(changed_at, now)) if days else waited(changed_at, now)


def josa(word: str, with_batchim: str, without: str) -> str:
    """word 뒤에 붙는 조사 (이/가, 은/는). 한글·숫자로 끝나지 않으면 받침 없는 쪽."""
    last = word.rstrip()[-1:] if word else ""
    if "가" <= last <= "힣":
        has = (ord(last) - 0xAC00) % 28 != 0
    else:
        has = _DIGIT_BATCHIM.get(last, False)
    return f"{word}{with_batchim if has else without}"


def _comment_lines(item: dict, w: str, actor_name: str, where: str, how_to_close: str):
    """코멘트 정체: 첫 줄, 본문 인용 줄, 닫는 방법 줄."""
    tag = PREFIX_LABEL.get(item.get("subtype"), "")
    body = f"{actor_name}님이 {where}에 남긴 {f'[{tag}] ' if tag else ''}코멘트가 {w} 답을 기다리고 있어요."
    # 머리말은 첫 줄 [필수]로 이미 보여주고, 본문은 알림이 길어지지 않게 앞부분만
    quote = strip_prefix((item.get("summary") or [""])[0]).strip()
    if len(quote) > QUOTE_MAX:
        quote = quote[:QUOTE_MAX].rstrip() + "…"
    return body, ([f'"{quote}"'] if quote else []) + [how_to_close]


def gap_opened_text(msg: dict, now: datetime, cc_actor: bool = True) -> str:
    """정체 알림. 받는 사람(notify)을 멘션하고, 요청한 사람(cc)을 cc로 붙인다. 한 항목에 한 번만.

    kind별 문구는 판정규칙 v2.1 6장 예시. 코멘트는 본문을 인용하고 닫는 방법을 적는다.
    """
    item = msg["item"]
    to = mentions(msg.get("notify") or [])
    actor = (msg.get("cc") or [{}])[0]
    actor_name = actor.get("name") or "누군가"
    cc = f"cc {mentions(msg['cc'])}" if cc_actor and msg.get("cc") else ""
    w = waited_text(parse_at(item["changed_at"]), now)
    kind, where, url = item["kind"], ref(item), gitlab_url(item)
    title = item.get("title") or where
    summary = item.get("summary") or []
    is_issue = (item.get("target") or {}).get("mr_iid") is None
    extra: list[str] = []  # 첫 줄 아래에 붙는 줄

    if kind == Kind.REVIEW:
        body, label = f"{actor_name}님이 요청한 {where} 리뷰가 {w} 기다리고 있어요.", "MR 열기"
    elif kind == Kind.COMMENT:
        close = '고친 뒤 그 코멘트에 "해결했어요" 답글을 달면 닫혀요.'
        body, extra = _comment_lines(item, w, actor_name, where, close)
        label = "코멘트로 가기"
    elif kind == Kind.ISSUE_COMMENT:
        close = '답하고 그 코멘트에 "해결했어요" 답글을 달면 닫혀요.'
        body, extra = _comment_lines(item, w, actor_name, where, close)
        label = "이슈 열기"
    elif kind == Kind.MERGE:
        body, label = f"승인하신 {josa(title, '이', '가')} {w} 머지를 기다리고 있어요.", "MR 열기"
    elif kind == Kind.ISSUE:
        body, label = f"{actor_name}님이 맡긴 {josa(where, '이', '가')} {w} 열려 있어요.", "이슈 열기"
    # ---- 확장 kind (MVP에서 Flink가 안 만든다) ----
    elif kind == Kind.MM:
        body = f"{actor_name}님이 MM에서 부탁한 {where} 확인이 {w} 그대로예요."
        label = "이슈 열기" if is_issue else "MR 열기"
    elif kind == Kind.UNASSIGNED:
        body, label, cc = f"{where}에 {w} 담당자가 없어요.", "이슈 열기", ""
    elif kind == Kind.CHANGE:
        # summary[0]: "DB 변경 파일(…)인데 리뷰어가 없어요. 성현님을 리뷰어로 추가해 주세요" (Flink가 만든다)
        body = f"{where}: {summary[0]}." if summary else f"{where}에 리뷰어가 필요해요."
        label, cc, extra = "MR 열기", "", summary[1:]
    else:  # 모르는 kind는 제목만
        body, label = f"{josa(title, '이', '가')} {w} 그대로예요.", "열기"

    links = _join(link(label, url), link("대시보드", dashboard_url(item)))
    # 12/20: 한 줄에 몰아 쓰지 않고 줄을 나눈다 — 멘션·첫 줄 / (인용 / 닫는 방법) / cc / 링크
    return "\n".join(x for x in [_join(BOT, to, body), *extra, cc, links] if x)


# ---- 닫힘 알림 ----


def gap_closed_text(msg: dict, opened_notify: list[dict], cc_actor: bool = True) -> str:
    """닫힘 알림 (첫 줄 + cc 줄). 닫은 사람 말고 상대(알림 받은 사람 · 처리자)를 cc로 붙인다."""
    item, closed = msg["item"], msg["closed"]
    by = closed.get("by") or {}
    head = "해결" if closed["status"] == "resolved" else "관련 없음"
    sentence = closed_sentence(closed["status"], closed.get("method"), closed.get("signal"), by.get("name"))

    others, seen = [], {by.get("member_id")}
    for p in [*opened_notify, *(msg.get("cc") if cc_actor else [])]:
        if p.get("member_id") not in seen:
            seen.add(p.get("member_id"))
            others.append(p)
    cc = f"cc {mentions(others)}" if others else ""
    return "\n".join(x for x in [f"{BOT} {head}: {item.get('title') or '항목'} · {sentence}", cc] if x)


# ---- 아침 요약 (조용한 시간이 끝날 때) ----


def morning_summary_text(payloads: list[dict], resolved: int) -> str:
    """밤사이 보류된 정체 알림을 한 건으로. 받을 사람별 건수를 묶어 멘션한다 (F-08: 알아야 할 사람에게)."""
    counts: dict = {}
    for msg in payloads:
        for person in msg.get("notify") or []:
            key = person.get("member_id") or person.get("mm_username") or person.get("name")
            prev = counts.get(key, (person, 0))
            counts[key] = (prev[0], prev[1] + 1)
    people = sorted(counts.values(), key=lambda pn: -pn[1])  # 많이 받은 사람부터 (같으면 먼저 생긴 순)

    head = f"{BOT} 🌙 밤사이 생긴 정체 {len(payloads)}건이 대시보드에 있어요"
    if resolved:
        head += f" (해결된 {resolved}건은 생략)"
    base = settings.FRONTEND_BASE_URL.rstrip("/")
    who = " · ".join(f"{mention(p)} {n}건" for p, n in people)
    tail = link("대시보드 열기", base or None)
    return "\n".join([head, f"{who} → {tail}" if who and tail else who or tail])
