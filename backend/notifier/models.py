"""보낸 MM 알림 (ERD 4장). 쓰는 쪽: 알림 서비스."""

from django.db import models

from items.models import Item


class NotificationType(models.TextChoices):
    GAP_OPENED = "gap_opened"
    GAP_CLOSED = "gap_closed"


class NotificationStatus(models.TextChoices):
    HELD = "held", "조용한 시간 보류"
    SENT = "sent", "보냄"
    SKIPPED = "skipped", "보류 중 닫힘"
    FAILED = "failed", "실패"


class SentNotification(models.Model):
    # gap_opened:{item_key}. item_key는 70자 안팎 (ERD 12/8 결정)
    message_id = models.CharField(max_length=120, primary_key=True)
    # gaps.events의 item.id는 Flink가 DB에 쓰기 전까지 null이라 item_key로도 찾는다
    item = models.ForeignKey(
        Item, null=True, blank=True, on_delete=models.SET_NULL, related_name="notifications"
    )
    item_key = models.CharField(max_length=300, db_index=True)
    type = models.CharField(max_length=20, choices=NotificationType.choices)
    status = models.CharField(max_length=20, choices=NotificationStatus.choices)
    hold_until = models.DateTimeField(null=True, blank=True)
    # 받은 gaps.events 메시지 그대로. 보류·실패한 알림을 나중에 보낼 때 문구를 다시 만든다
    payload = models.JSONField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "sent_notifications"
