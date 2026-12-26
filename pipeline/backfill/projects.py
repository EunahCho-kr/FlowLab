"""백필·주기 수집이 도는 프로젝트 목록과 각 프로젝트의 GitLab API 토큰 (ERD v0.4 projects, ADR-002).

토큰은 DB에 Fernet으로 암호화돼 있다(projects.gitlab_api_token_enc, 키 = SECRETS_ENCRYPTION_KEY).
Airflow 주기 수집도 이 파일을 그대로 import한다(/opt/pipeline/backfill).

복사본 주의 (ERD 확인 필요 10): decrypt는 backend/members/secrets.py의 decrypt를 복사한 것이다.
서비스마다 Docker 빌드 폴더가 따로라 공용 모듈 대신 복사했다. 암호화 방식이나 키 읽는 법을 바꾸면 두 파일을 같이 고친다.

.env 대신 쓰기 (처음 프로젝트 호환, 발표 뒤 뺀다): GITLAB_PROJECT_ID 행의 토큰이 비었거나 못 풀면 .env의
GITLAB_API_TOKEN을 쓴다. DB가 없으면(POSTGRES_HOST 없음) .env 프로젝트 하나만.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("backfill.projects")

PROJECTS_SQL = "SELECT id, path, gitlab_api_token_enc FROM projects WHERE is_active ORDER BY id"


def decrypt(token: str | None, key: str | None = None) -> str:
    """backend/members/secrets.py decrypt와 같다. 못 풀면(키 없음·키 바뀜·값 깨짐) 빈 문자열."""
    if not token:
        return ""
    key = (os.getenv("SECRETS_ENCRYPTION_KEY", "") if key is None else key).strip()
    if not key:
        log.warning("SECRETS_ENCRYPTION_KEY가 없어서 토큰을 풀지 못함")
        return ""
    from cryptography.fernet import Fernet, InvalidToken

    try:
        return Fernet(key.encode()).decrypt(token.encode()).decode()
    except (InvalidToken, ValueError, TypeError) as e:
        log.warning("projects 비밀 값을 풀지 못함: %s", type(e).__name__)
        return ""


def env_project() -> dict:
    """.env의 처음 프로젝트. id가 0이면 path로 찾는다(backfill.resolve_id)."""
    return {"id": int(os.getenv("GITLAB_PROJECT_ID", "0") or 0),
            "path": os.getenv("GITLAB_PROJECT_PATH", ""),
            "token": os.getenv("GITLAB_API_TOKEN", "").strip()}


def from_rows(rows, env: dict, key: str | None = None) -> list[dict]:
    """projects 행들 -> [{id, path, token}]. 토큰이 없는 프로젝트도 넣는다(부르는 쪽이 건너뛰고 기록한다)."""
    out = []
    for pid, path, enc in rows:
        token = decrypt(enc, key)
        if not token and env["id"] and pid == env["id"]:
            token = env["token"]
        out.append({"id": pid, "path": path, "token": token})
    if env["id"] and env["id"] not in {p["id"] for p in out}:  # load_config 전: DB에 처음 프로젝트 행이 없음
        out.insert(0, env)
    return out


def dsn_from_env() -> str | None:
    host = os.getenv("POSTGRES_HOST")
    if not host:
        return None
    return (f"host={host} port={os.getenv('POSTGRES_PORT', '5432')} "
            f"dbname={os.getenv('POSTGRES_DB', 'sotong')} user={os.getenv('POSTGRES_USER', 'sotong')} "
            f"password={os.getenv('POSTGRES_PASSWORD', '')} connect_timeout=5")


def active_projects() -> list[dict]:
    """활성 프로젝트 전부 [{id, path, token}]. DB를 못 읽으면 예외(주기 수집은 실패로 남기고 다시 시도)."""
    env = env_project()
    dsn = dsn_from_env()
    if not dsn:
        return [env] if (env["id"] or env["path"]) else []
    import psycopg

    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        try:
            cur.execute(PROJECTS_SQL)
        except psycopg.errors.UndefinedColumn:  # v0.4 마이그레이션 전 DB: 지금까지처럼 .env 프로젝트만
            log.warning("projects에 v0.4 칸이 아직 없어서 .env 프로젝트만 돈다")
            return [env] if (env["id"] or env["path"]) else []
        return from_rows(cur.fetchall(), env)
