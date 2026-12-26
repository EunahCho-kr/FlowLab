"""수신 서비스: GitLab·MM 웹훅을 검증해서 raw 토픽에 넣고 바로 200을 돌려준다.

해석은 하지 않는다(정규화가 한다). 하는 일은 세 가지뿐이다.
  1. 토큰 검증 (GitLab: X-Gitlab-Token 헤더, MM: 본문의 token). v0.4부터 프로젝트마다 다른 토큰을
     DB projects 행의 해시와 비교한다 (projects.py, ADR-002)
  2. 봉투(envelope)에 담아 raw.gitlab / raw.mattermost 에 produce
  3. Kafka가 죽어 있으면 로컬 파일에 쌓았다가 살아나면 순서대로 다시 보냄

실행: uvicorn app:app --host 0.0.0.0 --port 8000
"""

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from projects import ProjectAuth, auth_from_env

log = logging.getLogger("receiver")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

SCHEMA_VERSION = 1


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def envelope(source: str, source_event: str, delivery_id, payload: dict) -> dict:
    """Kafka 메시지 탭 3장 형식."""
    return {
        "schema_version": SCHEMA_VERSION,
        "source": source,
        "source_event": source_event,
        "delivery_id": delivery_id,
        "received_at": now_iso(),
        "payload": payload,
    }


class FileBuffer:
    """Kafka에 못 보낸 메시지를 한 줄씩 쌓는 파일. 한 줄 = {"topic", "key", "value"}."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, topic: str, key: str, value: str):
        with self.lock, self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"topic": topic, "key": key, "value": value}, ensure_ascii=False) + "\n")

    def drain(self) -> list[dict]:
        """쌓인 줄을 전부 꺼내고 파일을 비운다. 다시 실패한 건 send 쪽에서 다시 append 된다."""
        with self.lock:
            if not self.path.exists() or self.path.stat().st_size == 0:
                return []
            lines = self.path.read_text(encoding="utf-8").splitlines()
            self.path.write_text("", encoding="utf-8")
        return [json.loads(ln) for ln in lines if ln.strip()]

    def size(self) -> int:
        with self.lock:
            if not self.path.exists():
                return 0
            return sum(1 for ln in self.path.read_text(encoding="utf-8").splitlines() if ln.strip())


class RawSender:
    """produce 실패(즉시 실패든, 30초 안에 전달 실패든)는 전부 버퍼 파일로 간다."""

    def __init__(self, producer, buffer: FileBuffer):
        self.producer = producer
        self.buffer = buffer

    def send(self, topic: str, key, value: dict | str, from_buffer: bool = False):
        key = str(key) if key is not None else ""
        data = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)

        def on_delivery(err, msg):
            if err is not None:
                log.warning("delivery failed (%s), buffered: %s", err, topic)
                self.buffer.append(topic, key, data)
            elif from_buffer:  # 버퍼에서 다시 보낸 게 Kafka에 실제로 들어간 순간 (12/17: 다시 넣은 것과 들어간 것을 구분)
                log.info("buffered message delivered: %s", topic)

        try:
            self.producer.produce(topic, key=key.encode(), value=data.encode(), on_delivery=on_delivery)
            self.producer.poll(0)
        except Exception as e:  # BufferError(로컬 큐 가득 참), KafkaException 등
            log.warning("produce failed (%s), buffered: %s", e, topic)
            self.buffer.append(topic, key, data)

    def flush_buffer(self) -> int:
        items = self.buffer.drain()
        for it in items:
            self.send(it["topic"], it["key"], it["value"], from_buffer=True)
        if items:
            # 아직 Kafka 로컬 큐에 다시 넣은 것뿐이다. 들어갔는지는 "buffered message delivered"로 본다
            log.info("re-queued %d buffered messages", len(items))
        return len(items)


def background_loop(sender: RawSender, stop: threading.Event, auth: ProjectAuth | None = None,
                    interval: float = 10.0):
    """전달 콜백을 돌리고(poll), 주기적으로 버퍼를 다시 보낸다. 토큰 표도 60초마다 여기서 다시 읽는다."""
    last = 0.0
    while not stop.is_set():
        sender.producer.poll(0.5)
        if time.monotonic() - last > interval:
            sender.flush_buffer()
            last = time.monotonic()
        if auth is not None:
            auth.maybe_reload()


def create_app(sender: RawSender, auth: ProjectAuth) -> FastAPI:
    app = FastAPI(title="sotong-receiver")

    async def ensure_known(known: bool):
        """표에 없으면 한 번 다시 읽어 본다(방금 등록한 프로젝트). DB 읽기는 스레드에서."""
        if not known:
            await run_in_threadpool(auth.reload_for_miss)

    @app.get("/health")
    def health():
        return {"ok": True, "buffered": sender.buffer.size()}

    @app.post("/webhooks/gitlab")
    async def gitlab(request: Request):
        try:
            payload = await request.json()
        except ValueError:  # 토큰을 보기 전에 본문을 읽어야 해서(프로젝트 id), 깨진 본문은 여기서 400
            raise HTTPException(status_code=400, detail="bad body")
        project_id = (payload.get("project") or {}).get("id") or payload.get("project_id")
        await ensure_known(auth.knows_gitlab(project_id))
        if not auth.gitlab_ok(project_id, request.headers.get("x-gitlab-token", "")):
            raise HTTPException(status_code=401, detail="bad token")
        env = envelope(
            source="gitlab",
            source_event=request.headers.get("x-gitlab-event", "unknown"),
            delivery_id=request.headers.get("x-gitlab-event-uuid"),
            payload=payload,
        )
        sender.send("raw.gitlab", project_id, env)
        return {"ok": True}

    @app.post("/webhooks/mattermost")
    async def mattermost(request: Request):
        # MM Outgoing은 설정에 따라 form 또는 JSON으로 보낸다. 둘 다 받는다
        if request.headers.get("content-type", "").startswith("application/json"):
            body = dict(await request.json())
        else:
            body = dict(await request.form())
        token = body.pop("token", "")
        await ensure_known(auth.knows_mm(body.get("channel_id")))
        if not auth.mm_ok(body.get("channel_id"), token):
            raise HTTPException(status_code=401, detail="bad token")
        env = envelope(
            source="mattermost",
            source_event="outgoing",
            delivery_id=body.get("post_id"),
            payload=body,  # token은 위에서 뺐다
        )
        sender.send("raw.mattermost", body.get("channel_id"), env)
        return {}  # 빈 응답이면 MM 채널에 아무것도 안 올라간다

    return app


def build_from_env() -> FastAPI:
    from confluent_kafka import Producer

    producer = Producer({
        "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP", "kafka:9092"),
        "acks": "all",
        "enable.idempotence": True,
        "message.timeout.ms": 30000,  # 30초 안에 못 보내면 실패로 보고 버퍼로
        "linger.ms": 5,
    })
    buffer = FileBuffer(Path(os.getenv("BUFFER_PATH", "/data/buffer.jsonl")))
    sender = RawSender(producer, buffer)
    auth = auth_from_env()
    stop = threading.Event()
    threading.Thread(target=background_loop, args=(sender, stop, auth), daemon=True).start()
    app = create_app(sender, auth)

    @app.on_event("shutdown")
    def _shutdown():
        stop.set()
        producer.flush(10)

    return app


if os.getenv("RECEIVER_NO_AUTOSTART") != "1":
    app = build_from_env()
