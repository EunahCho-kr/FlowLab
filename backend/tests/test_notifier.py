import datetime as dt
from unittest import mock
from zoneinfo import ZoneInfo

import pytest

from config.exceptions import MMPostFailed
from items.models import Item
from members.models import NotificationSettings, Project
from notifier import messages, service
from notifier.models import SentNotification

KST = ZoneInfo("Asia/Seoul")
PID = 1515083
# item_key는 Kafka 명세 v1.4 6장 형식
KEY = f"review:{PID}:7:1"
CHANGE_KEY = f"change:{PID}:8:2"
LAB = "https://lab.ssafy.com/tjdgus1947/final-pjt"
TITLE = "MR !7 로그인 API 연결"

SUNGHYUN = {"member_id": 1, "name": "성현", "mm_username": "tjdgus1947"}
EUNAH = {"member_id": 2, "name": "은아", "mm_username": "dmsdk702"}
CHULSOO = {"member_id": 3, "name": "철수", "mm_username": None}


def kst(h, m=0, day=10):
    return dt.datetime(2026, 12, day, h, m, tzinfo=KST)


def utc_iso(at):
    return at.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def opened(
    key=KEY,
    *,
    kind="review",
    subtype="request",
    changed=None,
    notify=(SUNGHYUN,),
    cc=(EUNAH,),
    target=None,
    item_id=None,
    title=TITLE,
    summary=(),
):
    changed = changed or kst(14, 2)
    return {
        "schema_version": 1,
        "message_id": f"gap_opened:{key}",
        "type": "gap_opened",
        "occurred_at": utc_iso(changed + dt.timedelta(hours=24)),
        "item": {
            "id": item_id,
            "item_key": key,
            "kind": kind,
            "subtype": subtype,
            "title": title,
            "summary": list(summary),
            "target": target or {"mr_iid": 7, "issue_iid": 12, "branch": "12-로그인-API",
                                 "url": f"{LAB}/-/merge_requests/7"},
            "changed_at": utc_iso(changed),
            "dashboard_path": f"/items/{item_id}" if item_id else None,
        },
        "notify": list(notify),
        "cc": list(cc),
        "closed": None,
    }


def closed(key=KEY, *, status="resolved", method="auto", signal="mr_approved", by=SUNGHYUN, cc=(EUNAH,)):
    msg = opened(key, notify=(), cc=cc)
    msg.update(
        message_id=f"gap_closed:{key}",
        type="gap_closed",
        closed={"status": status, "method": method, "signal": signal, "by": by},
    )
    return msg


@pytest.fixture
def mm():
    with mock.patch("notifier.service.post_to_mm") as m:
        yield m


@pytest.fixture
def project(db):
    return Project.objects.create(
        pk=PID, path="tjdgus1947/final-pjt", web_url="https://lab.ssafy.com/tjdgus1947/final-pjt"
    )


DAY = kst(15)  # 조용한 시간 아님
NIGHT = kst(23)


def row(message_id):
    return SentNotification.objects.get(message_id=message_id)


# ---- 조용한 시간 계산 ----


@pytest.mark.parametrize(
    ("now", "quiet"),
    [(kst(21, 59), False), (kst(22), True), (kst(3), True), (kst(7, 59), True), (kst(8), False)],
)
def test_quiet_hours_cross_midnight(now, quiet):
    assert messages.in_quiet_hours(now, dt.time(22), dt.time(8)) is quiet


def test_quiet_hours_same_start_end_means_none():
    assert messages.in_quiet_hours(kst(3), dt.time(8), dt.time(8)) is False


def test_quiet_end_is_next_morning():
    assert messages.quiet_end_after(kst(23), dt.time(8)) == kst(8, day=11)
    assert messages.quiet_end_after(kst(3), dt.time(8)) == kst(8)


# ---- 문구 (판정규칙 v2.1 6장): 봇 글은 모두 [FlowLab]로 시작 ----


@pytest.mark.django_db
def test_review_text(settings):
    settings.FRONTEND_BASE_URL = "http://localhost:5173/"
    text = messages.gap_opened_text(opened(item_id=12, changed=kst(10)), kst(14, 30))
    assert text == (
        "[FlowLab] @tjdgus1947 은아님이 요청한 MR !7 리뷰가 4시간째 기다리고 있어요.\n"
        "cc @dmsdk702\n"
        f"[MR 열기]({LAB}/-/merge_requests/7) [대시보드](http://localhost:5173/items/12)"
    )


@pytest.mark.django_db
def test_text_without_frontend_url_or_cc(settings):
    settings.FRONTEND_BASE_URL = ""
    text = messages.gap_opened_text(opened(changed=kst(14, 2)), kst(15, day=11), cc_actor=False)
    assert text == f"[FlowLab] @tjdgus1947 은아님이 요청한 MR !7 리뷰가 하루째 기다리고 있어요.\n[MR 열기]({LAB}/-/merge_requests/7)"


@pytest.mark.django_db
def test_comment_text_quotes_body_and_says_how_to_close(project):
    comment = opened(f"comment:{PID}:7:d1", kind="comment", subtype="required", changed=kst(10),
                     notify=(EUNAH,), cc=(SUNGHYUN,), summary=("빈 목록일 때 안내 문구를 넣어 주세요.",),
                     target={"mr_iid": 7, "issue_iid": 12, "branch": "12-로그인-API",
                             "url": f"{LAB}/-/merge_requests/7#note_5521"})
    assert messages.gap_opened_text(comment, kst(10, 40)) == (
        "[FlowLab] @dmsdk702 성현님이 MR !7에 남긴 [필수] 코멘트가 40분째 답을 기다리고 있어요.\n"
        '"빈 목록일 때 안내 문구를 넣어 주세요."\n'
        '고친 뒤 그 코멘트에 "해결했어요" 답글을 달면 닫혀요.\n'
        "cc @tjdgus1947\n"
        f"[코멘트로 가기]({LAB}/-/merge_requests/7#note_5521)"
    )


@pytest.mark.django_db
def test_comment_alert_links_to_the_note_and_shortens_quote(project):
    """Flink는 MR 주소만 준다. events의 첫 코멘트로 #note_…를 붙이고, 긴 본문은 100자에서 자른다 (12/20)."""
    import uuid

    from items.models import Event

    Event.objects.create(event_id=uuid.uuid4(), dedup_key="gitlab:note:5521", schema_version=1, source="gitlab",
                         event_type="note_created", project=project, data={"discussion_id": "d1"},
                         occurred_at=kst(10), received_at=kst(10))
    long = "[필수] " + "가" * 130
    msg = opened(f"comment:{PID}:7:d1", kind="comment", subtype="required", changed=kst(10), notify=(EUNAH,),
                 cc=(SUNGHYUN,), summary=(long,))
    lines = messages.gap_opened_text(msg, kst(10, 40)).split("\n")
    assert lines[1] == '"' + "가" * 100 + '…"'
    assert lines[-1] == f"[코멘트로 가기]({LAB}/-/merge_requests/7#note_5521)"


ISSUE_TARGET = {"mr_iid": None, "issue_iid": 12, "branch": None, "url": None}


@pytest.mark.django_db
def test_issue_and_issue_comment_texts(project):
    issue = opened(f"issue:{PID}:12", kind="issue", subtype=None, notify=(EUNAH,), cc=(SUNGHYUN,), target=ISSUE_TARGET)
    assert messages.gap_opened_text(issue, kst(14, 2, day=13)) == (
        f"[FlowLab] @dmsdk702 성현님이 맡긴 #12가 사흘째 열려 있어요.\ncc @tjdgus1947\n[이슈 열기]({LAB}/-/issues/12)"
    )
    ic = opened(f"issue_comment:{PID}:16:d9", kind="issue_comment", subtype="question", notify=(SUNGHYUN,),
                cc=(EUNAH,), target={**ISSUE_TARGET, "issue_iid": 16}, summary=("배포는 언제 하나요?",))
    assert messages.gap_opened_text(ic, kst(14, 2, day=11)) == (
        "[FlowLab] @tjdgus1947 은아님이 #16에 남긴 [질문] 코멘트가 하루째 답을 기다리고 있어요.\n"
        '"배포는 언제 하나요?"\n'
        '답하고 그 코멘트에 "해결했어요" 답글을 달면 닫혀요.\n'
        f"cc @dmsdk702\n[이슈 열기]({LAB}/-/issues/16)"
    )


@pytest.mark.django_db
def test_merge_text_mentions_approvers_and_cc_author(project):
    merge = opened(f"merge:{PID}:8", kind="merge", subtype=None, notify=(EUNAH,), cc=(SUNGHYUN,),
                   title="MR !8 로그인 화면",
                   target={"mr_iid": 8, "issue_iid": None, "branch": "x", "url": f"{LAB}/-/merge_requests/8"})
    assert messages.gap_opened_text(merge, kst(14, 2, day=11)) == (
        f"[FlowLab] @dmsdk702 승인하신 MR !8 로그인 화면이 하루째 머지를 기다리고 있어요.\n"
        f"cc @tjdgus1947\n[MR 열기]({LAB}/-/merge_requests/8)"
    )


def test_josa_and_waited_text():
    assert messages.josa("MR !8 로그인 화면", "이", "가") == "MR !8 로그인 화면이"
    assert messages.josa("#12", "이", "가") == "#12가"
    assert messages.josa("#13", "이", "가") == "#13이"
    assert [messages.waited_text(kst(10), kst(10, day=d)) for d in (11, 12, 13, 14, 15)] == [
        "하루째", "이틀째", "사흘째", "나흘째", "5일째"]


@pytest.mark.django_db
def test_extension_kind_texts_still_start_with_bot_prefix(project):
    """확장 kind는 MVP에서 Flink가 안 만들지만, 오더라도 [FlowLab]로 시작한다."""
    mm_ = opened(f"mm:{PID}:p1:is12", kind="mm", subtype=None, notify=(EUNAH,), cc=(SUNGHYUN,), target=ISSUE_TARGET)
    change = opened(
        CHANGE_KEY, kind="change", subtype="db_migration", notify=(EUNAH,), cc=(),
        target={"mr_iid": 8, "issue_iid": None, "branch": "x", "url": f"{LAB}/-/merge_requests/8"},
        summary=("DB 변경 파일(a/migrations/0001.py)인데 리뷰어가 없어요. 성현님을 리뷰어로 추가해 주세요",
                 "pull 후 migrate 필요"),
    )
    for msg in (mm_, change, opened(f"unassigned:{PID}:14", kind="unassigned", subtype=None, target=ISSUE_TARGET)):
        assert messages.gap_opened_text(msg, kst(16, 2)).startswith("[FlowLab] ")
    assert messages.gap_opened_text(change, kst(16, 2)) == (
        "[FlowLab] @dmsdk702 MR !8: DB 변경 파일(a/migrations/0001.py)인데 리뷰어가 없어요. 성현님을 리뷰어로 추가해 주세요.\n"
        f"pull 후 migrate 필요\n[MR 열기]({LAB}/-/merge_requests/8)"
    )


def test_mention_falls_back_to_name():
    assert messages.mentions([SUNGHYUN, CHULSOO]) == "@tjdgus1947 철수"


# ---- 처리 ----


@pytest.mark.django_db
def test_gap_opened_sends_once(mm):
    service.handle(opened(), DAY)
    assert service.handle(opened(), DAY) is None  # 같은 message_id → 다시 안 보냄
    assert mm.call_count == 1
    r = row(f"gap_opened:{KEY}")
    assert (r.status, r.sent_at, r.type) == ("sent", DAY, "gap_opened")


def key(n):
    return f"review:{PID}:{70 + n}:1"


MORNING = kst(8, day=11)


@pytest.mark.django_db
def test_night_alerts_become_one_morning_summary(mm, settings):
    """밤사이 정체 3건 → 아침 8시에 요약 1건. 받을 사람별 건수로 묶어 멘션한다."""
    settings.FRONTEND_BASE_URL = "http://localhost:5173/"
    service.handle(opened(key(1), notify=(CHULSOO,)), NIGHT)
    service.handle(opened(key(2), notify=(SUNGHYUN,)), kst(1, day=11))
    service.handle(opened(key(3), notify=(SUNGHYUN, CHULSOO)), kst(3, day=11))
    assert {r.status for r in SentNotification.objects.all()} == {"held"}
    assert row(f"gap_opened:{key(1)}").hold_until == MORNING
    mm.assert_not_called()

    assert service.flush_held(kst(7, 59, day=11)) == 0
    assert service.flush_held(MORNING) == 3
    assert mm.call_count == 1
    assert mm.call_args.args[0] == (
        "[FlowLab] 🌙 밤사이 생긴 정체 3건이 대시보드에 있어요\n"
        "철수 2건 · @tjdgus1947 2건 → [대시보드 열기](http://localhost:5173)"
    )
    # 요약에 넣은 행은 sent → 나중에 닫히면 닫힘 알림이 나간다
    assert {r.status for r in SentNotification.objects.all()} == {"sent"}
    assert service.flush_held(kst(8, 1, day=11)) == 0  # 두 번 보내지 않음

    service.handle(closed(key(2)), kst(10, day=11))
    assert mm.call_count == 2 and mm.call_args.args[0].startswith("[FlowLab] 해결:")


@pytest.mark.django_db
def test_items_closed_overnight_are_left_out_of_summary(mm, project, eunah):
    """밤사이 닫힌 항목은 요약 건수에서 빠지고 "해결된 N건은 생략"으로만 적는다."""
    for n in (1, 2, 3, 4):
        service.handle(opened(key(n)), NIGHT)
    service.handle(closed(key(1)), kst(2, day=11))  # gap_closed가 밤에 옴
    Item.objects.create(  # gap_closed는 아직 안 왔지만 DB에서는 이미 닫힘
        item_key=key(2),
        project=project,
        kind="review",
        status="dismissed",
        title="t",
        actor_member=eunah,
        changed_at=DAY,
        due_at=DAY,
    )

    assert service.flush_held(MORNING) == 2
    assert (
        mm.call_args.args[0]
        == "[FlowLab] 🌙 밤사이 생긴 정체 2건이 대시보드에 있어요 (해결된 2건은 생략)\n@tjdgus1947 2건"
    )
    statuses = {n: row(f"gap_opened:{key(n)}").status for n in (1, 2, 3, 4)}
    assert statuses == {1: "skipped", 2: "skipped", 3: "sent", 4: "sent"}
    assert row(f"gap_closed:{key(1)}").status == "skipped"


@pytest.mark.django_db
def test_alerts_turned_off_overnight_send_nothing_in_the_morning(mm, project):
    service.handle(opened(key(1)), NIGHT)
    s = NotificationSettings.for_project(PID)
    s.gap_alert_enabled = False
    s.save()

    assert service.flush_held(MORNING) == 0
    mm.assert_not_called()
    assert row(f"gap_opened:{key(1)}").status == "skipped"


@pytest.mark.django_db
def test_close_alert_held_overnight_is_dropped(mm):
    """저녁에 나간 정체가 밤에 닫힘 → 닫힘 알림은 보류됐다가 아침에 버린다 (대시보드에 반영돼 있음)."""
    service.handle(opened(), kst(21))
    service.handle(closed(), NIGHT)
    assert row(f"gap_closed:{KEY}").status == "held"

    assert service.flush_held(MORNING) == 0
    assert row(f"gap_closed:{KEY}").status == "skipped"
    assert mm.call_count == 1  # 저녁의 정체 알림뿐


@pytest.mark.django_db
def test_morning_summary_failure_leaves_rows_for_retry(mm):
    service.handle(opened(), NIGHT)
    mm.side_effect = MMPostFailed()
    assert service.flush_held(MORNING) == 0
    assert row(f"gap_opened:{KEY}").status == "failed"

    mm.side_effect = None
    assert service.retry_failed(kst(9, day=11)) == (1, 0)  # 다시 보낼 땐 한 건씩
    assert mm.call_args.args[0].startswith("[FlowLab] @tjdgus1947 은아님이 요청한 MR !7 리뷰가")


@pytest.mark.django_db
def test_closed_while_held_skips_both(mm):
    service.handle(opened(), NIGHT)
    service.handle(closed(), kst(23, 30))
    assert row(f"gap_opened:{KEY}").status == "skipped"
    assert row(f"gap_closed:{KEY}").status == "skipped"
    assert service.flush_held(MORNING) == 0
    mm.assert_not_called()


@pytest.mark.django_db
def test_closed_after_sent_posts_one_line_to_the_other_side(mm):
    service.handle(opened(notify=(SUNGHYUN, CHULSOO)), DAY)
    service.handle(closed(by=SUNGHYUN), DAY)
    assert row(f"gap_closed:{KEY}").status == "sent"
    # 닫은 성현은 빼고, 아직 모를 철수와 처리자 은아
    assert mm.call_args.args[0] == (
        f"[FlowLab] 해결: {TITLE} · 성현님이 승인했어요\ncc 철수 @dmsdk702"
    )


@pytest.mark.django_db
def test_closed_by_actor_and_dismissed_text(mm):
    service.handle(opened(), DAY)
    service.handle(closed(status="dismissed", method="manual", signal="dismiss", by=EUNAH), DAY)
    assert mm.call_args.args[0] == (
        f"[FlowLab] 관련 없음: {TITLE} · 관련 없는 항목으로 닫혔어요\ncc @tjdgus1947"
    )


@pytest.mark.django_db
def test_closed_without_opened_alert_sends_nothing(mm):
    service.handle(closed(), DAY)
    assert row(f"gap_closed:{KEY}").status == "skipped"
    mm.assert_not_called()


@pytest.mark.django_db
def test_settings_switches(mm, project):
    s = NotificationSettings.for_project(PID)
    s.gap_alert_enabled = False
    s.save()
    service.handle(opened(), DAY)
    assert row(f"gap_opened:{KEY}").status == "skipped"

    s.gap_alert_enabled, s.close_alert_enabled, s.cc_actor = True, False, False
    s.save()
    other = f"review:{PID}:9:1"
    service.handle(opened(other), DAY)
    assert "cc" not in mm.call_args.args[0]
    service.handle(closed(other), DAY)
    assert row(f"gap_closed:{other}").status == "skipped"
    assert mm.call_count == 1


@pytest.mark.django_db
def test_each_project_uses_its_own_settings(mm, project):
    """12/22: 알림 설정은 항목 프로젝트의 것. B 프로젝트에서 꺼도 A 프로젝트 알림은 나간다."""
    Project.objects.create(pk=777, path="team-b/app", web_url="https://lab/b")
    b = NotificationSettings.for_project(777)
    b.gap_alert_enabled = False
    b.save()

    service.handle(opened("review:777:3:1"), DAY)
    service.handle(opened(KEY), DAY)
    assert row("gap_opened:review:777:3:1").status == "skipped"
    assert row(f"gap_opened:{KEY}").status == "sent" and mm.call_count == 1


@pytest.mark.django_db
def test_quiet_hours_per_project(mm, project):
    """조용한 시간도 프로젝트마다. A(기본 22~08)는 보류, 조용한 시간을 끈(00:00~00:00) B는 바로 보낸다."""
    Project.objects.create(pk=777, path="team-b/app", web_url="https://lab/b")
    b = NotificationSettings.for_project(777)
    b.quiet_start = b.quiet_end = dt.time(0, 0)
    b.save()
    service.handle(opened(KEY), NIGHT)
    service.handle(opened("review:777:3:1"), NIGHT)
    assert row(f"gap_opened:{KEY}").status == "held"
    assert row("gap_opened:review:777:3:1").status == "sent"


@pytest.mark.django_db
def test_item_already_closed_in_db_is_skipped(mm, project, eunah):
    Item.objects.create(
        item_key=KEY,
        project=project,
        kind="review",
        status="resolved",
        title="t",
        actor_member=eunah,
        changed_at=DAY,
        due_at=DAY,
    )
    service.handle(opened(), DAY)
    r = row(f"gap_opened:{KEY}")
    assert (r.status, r.item.item_key) == ("skipped", KEY)  # item_id가 없어도 item_key로 연결
    mm.assert_not_called()


@pytest.mark.django_db
def test_mm_failure_then_retry(mm):
    mm.side_effect = MMPostFailed()
    service.handle(opened(), DAY)
    assert row(f"gap_opened:{KEY}").status == "failed"

    mm.side_effect = None
    assert service.retry_failed(DAY) == (1, 0)
    assert row(f"gap_opened:{KEY}").status == "sent"


@pytest.mark.django_db
def test_retry_skips_opened_alert_once_item_closed(mm):
    mm.side_effect = MMPostFailed()
    service.handle(opened(), DAY)
    mm.side_effect = None
    service.handle(closed(), DAY)  # 실패한 채로 닫힘 → 아무도 못 봤으니 둘 다 안 보냄
    assert service.retry_failed(DAY) == (0, 0)
    assert row(f"gap_opened:{KEY}").status == "skipped"
    assert mm.call_count == 1  # 처음 실패한 한 번뿐


@pytest.mark.django_db
def test_unknown_type_ignored(mm):
    assert service.handle({**opened(), "type": "gap_reopened"}, DAY) is None
    assert not SentNotification.objects.exists()
