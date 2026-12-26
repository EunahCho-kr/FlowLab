"""가짜 항목 넣기 · 지우기. 화면·API 개발과 발표 예시용 (판정규칙 v2.1, MVP 항목 5가지).

    python manage.py load_fixtures          # 있으면 지우고 다시 넣는다 (시각은 지금 기준)
    python manage.py load_fixtures --clear  # 지우기만

- load_config를 먼저 돌려야 한다 (팀원 성현·은아, 프로젝트)
- item_key는 Flink(gap_logic) 규칙 그대로 만든다 (Kafka 명세 v1.4 6장 표)
- 코멘트 항목은 상세 화면의 스레드가 보이도록 events에 note_created도 넣는다 (Flink가 쌓는 모양 그대로)
- 진짜 데이터와 안 겹치게 MR·이슈 번호는 900번대, 스레드 id는 fix로, note id는 99000으로 시작한다.
  --clear는 아래 FIXTURES(와 예전 가짜 항목)의 item_key · note dedup_key만 지우므로
  Flink가 쓴 진짜 데이터는 건드리지 않는다
"""

import uuid
from datetime import timedelta

from django.conf import settings
from django.core.management import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from items.models import Event, Item, ItemAction, ItemRecipient
from members.models import DetectionSettings, Member, Project
from notifier.models import SentNotification

SUNGHYUN = "tjdgus1947"  # frontend, data
EUNAH = "dmsdk702"  # backend

# fmt: off
# 시각은 분 단위 (지금 기준 몇 분 전). due는 detection_settings의 {kind}_wait_minutes로 계산
# (issue_comment는 comment 칸)
# recipients: (gitlab_username, reason)
# notes: 코멘트 스레드 (note_id, 쓴 사람, 본문, 몇 분 전). 첫 줄이 스레드 시작
FIXTURES = [
    # ---- 열린 항목 ----
    {   # 리뷰 요청: 은아 → 성현(리뷰어), 정체
        "key": "review:{pid}:901:{sunghyun}", "kind": "review", "subtype": "request", "status": "gap",
        "title": "MR !901 항목 조회 API",
        "summary": [], "actor": EUNAH, "recipients": [(SUNGHYUN, "reviewer")],
        "mr": 901, "branch": "911-item-api", "ago": 1500, "notified": True,
    },
    {   # MR 코멘트: 성현의 [질문] → 은아(MR 작성자), 대기
        "key": "comment:{pid}:902:fixd1", "kind": "comment", "subtype": "question", "status": "waiting",
        "title": "MR !902 알림 서비스",
        "summary": ["조용한 시간에 gap_closed가 오면 어떻게 돼요?"],
        "actor": SUNGHYUN, "recipients": [(EUNAH, "author")],
        "mr": 902, "branch": "912-notifier", "ago": 60,
        "notes": [(99000001, SUNGHYUN, "[질문] 조용한 시간에 gap_closed가 오면 어떻게 돼요?", 60)],
    },
    {   # 머지 대기: 성현 MR을 은아가 승인 → 은아가 받은 것, 성현이 보낸 것
        "key": "merge:{pid}:903", "kind": "merge", "subtype": None, "status": "waiting",
        "title": "MR !903 대시보드 나의 현황",
        "summary": [], "actor": SUNGHYUN, "recipients": [(EUNAH, "reviewer")],
        "mr": 903, "branch": "919-dashboard-my-items", "ago": 90,
    },
    {   # 같은 MR !903에 은아가 남긴 [제안] → 성현(MR 작성자). 상세의 "이 MR의 코멘트 현황"용
        "key": "comment:{pid}:903:fixd4", "kind": "comment", "subtype": "suggestion", "status": "waiting",
        "title": "MR !903 대시보드 나의 현황",
        "summary": ["카드 날짜를 상대 시간(3시간 전)으로 보여 주면 좋겠어요."], "actor": EUNAH,
        "recipients": [(SUNGHYUN, "author")], "mr": 903, "branch": "919-dashboard-my-items", "ago": 100,
        "notes": [(99000004, EUNAH, "[제안] 카드 날짜를 상대 시간(3시간 전)으로 보여 주면 좋겠어요.", 100)],
    },
    {   # 이슈 처리: 은아가 성현을 담당자로, 정체
        "key": "issue:{pid}:911", "kind": "issue", "subtype": None, "status": "gap",
        "title": "#911 배포 스크립트 정리",
        "summary": [], "actor": EUNAH, "recipients": [(SUNGHYUN, "assignee")],
        "mr": None, "branch": None, "ago": 4500, "notified": True,
    },
    {   # 이슈 코멘트: 이슈 작성자 은아의 [필수] → 담당자 성현, 대기 (답글은 달렸지만 "해결했어요"가 아님)
        "key": "issue_comment:{pid}:915:fixd3", "kind": "issue_comment", "subtype": "required",
        "status": "waiting",
        "title": "#915 배포 자동화",
        "summary": ["배포 스크립트에 롤백 단계도 넣어 주세요."],
        "actor": EUNAH, "recipients": [(SUNGHYUN, "assignee")],
        "mr": None, "branch": None, "ago": 240,
        "notes": [(99000003, EUNAH, "[필수] 배포 스크립트에 롤백 단계도 넣어 주세요.", 240),
                  (99000005, SUNGHYUN, "롤백은 이전 이미지 태그로 되돌리는 방식이면 될까요?", 200)],
    },
    # ---- 최근 닫힌 항목 (24시간 안) ----
    {   # 은아가 승인해서 닫힘
        "key": "review:{pid}:905:{eunah}", "kind": "review", "subtype": "request", "status": "resolved",
        "title": "MR !905 감지 본체 2단계",
        "summary": [], "actor": SUNGHYUN, "recipients": [(EUNAH, "reviewer")],
        "mr": 905, "branch": "907-detector", "ago": 200,
        "closed_ago": 50, "method": "auto", "signal": "mr_approved", "by": EUNAH,
    },
    {   # 은아가 "해결했어요"를 달아서 닫힘
        "key": "comment:{pid}:906:fixd2", "kind": "comment", "subtype": "required", "status": "resolved",
        "title": "MR !906 로그인 토큰",
        "summary": ["토큰 만료 처리가 없어요."], "actor": SUNGHYUN, "recipients": [(EUNAH, "author")],
        "mr": 906, "branch": "908-auth", "ago": 500,
        "closed_ago": 300, "method": "auto", "signal": "resolved_reply", "by": EUNAH,
        "notes": [(99000002, SUNGHYUN, "[필수] 토큰 만료 처리가 없어요.", 500),
                  (99000006, EUNAH, "만료되면 로그인 화면으로 보내게 고쳤어요. 해결했어요", 300)],
    },
    {   # 담당자에서 빠져서 닫힘
        "key": "issue:{pid}:914", "kind": "issue", "subtype": None, "status": "dismissed",
        "title": "#914 회의록 정리",
        "summary": [], "actor": EUNAH, "recipients": [(SUNGHYUN, "assignee")],
        "mr": None, "branch": None, "ago": 400,
        "closed_ago": 120, "method": "auto", "signal": "unassigned", "by": None, "dismissed": True,
    },
    # ---- 오래전에 닫힌 항목 (recently_closed에 안 나와야 함) ----
    {
        "key": "merge:{pid}:907", "kind": "merge", "subtype": None, "status": "resolved",
        "title": "MR !907 Kafka 토픽 설정",
        "summary": [], "actor": EUNAH, "recipients": [(SUNGHYUN, "reviewer")],
        "mr": 907, "branch": "905-kafka-topics", "ago": 3000,
        "closed_ago": 2900, "method": "auto", "signal": "mr_merged", "by": SUNGHYUN,
    },
]

# 예전 가짜 항목 키 (v0.1 · v0.2 확장 kind). --clear와 다시 넣기 때 같이 지운다
LEGACY_KEYS = [
    "change:{pid}:1:fa4e" + f"{1:036x}", "change:{pid}:2:fa4e" + f"{2:036x}", "change:{pid}:4:fa4e" + f"{3:036x}",
    "review:{pid}:901:{sunghyun}:assign", "review:{pid}:902:{sunghyun}:note990001", "person:{pid}:fa4e" + f"{4:036x}",
    "review:{pid}:905:{eunah}:assign", "change:{pid}:3:fa4e" + f"{5:036x}", "change:{pid}:5:fa4e" + f"{6:036x}",
    "mm:{pid}:fixpost1:is912", "unassigned:{pid}:913", "change:{pid}:904:2",
]
# pipeline/normalizer/normalize.py의 EVENT_NS. event_id = uuid5(이 값, dedup_key)
EVENT_NS = uuid.UUID("6b1d6f0e-3c1a-4f4e-9a65-2b7c1d0e5a10")
# fmt: on


def note_keys() -> list[str]:
    return [f"gitlab:note:{n[0]}" for f in FIXTURES for n in f.get("notes", [])]


class Command(BaseCommand):
    help = "개발용 가짜 항목을 넣는다 (--clear: 지우기만)"

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="가짜 항목을 지우기만 한다")

    def handle(self, *args, **opts):
        project = Project.objects.filter(pk=settings.GITLAB_PROJECT_ID).first()
        if project is None:
            raise CommandError("프로젝트가 없어요. GITLAB_PROJECT_ID를 넣고 load_config를 먼저 돌려 주세요.")
        members = {m.gitlab_username: m for m in Member.objects.filter(gitlab_username__in=[SUNGHYUN, EUNAH])}
        if len(members) < 2:
            raise CommandError(f"팀원 {SUNGHYUN}, {EUNAH}가 없어요. load_config를 먼저 돌려 주세요.")

        fmt = {"pid": project.pk, "sunghyun": members[SUNGHYUN].pk, "eunah": members[EUNAH].pk}
        keys = [f["key"].format(**fmt) for f in FIXTURES]

        with transaction.atomic():
            deleted = self._clear(keys + [k.format(**fmt) for k in LEGACY_KEYS])
            self.stdout.write(f"가짜 항목 {deleted}개 지움")
            if opts["clear"]:
                return
            for f, key in zip(FIXTURES, keys, strict=True):
                self._create(f, key, project, members)
        self.stdout.write(self.style.SUCCESS(f"가짜 항목 {len(FIXTURES)}개 넣음"))
        for item in Item.objects.filter(item_key__in=keys).order_by("id"):
            self.stdout.write(f"  {item.id:>4}  {item.status:<9} {item.kind:<10} {item.title}")

    def _clear(self, keys) -> int:
        items = Item.objects.filter(item_key__in=keys)
        Event.objects.filter(dedup_key__in=note_keys()).delete()
        ItemAction.objects.filter(item__in=items).delete()  # 예전 버튼 기록. item_actions → items는 PROTECT
        SentNotification.objects.filter(item_key__in=keys).delete()
        n = items.count()
        items.delete()  # recipients는 CASCADE
        return n

    def _create(self, f, key, project, members):
        now = timezone.now().replace(microsecond=0)
        wait_kind = "comment" if f["kind"] == "issue_comment" else f["kind"]
        wait_min = getattr(DetectionSettings.load(), f"{wait_kind}_wait_minutes")
        changed_at = now - timedelta(minutes=f["ago"])
        due_at = changed_at + timedelta(minutes=wait_min)
        resolved_at = now - timedelta(minutes=f["closed_ago"]) if "closed_ago" in f else None
        # 닫히기 전에 due가 지났으면 정체였던 항목이다
        was_gap = f["status"] == "gap" or (resolved_at is not None and due_at < resolved_at)
        gap_at = due_at if was_gap else None

        item = Item.objects.create(
            item_key=key,
            project=project,
            kind=f["kind"],
            subtype=f["subtype"],
            status=f["status"],
            title=f["title"],
            summary=f["summary"],
            actor_member=members[f["actor"]],
            target_mr_iid=f["mr"],
            target_branch=f["branch"],
            files=f.get("files", []),
            changed_at=changed_at,
            due_at=due_at,
            gap_at=gap_at,
            resolved_at=resolved_at,
            resolution_method=f.get("method"),
            resolution_signal=f.get("signal"),
            resolved_by_member=members[f["by"]] if f.get("by") else None,
        )
        for username, reason in f["recipients"]:
            ItemRecipient.objects.create(
                item=item,
                member=members[username],
                reason=reason,
                dismissed_at=item.resolved_at if f.get("dismissed") else None,
            )
        for note_id, username, body, ago in f.get("notes", []):
            self._note(f, key, project, members[username], note_id, body, now - timedelta(minutes=ago))
        if f.get("notified"):
            SentNotification.objects.create(
                message_id=f"gap_opened:{key}",
                item=item,
                item_key=key,
                type="gap_opened",
                status="sent",
                sent_at=gap_at,
            )

    def _note(self, f, key, project, actor, note_id, body, at):
        """정규화가 만드는 note_created 모양 (Kafka 명세 v1.4 4장, body·position 포함). 첫 note만 스레드 시작."""
        first = note_id == f["notes"][0][0]
        is_issue = f["kind"] == "issue_comment"
        dedup = f"gitlab:note:{note_id}"
        Event.objects.create(
            event_id=uuid.uuid5(EVENT_NS, dedup),
            dedup_key=dedup,
            schema_version=1,
            source="gitlab",
            event_type="note_created",
            project=project,
            actor_member=actor,
            branch=f["branch"],
            mr_iid=f["mr"],
            issue_iid=int(key.split(":")[2]) if is_issue else None,
            data={
                "noteable_type": "Issue" if is_issue else "MergeRequest",
                "noteable_iid": int(key.split(":")[2]),
                "body_preview": body[:200],
                "body": body[:2000],
                "position": None,
                "discussion_id": key.split(":", 3)[3],
                "note_type": None if first else "DiscussionNote",
                "system": False,
                "prefix": f["subtype"] if first else None,
                "resolved_mark": "해결했어요" in body,
            },
            occurred_at=at,
            received_at=at,
        )
