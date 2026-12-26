"""프로젝트 표 (ERD v0.4 projects, ADR-002). DB에서 읽고 60초마다 다시 읽는다.

정규화가 프로젝트를 알아야 하는 곳은 두 군데다.
  - MM 메시지: 본문에 프로젝트가 없어서 channel_id -> projects.mm_channel_id로 찾는다. 못 찾으면 버린다.
  - tick(하트비트): 활성 프로젝트마다 하나씩 넣는다.
GitLab 이벤트는 본문에 project.id가 있어서 이 표를 안 쓴다(수신·백필이 이미 거른다).

.env 대신 쓰기 (처음 프로젝트 호환, 발표 뒤 뺀다): GITLAB_PROJECT_ID는 DB에 행이 없어도 활성으로 보고,
그 프로젝트에 MM 채널이 아직 없으면 다른 프로젝트에 등록 안 된 채널의 글을 그 프로젝트 것으로 본다
(지금까지처럼). DB가 없거나(POSTGRES_HOST 없음) 못 읽으면 .env 프로젝트 하나만.
"""

import logging
import threading
import time

log = logging.getLogger("normalizer.projects")
REFRESH_SECONDS = 60


class Projects:
    def __init__(self, rows, env_project_id: int = 0):
        """rows = (id, mm_channel_id, is_active)"""
        self.rows = sorted(rows, key=lambda r: r[0])
        active = [r for r in self.rows if r[2]]
        self.active_ids = [r[0] for r in active]
        self.channels = {r[1]: r[0] for r in active if r[1]}
        self.default = None  # 등록 안 된 채널을 받을 프로젝트 (.env 프로젝트에 채널이 없을 때만)
        if env_project_id:
            env_row = next((r for r in self.rows if r[0] == env_project_id), None)
            if env_row is None:  # load_config 전
                self.active_ids.append(env_project_id)
                self.default = env_project_id
            elif env_row[2] and not env_row[1]:
                self.default = env_project_id

    def mm_project(self, channel_id):
        return self.channels.get(channel_id, self.default)


def load_db(dsn: str, env_project_id: int) -> Projects:
    import psycopg

    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("""SELECT 1 FROM information_schema.columns
                       WHERE table_schema = current_schema() AND table_name = 'projects'
                         AND column_name = 'is_active'""")
        active = "is_active" if cur.fetchone() else "true"  # 마이그레이션(v0.4) 전 DB에서도 돌게
        cur.execute(f"SELECT id, mm_channel_id, {active} FROM projects")
        return Projects(cur.fetchall(), env_project_id)


class ProjectsSource:
    """MembersSource와 같다: 60초마다 다시 읽고, 실패하면 직전 표로 계속.
    처음 읽기가 실패해도 죽지 않고 .env 프로젝트만으로 시작한다(팀원 표와 달리 이 표 없이도 지금처럼 돈다).
    tick 스레드와 본 루프가 같이 부르니 잠근다."""

    def __init__(self, loader, env_project_id: int = 0, refresh_seconds: int = REFRESH_SECONDS,
                 clock=time.monotonic):
        self.loader, self.refresh, self.clock = loader, refresh_seconds, clock
        self.lock = threading.Lock()
        self.projects = Projects([], env_project_id)
        self.loaded_at = float("-inf")
        self.get()

    @classmethod
    def from_env(cls, dsn: str | None, env_project_id: int) -> "ProjectsSource":
        if dsn:
            return cls(lambda: load_db(dsn, env_project_id), env_project_id)
        log.info("프로젝트 표: POSTGRES_HOST가 없어서 .env 프로젝트(%s)만", env_project_id)
        return cls(None, env_project_id)

    def get(self) -> Projects:
        with self.lock:
            if self.loader is not None and self.clock() - self.loaded_at >= self.refresh:
                self.loaded_at = self.clock()
                try:
                    new = self.loader()
                    if new.rows != self.projects.rows:
                        log.info("프로젝트 표 바뀜: 활성 %s, 채널 %d개", new.active_ids, len(new.channels))
                    self.projects = new
                except Exception:
                    log.exception("프로젝트 표 다시 읽기 실패, 직전 표로 계속")
            return self.projects
