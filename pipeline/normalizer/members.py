"""팀원 표. DB(members)에서 읽고 60초마다 다시 읽는다. POSTGRES_HOST가 없으면 members.json.

설정 화면에서 팀원을 추가하거나 gitlab_user_id·mm_username·emails를 고치면 60초 안에 반영된다.
Flink도 같은 members 테이블을 읽어서, 두 곳의 팀원 표가 어긋나지 않는다.

표에 없는 계정은 member_id가 None -> Flink 제외 규칙 3번(봇·CI)에 걸린다.
"""

import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger("normalizer.members")
REFRESH_SECONDS = 60

MEMBERS_SQL = """SELECT id, name, gitlab_username, gitlab_user_id, mm_username, {emails}, is_active
                 FROM members ORDER BY id"""


class Members:
    def __init__(self, rows: list[dict]):
        self.rows = rows
        self._gitlab = {r["gitlab_username"]: r for r in rows if r.get("gitlab_username")}
        self._mm = {r["mm_username"]: r for r in rows if r.get("mm_username")}
        self._email = {e.lower(): r for r in rows for e in r.get("emails", [])}
        self._gitlab_id = {r["gitlab_user_id"]: r for r in rows if r.get("gitlab_user_id")}

    @classmethod
    def from_file(cls, path: str | Path) -> "Members":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_db_rows(cls, rows: list[tuple]) -> "Members":
        """MEMBERS_SQL 결과 -> members.json과 같은 모양."""
        return cls([{"member_id": r[0], "name": r[1], "gitlab_username": r[2], "gitlab_user_id": r[3],
                     "mm_username": r[4], "emails": list(r[5] or []), "is_active": r[6]} for r in rows])

    @staticmethod
    def _actor(row, gitlab=None, mm=None):
        if row is None:
            return {"member_id": None, "gitlab_username": gitlab, "mm_username": mm}
        return {"member_id": row["member_id"], "gitlab_username": row.get("gitlab_username"),
                "mm_username": row.get("mm_username")}

    def by_gitlab(self, username):
        return self._actor(self._gitlab.get(username), gitlab=username)

    def by_gitlab_id(self, user_id) -> int | None:
        """MR 웹훅의 author_id처럼 username 없이 숫자 ID만 올 때. 팀원이 아니면 None."""
        row = self._gitlab_id.get(user_id)
        return row["member_id"] if row else None

    def by_mm(self, username):
        return self._actor(self._mm.get(username), mm=username)

    def by_email(self, email):
        row = self._email.get((email or "").lower())
        return self._actor(row) if row else None


def dsn_from_env() -> str | None:
    host = os.getenv("POSTGRES_HOST")
    if not host:
        return None
    return (f"host={host} port={os.getenv('POSTGRES_PORT', '5432')} "
            f"dbname={os.getenv('POSTGRES_DB', 'sotong')} user={os.getenv('POSTGRES_USER', 'sotong')} "
            f"password={os.getenv('POSTGRES_PASSWORD', '')} connect_timeout=5")


def load_db(dsn: str) -> Members:
    import psycopg  # 파일만 쓰는 테스트에서는 psycopg가 없어도 되게

    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("""SELECT 1 FROM information_schema.columns
                       WHERE table_schema = current_schema() AND table_name = 'members'
                         AND column_name = 'emails'""")
        emails = "emails" if cur.fetchone() else "'[]'::jsonb"  # emails 칸이 없던 DB에서도 돌게
        cur.execute(MEMBERS_SQL.format(emails=emails))
        return Members.from_db_rows(cur.fetchall())


class MembersSource:
    """팀원 표를 들고 있다가 60초마다 다시 읽는다.
    다시 읽다 실패하면(DB 재시작 등) 직전 표로 계속 처리한다. 처음 읽기가 실패하면 예외 -> main이 5초 뒤 재시작."""

    def __init__(self, loader, refresh_seconds: int = REFRESH_SECONDS, clock=time.monotonic):
        self.loader, self.refresh, self.clock = loader, refresh_seconds, clock
        self.members = loader()
        self.loaded_at = clock()

    @classmethod
    def from_env(cls, members_path: str) -> "MembersSource":
        dsn = dsn_from_env()
        if dsn:
            log.info("팀원 표: DB에서 읽음 (%d초마다 다시 읽음)", REFRESH_SECONDS)
            return cls(lambda: load_db(dsn))
        log.info("팀원 표: %s (POSTGRES_HOST 없음)", members_path)
        return cls(lambda: Members.from_file(members_path), refresh_seconds=10**9)

    def get(self) -> Members:
        if self.clock() - self.loaded_at >= self.refresh:
            try:
                new = self.loader()
                if new.rows != self.members.rows:
                    log.info("팀원 표 바뀜: %d명", len(new.rows))
                self.members = new
            except Exception:
                log.exception("팀원 표 다시 읽기 실패, 직전 표로 계속")
            self.loaded_at = self.clock()
        return self.members
