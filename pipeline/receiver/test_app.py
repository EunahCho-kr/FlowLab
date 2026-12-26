"""Kafka 없이 수신 서비스를 확인한다: pytest pipeline/receiver -q"""

import json
import os

os.environ["RECEIVER_NO_AUTOSTART"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from app import FileBuffer, RawSender, create_app  # noqa: E402
from projects import ProjectAuth, build_table, hash_secret  # noqa: E402


class FakeProducer:
    """confluent_kafka.Producer 흉내. fail=True면 전달 콜백에 에러를 준다."""

    def __init__(self):
        self.sent, self.fail, self._pending = [], False, []

    def produce(self, topic, key, value, on_delivery):
        self._pending.append((topic, key, value, on_delivery))

    def poll(self, timeout=0):
        for topic, key, value, cb in self._pending:
            if self.fail:
                cb("broker down", None)
            else:
                self.sent.append((topic, key.decode(), json.loads(value)))
                cb(None, None)
        self._pending = []


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make(tmp_path, rows=None, loader=None, clock=None):
    """rows가 없으면 DB 없이 .env 프로젝트 1234 하나 (지금까지와 같은 동작)."""
    producer = FakeProducer()
    sender = RawSender(producer, FileBuffer(tmp_path / "buffer.jsonl"))
    if rows is not None:
        loader = lambda: rows  # noqa: E731
    auth = ProjectAuth(loader, env_project_id=1234, env_gitlab_secret="gl-secret", env_mm_token="mm-token",
                       clock=clock or Clock())
    client = TestClient(create_app(sender, auth))
    return producer, sender, client


def gl_post(client, project_id, token):
    return client.post("/webhooks/gitlab", json={**GITLAB_PUSH, "project": {"id": project_id}},
                       headers={"X-Gitlab-Token": token, "X-Gitlab-Event": "Push Hook"})


GITLAB_PUSH = {"object_kind": "push", "project": {"id": 1234}, "after": "a1b2c3d"}


def test_gitlab_ok(tmp_path):
    producer, _, client = make(tmp_path)
    r = client.post("/webhooks/gitlab", json=GITLAB_PUSH, headers={
        "X-Gitlab-Token": "gl-secret", "X-Gitlab-Event": "Push Hook", "X-Gitlab-Event-UUID": "uuid-1"})
    assert r.status_code == 200
    topic, key, env = producer.sent[0]
    assert (topic, key) == ("raw.gitlab", "1234")
    assert env["source_event"] == "Push Hook" and env["delivery_id"] == "uuid-1"
    assert env["payload"] == GITLAB_PUSH and env["received_at"].endswith("Z")


def test_gitlab_bad_token(tmp_path):
    producer, _, client = make(tmp_path)
    r = client.post("/webhooks/gitlab", json=GITLAB_PUSH, headers={"X-Gitlab-Token": "wrong"})
    assert r.status_code == 401 and producer.sent == []


def test_mm_form_strips_token(tmp_path):
    producer, _, client = make(tmp_path)
    r = client.post("/webhooks/mattermost", data={
        "token": "mm-token", "channel_id": "ch1", "post_id": "p1", "text": "!7 반영했어요"})
    assert r.status_code == 200 and r.json() == {}
    topic, key, env = producer.sent[0]
    assert (topic, key, env["delivery_id"]) == ("raw.mattermost", "ch1", "p1")
    assert "token" not in env["payload"]


def test_mm_bad_token(tmp_path):
    _, _, client = make(tmp_path)
    assert client.post("/webhooks/mattermost", json={"token": "x"}).status_code == 401


def test_kafka_down_then_recovers(tmp_path):
    producer, sender, client = make(tmp_path)
    producer.fail = True
    for i in range(3):
        client.post("/webhooks/gitlab", json={**GITLAB_PUSH, "after": f"c{i}"},
                    headers={"X-Gitlab-Token": "gl-secret", "X-Gitlab-Event": "Push Hook"})
    assert sender.buffer.size() == 3 and producer.sent == []   # 웹훅은 200, 메시지는 파일에

    producer.fail = False
    assert sender.flush_buffer() == 3
    producer.poll()
    assert [e["payload"]["after"] for _, _, e in producer.sent] == ["c0", "c1", "c2"]  # 순서 유지
    assert sender.buffer.size() == 0


# ---------- 프로젝트 여러 개 (v0.4) ----------

H = hash_secret
# (id, mm_channel_id, gitlab_webhook_secret_hash, mm_outgoing_token_hash). WHERE is_active라 꺼진 행은 안 온다
ROWS = [(1234, "ch-a", None, None),                # 처음 프로젝트: 해시가 비어 .env 값으로
        (5678, "ch-b", H("gl-b"), H("mm-b"))]


def test_each_project_has_its_own_gitlab_secret(tmp_path):
    producer, _, client = make(tmp_path, rows=ROWS)
    assert gl_post(client, 1234, "gl-secret").status_code == 200   # .env 대신 쓰기
    assert gl_post(client, 5678, "gl-b").status_code == 200
    assert [k for _, k, _ in producer.sent] == ["1234", "5678"]


def test_other_projects_secret_is_401(tmp_path):
    producer, _, client = make(tmp_path, rows=ROWS)
    assert gl_post(client, 5678, "gl-secret").status_code == 401
    assert gl_post(client, 1234, "gl-b").status_code == 401
    assert producer.sent == []


def test_unknown_or_inactive_project_is_401(tmp_path):
    _, _, client = make(tmp_path, rows=ROWS)
    assert gl_post(client, 9999, "gl-b").status_code == 401
    assert client.post("/webhooks/gitlab", json={"object_kind": "push"},
                       headers={"X-Gitlab-Token": "gl-secret"}).status_code == 401  # 프로젝트 id 없음


def test_mm_token_by_channel(tmp_path):
    producer, _, client = make(tmp_path, rows=ROWS)
    ok = client.post("/webhooks/mattermost", data={"token": "mm-b", "channel_id": "ch-b", "post_id": "p1"})
    assert ok.status_code == 200
    assert client.post("/webhooks/mattermost", data={"token": "mm-b", "channel_id": "ch-a"}).status_code == 401
    assert client.post("/webhooks/mattermost", data={"token": "mm-token", "channel_id": "ch-a"}).status_code == 200
    assert client.post("/webhooks/mattermost", data={"token": "mm-token", "channel_id": "ch-x"}).status_code == 401
    assert [k for t, k, _ in producer.sent] == ["ch-b", "ch-a"]


def test_env_project_without_channel_takes_unregistered_channels():
    t = build_table([(1234, None, None, None), (5678, "ch-b", H("gl-b"), H("mm-b"))],
                    1234, "gl-secret", "mm-token")
    assert t["mm_default"] == H("mm-token") and t["mm"] == {"ch-b": H("mm-b")}


def test_new_project_is_picked_up_without_waiting_60s(tmp_path):
    rows, clock = [ROWS[0]], Clock()
    _, _, client = make(tmp_path, loader=lambda: list(rows), clock=clock)
    rows.append(ROWS[1])                                   # 관리자가 방금 등록
    assert gl_post(client, 5678, "gl-b").status_code == 200  # 모르는 id라 한 번 다시 읽음


def test_miss_reload_is_rate_limited(tmp_path):
    calls, clock = [], Clock()

    def loader():
        calls.append(1)
        return ROWS

    _, _, client = make(tmp_path, loader=loader, clock=clock)
    for _ in range(5):
        gl_post(client, 9999, "x")
    assert len(calls) == 2            # 처음 1번 + 모르는 id로 1번 (10초 안에는 더 안 읽음)
    clock.t = 11
    gl_post(client, 9999, "x")
    assert len(calls) == 3


def test_db_down_keeps_last_table_then_env_only(tmp_path):
    state = {"down": False}

    def loader():
        if state["down"]:
            raise OSError("db down")
        return ROWS

    clock = Clock()
    _, _, client = make(tmp_path, loader=loader, clock=clock)
    state["down"] = True
    clock.t = 100
    assert gl_post(client, 5678, "gl-b").status_code == 200       # 직전 표

    def always_down():
        raise OSError("db down")

    _, _, client2 = make(tmp_path, loader=always_down)
    assert gl_post(client2, 1234, "gl-secret").status_code == 200  # 처음부터 DB가 없어도 .env 프로젝트는 받는다
    assert gl_post(client2, 5678, "gl-b").status_code == 401
