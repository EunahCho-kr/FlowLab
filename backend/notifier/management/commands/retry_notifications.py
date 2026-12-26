"""MM 게시에 실패한 알림(status=failed)을 다시 보낸다.

    python manage.py retry_notifications

이미 닫힘 메시지가 온 항목의 정체 알림은 보내지 않고 skipped로 바꾼다.
"""

from django.core.management import BaseCommand
from django.utils import timezone

from notifier.service import retry_failed


class Command(BaseCommand):
    help = "실패한 MM 알림 다시 보내기"

    def handle(self, *args, **opts):
        sent, skipped = retry_failed(timezone.now())
        self.stdout.write(f"보냄 {sent} · 건너뜀 {skipped}")
