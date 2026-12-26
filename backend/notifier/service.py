"""gaps.events 한 줄을 받아 MM 팀 채널에 올리고 sent_notifications에 남긴다 (Kafka 명세 7장).

- message_id(gap_opened:{item_key} · gap_closed:{item_key})가 기본키라, 같은 메시지가 다시 와도 한 번만 보낸다
- 조용한 시간(기본 22:00~08:00, 한국 시간)에 온 알림은 held로 두었다가,
  끝나는 시각에 flush_held가 요약 1건으로 보낸다
- 정체 알림이 실제로 나간(sent) 항목만 닫힘 알림을 보낸다. 보류 중에 닫히면 둘 다 skipped
- 알림은 항목 프로젝트의 채널 웹훅에 올린다 (v0.4, notifier/mm.py). 아침 요약도 프로젝트마다 따로
- 알림 설정(켜고 끄기·cc·조용한 시간)도 항목 프로젝트의 것을 쓴다 (12/22, 그 전엔 모든 프로젝트 공통)
"""

import logging
from datetime import datetime

from django.db import transaction

from config.exceptions import MMPostFailed
from items.models import Item
from items.presenters import CLOSED
from members.models import NotificationSettings

from . import messages
from .mm import post_to_mm, project_id_of, webhook_url_for
from .models import NotificationStatus as S
from .models import NotificationType as T
from .models import SentNotification

logger = logging.getLogger(__name__)


def _item_for(msg: dict) -> Item | None:
    item = msg["item"]
    found = Item.objects.filter(pk=item["id"]).first() if item.get("id") else None
    return found or Item.objects.filter(item_key=item["item_key"]).first()


def _opened_id(item_key: str) -> str:
    return f"{T.GAP_OPENED}:{item_key}"


def render(row: SentNotification, now: datetime, cfg: NotificationSettings) -> str:
    msg = row.payload
    if row.type == T.GAP_OPENED:
        return messages.gap_opened_text(msg, now, cfg.cc_actor)
    opened = SentNotification.objects.filter(message_id=_opened_id(row.item_key)).first()
    notify = (opened.payload or {}).get("notify", []) if opened else []
    return messages.gap_closed_text(msg, notify, cfg.cc_actor)


def _cfg(item_key: str | None) -> NotificationSettings:
    return NotificationSettings.for_project(project_id_of(item_key))


def send(row: SentNotification, now: datetime, cfg: NotificationSettings) -> bool:
    """MM에 올리고 결과를 행에 적는다. 성공하면 True."""
    text = render(row, now, cfg)
    try:
        post_to_mm(text, webhook_url_for(project_id_of(row.item_key)))
    except MMPostFailed as e:
        logger.warning("MM 알림 실패 %s: %s\n%s", row.message_id, e, text)
        row.status, row.sent_at = S.FAILED, None
        row.save(update_fields=["status", "sent_at"])
        return False
    logger.info("MM 알림 보냄 %s", row.message_id)
    row.status, row.sent_at = S.SENT, now
    row.save(update_fields=["status", "sent_at"])
    return True


def _hold_or_send(row: SentNotification, now: datetime, cfg: NotificationSettings) -> None:
    if messages.in_quiet_hours(now, cfg.quiet_start, cfg.quiet_end):
        row.status, row.hold_until = S.HELD, messages.quiet_end_after(now, cfg.quiet_end)
        row.save(update_fields=["status", "hold_until"])
        logger.info("조용한 시간이라 보류 %s → %s", row.message_id, row.hold_until)
        return
    send(row, now, cfg)


def handle(msg: dict, now: datetime) -> SentNotification | None:
    """gaps.events 메시지 하나. 이미 받은 message_id면 아무것도 안 하고 None."""
    if msg.get("type") not in T.values:
        logger.warning("모르는 type이라 건너뜀: %s", msg.get("type"))
        return None
    key = msg["item"]["item_key"]
    cfg = _cfg(key)

    with transaction.atomic():
        row, created = SentNotification.objects.get_or_create(
            message_id=msg["message_id"],
            defaults={
                "item": _item_for(msg),
                "item_key": key,
                "type": msg["type"],
                "status": S.SKIPPED,  # 아래에서 정한다. 보내기 전에 죽으면 다시 받아도 보내지 않는다
                "payload": msg,
            },
        )
        if not created:
            return None

        if row.type == T.GAP_OPENED:
            item = row.item
            if not cfg.gap_alert_enabled:
                return row  # 꺼져 있던 동안의 정체는 나중에 켜도 보내지 않는다 (대시보드에만)
            if item and item.status in CLOSED:
                return row  # 이미 닫힌 항목 (리플레이·밀린 메시지). 아무도 보기 전에 닫혔다
        else:
            opened = SentNotification.objects.select_for_update().filter(message_id=_opened_id(key)).first()
            if opened is None or opened.status != S.SENT:
                if opened and opened.status in (S.HELD, S.FAILED):
                    opened.status = S.SKIPPED  # 보류·실패 중에 닫힘 → 아무도 못 봤으니 둘 다 안 보낸다
                    opened.save(update_fields=["status"])
                return row
            if not cfg.close_alert_enabled:
                return row

    _hold_or_send(row, now, cfg)
    return row


def _mark(rows: list[SentNotification], status: str, sent_at: datetime | None = None) -> None:
    for row in rows:
        row.status, row.sent_at = status, sent_at
        row.save(update_fields=["status", "sent_at"])


def flush_held(now: datetime) -> int:
    """조용한 시간이 끝나면 밤사이 보류된 정체 알림을 요약 1건으로 보낸다. 요약에 넣은 정체 수.

    - 그 시점에 그 프로젝트의 정체 알림이 꺼져 있으면 그 프로젝트 것은 보내지 않는다 (꺼 둔 동안의 정체는 대시보드에만)
    - 아직 열린 항목만 센다. 밤사이 닫힌 항목은 "해결된 N건은 생략"으로만 적는다
    - 요약에 넣은 알림 행은 sent → 나중에 그 항목이 닫히면 닫힘 알림이 정상으로 나간다
    - 밤사이 보류된 닫힘 알림은 보내지 않는다 (저녁 정체가 밤에 닫힌 경우. 대시보드에 반영돼 있음)
    """
    due = list(SentNotification.objects.filter(status=S.HELD, hold_until__lte=now).order_by("created_at"))
    if not due:
        return 0
    _mark([r for r in due if r.type == T.GAP_CLOSED], S.SKIPPED)
    alerts_on: dict[int | None, bool] = {}  # 프로젝트마다 한 번만 읽는다
    opened = []
    for r in (r for r in due if r.type == T.GAP_OPENED):
        pid = project_id_of(r.item_key)
        if pid not in alerts_on:
            alerts_on[pid] = NotificationSettings.for_project(pid).gap_alert_enabled
        if alerts_on[pid]:
            opened.append(r)
        else:
            _mark([r], S.SKIPPED)
    if not opened:
        return 0

    still_open, closed_overnight = [], []
    for r in opened:
        item = r.item or Item.objects.filter(item_key=r.item_key).first()
        (closed_overnight if item and item.status in CLOSED else still_open).append(r)
    _mark(closed_overnight, S.SKIPPED)
    if not still_open:
        return 0

    # 프로젝트마다 그 채널에 요약 1건 (v0.4)
    by_project: dict[int | None, list[SentNotification]] = {}
    for r in still_open:
        by_project.setdefault(project_id_of(r.item_key), []).append(r)
    # 밤사이 gap_closed가 와서 이미 skipped된 정체 알림까지 같은 아침 묶음이면 "해결된 N건"에 센다
    resolved_rows = SentNotification.objects.filter(
        type=T.GAP_OPENED, status=S.SKIPPED, hold_until__in={r.hold_until for r in due}
    ).values_list("item_key", flat=True)
    resolved_by: dict[int | None, int] = {}
    for key in resolved_rows:
        pid = project_id_of(key)
        resolved_by[pid] = resolved_by.get(pid, 0) + 1

    total = 0
    for pid, rows in by_project.items():
        resolved = resolved_by.get(pid, 0)
        text = messages.morning_summary_text([r.payload for r in rows], resolved)
        try:
            post_to_mm(text, webhook_url_for(pid))
        except MMPostFailed as e:
            # 실패하면 각 행이 failed로 남고, retry_notifications가 한 건씩 보낸다
            logger.warning("아침 요약 실패 (프로젝트 %s): %s\n%s", pid, e, text)
            _mark(rows, S.FAILED)
            continue
        logger.info("아침 요약 보냄 (프로젝트 %s): 정체 %d건 (해결 %d건 생략)", pid, len(rows), resolved)
        _mark(rows, S.SENT, now)
        total += len(rows)
    return total


def retry_failed(now: datetime) -> tuple[int, int]:
    """실패한 알림을 다시 보낸다. (보낸 수, 건너뛴 수). 이미 닫힌 항목의 정체 알림은 건너뛴다."""
    sent = skipped = 0
    for row in SentNotification.objects.filter(status=S.FAILED).order_by("created_at"):
        closed_later = (
            row.type == T.GAP_OPENED
            and SentNotification.objects.filter(message_id=f"{T.GAP_CLOSED}:{row.item_key}").exists()
        )
        if closed_later or row.payload is None:
            row.status = S.SKIPPED
            row.save(update_fields=["status"])
            skipped += 1
            continue
        sent += send(row, now, _cfg(row.item_key))
    return sent, skipped
