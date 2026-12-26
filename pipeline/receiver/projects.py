"""수신 서비스가 웹훅 토큰을 맞춰 보는 표 (ERD v0.4 projects, ADR-002).

프로젝트가 여러 개라 토큰도 프로젝트마다 다르다. DB projects 행에서 읽는다.
  GitLab: 본문의 project.id로 행을 찾아 sha256(X-Gitlab-Token) == gitlab_webhook_secret_hash
  MM:     본문의 channel_id로 행을 찾아 sha256(token) == mm_outgoing_token_hash
행이 없거나 is_active = false면 401. 해시만 비교하니 암호화 키는 필요 없다.

.env 대신 쓰기 (처음 프로젝트 호환, 발표 뒤 뺀다): GITLAB_PROJECT_ID 행의 해시가 비었으면 .env의
GITLAB_WEBHOOK_TOKEN·MM_OUTGOING_TOKEN과 비교한다. 그 행에 MM 채널이 아직 없으면 다른 프로젝트에
등록 안 된 채널은 .env 토큰으로 받는다 (지금까지처럼).

DB가 죽어도 웹훅을 놓치지 않는 게 우선이다(ADR-001). 다시 읽다 실패하면 직전 표로 계속 가고,
처음부터 DB를 못 읽으면 .env 프로젝트만 받는다.

해시 방식은 backend/members/secrets.py의 hash_secret과 같아야 한다.
"""

import hashlib
import hmac
import logging
import os
import threading
import time

log = logging.getLogger("receiver.projects")

REFRESH_SECONDS = 60
MISS_REFRESH_SECONDS = 10  # 모르는 프로젝트·채널이 와서 다시 읽는 건 10초에 한 번까지 (DB를 두드리지 못하게)

PROJECTS_SQL = """SELECT id, mm_channel_id, gitlab_webhook_secret_hash, mm_outgoing_token_hash
                  FROM projects WHERE is_active"""


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def build_table(rows, env_project_id: int = 0, env_gitlab_secret: str = "", env_mm_token: str = "") -> dict:
    """projects 행들 -> {"gitlab": {project_id: 해시}, "mm": {channel_id: 해시}, "mm_default": 해시|None}.
    rows = (id, mm_channel_id, gitlab_webhook_secret_hash, mm_outgoing_token_hash)."""
    env_gl = hash_secret(env_gitlab_secret) if env_gitlab_secret else None
    env_mm = hash_secret(env_mm_token) if env_mm_token else None
    gitlab, mm, mm_default = {}, {}, None
    env_row_seen = False
    for pid, channel, gl_hash, mm_hash in rows:
        is_env = bool(env_project_id) and pid == env_project_id
        env_row_seen = env_row_seen or is_env
        gl = gl_hash or (env_gl if is_env else None)
        if gl:
            gitlab[pid] = gl
        token = mm_hash or (env_mm if is_env else None)
        if channel and token:
            mm[channel] = token
        elif is_env and not channel:
            mm_default = token
    if env_project_id and not env_row_seen:  # DB에 처음 프로젝트 행이 아직 없을 때 (load_config 전)
        if env_gl:
            gitlab[env_project_id] = env_gl
        mm_default = env_mm
    return {"gitlab": gitlab, "mm": mm, "mm_default": mm_default}


def matches(token: str, hashed: str | None) -> bool:
    return bool(hashed) and hmac.compare_digest(hash_secret(token or ""), hashed)


class ProjectAuth:
    """토큰 표를 들고 있다가 60초마다 다시 읽는다. loader가 None이면 .env 프로젝트만 (DB 없는 테스트·로컬)."""

    def __init__(self, loader=None, env_project_id: int = 0, env_gitlab_secret: str = "", env_mm_token: str = "",
                 clock=time.monotonic):
        self.loader, self.clock = loader, clock
        self.env = (env_project_id, env_gitlab_secret, env_mm_token)
        self.table = build_table([], *self.env)  # DB를 못 읽어도 .env 프로젝트는 받는다
        self.lock = threading.Lock()
        self.loaded_at = self.missed_at = float("-inf")
        self.reload()

    def reload(self) -> bool:
        if self.loader is None:
            return False
        with self.lock:
            self.loaded_at = self.clock()
            try:
                table = build_table(self.loader(), *self.env)
            except Exception as e:  # DB 재시작·마이그레이션 전: 직전 표로 계속
                log.warning("projects 다시 읽기 실패, 직전 표로 계속: %s", e)
                return False
            if table != self.table:
                log.info("토큰 표 바뀜: GitLab 프로젝트 %d개, MM 채널 %d개", len(table["gitlab"]), len(table["mm"]))
            self.table = table
            return True

    def maybe_reload(self):
        """백그라운드 루프가 부른다. 60초가 지났을 때만 읽는다."""
        if self.clock() - self.loaded_at >= REFRESH_SECONDS:
            self.reload()

    def reload_for_miss(self):
        """표에 없는 프로젝트·채널이 왔을 때. 방금 등록한 프로젝트를 60초 기다리지 않고 받으려고."""
        if self.clock() - self.missed_at < MISS_REFRESH_SECONDS:
            return
        self.missed_at = self.clock()
        self.reload()

    # --- 찾기·비교 ---

    def knows_gitlab(self, project_id) -> bool:
        return _int(project_id) in self.table["gitlab"]

    def knows_mm(self, channel_id) -> bool:
        return channel_id in self.table["mm"] or self.table["mm_default"] is not None

    def gitlab_ok(self, project_id, token: str) -> bool:
        return matches(token, self.table["gitlab"].get(_int(project_id)))

    def mm_ok(self, channel_id, token: str) -> bool:
        t = self.table
        return matches(token, t["mm"][channel_id] if channel_id in t["mm"] else t["mm_default"])


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def dsn_from_env() -> str | None:
    host = os.getenv("POSTGRES_HOST")
    if not host:
        return None
    return (f"host={host} port={os.getenv('POSTGRES_PORT', '5432')} "
            f"dbname={os.getenv('POSTGRES_DB', 'sotong')} user={os.getenv('POSTGRES_USER', 'sotong')} "
            f"password={os.getenv('POSTGRES_PASSWORD', '')} connect_timeout=3")


def db_loader(dsn: str):
    def load():
        import psycopg

        with psycopg.connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(PROJECTS_SQL)
            return cur.fetchall()

    return load


def auth_from_env() -> ProjectAuth:
    dsn = dsn_from_env()
    if not dsn:
        log.info("토큰 표: POSTGRES_HOST가 없어서 .env 프로젝트만 받음")
    return ProjectAuth(db_loader(dsn) if dsn else None,
                       env_project_id=int(os.getenv("GITLAB_PROJECT_ID", "0") or 0),
                       env_gitlab_secret=os.getenv("GITLAB_WEBHOOK_TOKEN", ""),
                       env_mm_token=os.getenv("MM_OUTGOING_TOKEN", ""))
