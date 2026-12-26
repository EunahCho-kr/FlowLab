"""알림 서비스: gaps.events를 읽어 항목 프로젝트의 MM 채널에 정체·닫힘 알림을 올린다 (별도 프로세스).

    python manage.py run_notifier

- 컨슈머 그룹 cg-notifier (Kafka 명세 1장). DB에 기록한 뒤 오프셋을 커밋한다
- 죽었다 살아나 같은 메시지를 다시 읽어도 message_id로 걸러서 두 번 보내지 않는다
- 30초마다 조용한 시간이 끝난 보류 알림을 보낸다
"""

import json
import logging
import time

from django.conf import settings
from django.core.management import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils import timezone

from notifier import service

TOPIC = "gaps.events"
GROUP = "cg-notifier"
FLUSH_EVERY = 30  # 초

logger = logging.getLogger("notifier")


class Command(BaseCommand):
    help = "gaps.events → MM 팀 채널 알림"

    def handle(self, *args, **opts):
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        if not settings.KAFKA_BOOTSTRAP:
            raise CommandError("KAFKA_BOOTSTRAP이 없어요.")
        if not settings.MM_INCOMING_WEBHOOK_URL:
            # v0.4: 프로젝트마다 projects 행의 Incoming URL을 쓴다. 둘 다 없는 프로젝트의 알림은 failed
            logger.warning(
                "MM_INCOMING_WEBHOOK_URL이 없어요. "
                "projects에 Incoming URL이 없는 프로젝트 알림은 failed로 남아요"
            )
        while True:
            try:
                self.run()
            except Exception:
                logger.exception("notifier 오류, 5초 뒤 다시 시작")
                time.sleep(5)

    def run(self):
        from confluent_kafka import Consumer

        consumer = Consumer(
            {
                "bootstrap.servers": settings.KAFKA_BOOTSTRAP,
                "group.id": GROUP,
                "auto.offset.reset": "earliest",
                "enable.auto.commit": False,
            }
        )
        consumer.subscribe([TOPIC])
        logger.info("notifier started (%s, %s)", TOPIC, GROUP)
        last_flush = 0.0
        try:
            while True:
                batch = consumer.consume(num_messages=50, timeout=1.0)
                close_old_connections()  # 오래 도는 프로세스라 끊긴 DB 연결을 정리
                for msg in batch:
                    if msg.error():
                        logger.warning("consume error: %s", msg.error())
                        continue
                    try:
                        body = json.loads(msg.value())
                        body["item"]["item_key"]  # 형식 확인
                    except (ValueError, TypeError, KeyError):
                        logger.exception("형식이 깨진 메시지 건너뜀 @%s", msg.offset())
                        continue
                    service.handle(body, timezone.now())
                if batch:
                    consumer.commit(asynchronous=False)
                if time.monotonic() - last_flush >= FLUSH_EVERY:
                    service.flush_held(timezone.now())
                    last_flush = time.monotonic()
        finally:
            consumer.close()
