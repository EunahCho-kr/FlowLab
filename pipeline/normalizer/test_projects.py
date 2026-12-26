"""프로젝트 표: MM 채널 -> 프로젝트, 활성 프로젝트(tick), .env 대신 쓰기 (DB 없이)."""

from members import Members
from normalize import normalize
from projects import Projects, ProjectsSource

# (id, mm_channel_id, is_active)
ROWS = [(1234, "ch-a", True), (5678, "ch-b", True), (9000, "ch-c", False)]
M = Members([{"member_id": 2, "name": "은아", "gitlab_username": "dmsdk702", "mm_username": "euna", "emails": []}])


def mm_env(channel, post_id="p1"):
    return {"schema_version": 1, "source": "mattermost", "source_event": "outgoing", "delivery_id": post_id,
            "received_at": "2026-12-19T05:00:00Z",
            "payload": {"channel_id": channel, "post_id": post_id, "user_name": "euna", "text": "!7 봐 주세요"}}


def test_channel_to_project():
    p = Projects(ROWS, env_project_id=1234)
    assert p.mm_project("ch-a") == 1234 and p.mm_project("ch-b") == 5678
    assert p.mm_project("ch-c") is None          # 꺼진 프로젝트
    assert p.mm_project("ch-x") is None          # 등록 안 된 채널 (처음 프로젝트에 채널이 있으니 기본값 없음)


def test_mm_message_goes_to_channels_project_or_is_dropped():
    p = Projects(ROWS, env_project_id=1234)
    (e,) = normalize(mm_env("ch-b"), M, p.mm_project)
    assert e["project_id"] == 5678
    assert normalize(mm_env("ch-x", "p2"), M, p.mm_project) == []


def test_tick_for_each_active_project():
    assert Projects(ROWS, env_project_id=1234).active_ids == [1234, 5678]


def test_env_project_without_channel_takes_unregistered_channels():
    p = Projects([(1234, None, True), (5678, "ch-b", True)], env_project_id=1234)
    assert p.mm_project("ch-x") == 1234 and p.mm_project("ch-b") == 5678


def test_before_load_config_env_project_only():
    p = Projects([], env_project_id=1234)
    assert p.active_ids == [1234] and p.mm_project("anything") == 1234


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def test_source_refresh_and_db_failure():
    clock, state = Clock(), {"rows": ROWS[:1], "down": False}

    def loader():
        if state["down"]:
            raise OSError("db down")
        return Projects(state["rows"], 1234)

    src = ProjectsSource(loader, 1234, clock=clock)
    state["rows"] = ROWS
    assert src.get().active_ids == [1234]           # 60초 전에는 옛 표
    clock.t = 61
    assert src.get().active_ids == [1234, 5678]
    state["down"], clock.t = True, 200
    assert src.get().active_ids == [1234, 5678]     # 실패하면 직전 표


def test_source_starts_even_if_db_down():
    def down():
        raise OSError("db down")

    assert ProjectsSource(down, 1234).get().active_ids == [1234]
