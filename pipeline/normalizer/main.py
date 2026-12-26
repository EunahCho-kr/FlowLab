"""정규화 서비스: raw.gitlab / raw.mattermost -> events.collab

- 전달 보장: 최소 한 번. 결과를 produce하고 flush가 끝난 뒤에야 입력 오프셋을 커밋한다.
  중간에 죽으면 마지막 커밋 지점부터 다시 읽고, 같은 이벤트가 또 나가도 dedup_key로 걸러진다.
- Kafka 레코드 timestamp = occurred_at: Flink가 이 시각으로 워터마크를 만든다.
- 하트비트: 60초마다 활성 프로젝트마다 tick을 넣어 조용한 시간에도 타이머가 울리게 한다.
- 프로젝트 여러 개(v0.4): MM 글은 channel_id로 프로젝트를 찾는다 (projects.py).
- 상태가 없다. 재시작하면 그냥 다시 돈다.

실행: python main.py
"""

import json
import logging
import os
import threading
import time

from confluent_kafka import Consumer, KafkaException, Producer

from members import MembersSource, dsn_from_env
from normalize import normalize, tick, to_ms
from projects import ProjectsSource

log = logging.getLogger("normalizer")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
PROJECT_ID = int(os.getenv("GITLAB_PROJECT_ID", "0") or 0)  # .env 대신 쓰기용 처음 프로젝트 (projects.py)
MEMBERS_PATH = os.getenv("MEMBERS_PATH", "/config/members.json")  # POSTGRES_HOST가 없을 때만 씀
TICK_SECONDS = int(os.getenv("TICK_SECONDS", "60"))
OUT_TOPIC = "events.collab"


def produce_event(producer: Producer, ev: dict):
    producer.produce(
        OUT_TOPIC,
        key=str(ev["project_id"]).encode(),
        value=json.dumps(ev, ensure_ascii=False).encode(),
        timestamp=to_ms(ev["occurred_at"]),
    )


def tick_loop(producer: Producer, projects: ProjectsSource, stop: threading.Event):
    while not stop.wait(TICK_SECONDS):
        for pid in projects.get().active_ids:
            produce_event(producer, tick(pid))
        producer.poll(0)


def run():
    members = MembersSource.from_env(MEMBERS_PATH)
    projects = ProjectsSource.from_env(dsn_from_env(), PROJECT_ID)
    consumer = Consumer({
        "bootstrap.servers": BOOTSTRAP,
        "group.id": "cg-normalizer",
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
    })
    producer = Producer({"bootstrap.servers": BOOTSTRAP, "acks": "all", "enable.idempotence": True,
                         "linger.ms": 5})
    consumer.subscribe(["raw.gitlab", "raw.mattermost"])

    stop = threading.Event()
    threading.Thread(target=tick_loop, args=(producer, projects, stop), daemon=True).start()
    log.info("normalizer started (projects=%s, members=%d)", projects.get().active_ids, len(members.get().rows))

    try:
        while True:
            batch = consumer.consume(num_messages=100, timeout=1.0)
            # 60초마다 DB에서 다시 읽는다. 메시지가 없을 때도 확인해야 조용한 시간에도 표가 최신으로 유지된다
            team = members.get()
            mm_project = projects.get().mm_project
            if not batch:
                continue
            out = 0
            for msg in batch:
                if msg.error():
                    log.warning("consume error: %s", msg.error())
                    continue
                try:
                    events = normalize(json.loads(msg.value()), team, mm_project)
                except Exception:  # 형식이 깨진 메시지 하나 때문에 전체가 멈추지 않게 (건너뛰고 기록)
                    log.exception("skip malformed message %s[%s]@%s", msg.topic(), msg.partition(), msg.offset())
                    continue
                for ev in events:
                    produce_event(producer, ev)
                    out += 1
            remaining = producer.flush(30)
            if remaining:
                raise KafkaException(f"{remaining} events not delivered; not committing offsets")
            consumer.commit(asynchronous=False)
            log.info("in=%d out=%d", len(batch), out)
    finally:
        stop.set()
        consumer.close()


if __name__ == "__main__":
    while True:
        try:
            run()
        except Exception:
            log.exception("normalizer crashed, restarting in 5s")
            time.sleep(5)
