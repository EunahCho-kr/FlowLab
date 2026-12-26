"""Flink <-> Postgres. 설정 읽기와 항목·이벤트 쓰기.

누가 무엇을 쓰나 (Kafka 명세 8장)
  - Flink(여기):  items, item_recipients, item_commits, events
  - 백엔드:       members, rules, detection_settings (설정 화면), item_actions (버튼)
  - Flink는 설정 테이블을 읽기만 한다. 60초마다 다시 읽어서 설정 화면에서 바꾼 값이 반영된다.

쓰기는 전부 멱등이다. 체크포인트에서 다시 시작하면 같은 이벤트를 또 처리하는데,
  items는 item_key, item_recipients는 (item, member), item_commits는 (item, sha),
  events는 dedup_key로 덮어쓰거나 건너뛴다. 그래서 같은 결과가 두 번 들어가지 않는다.

POSTGRES_HOST가 없으면 DB를 안 쓴다 (pytest, Kafka 없는 로컬 리플레이).
그때 설정은 config/*.json에서 읽고, gaps.events의 item.id는 null로 나간다.

행 만들기(*_row 함수)는 DB 없이 테스트할 수 있게 순수 함수로 둔다.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import gap_logic as gl

log = logging.getLogger("detector.store")

EVENT_NS = uuid.UUID("6b1d6f0e-3c1a-4f4e-9a65-2b7c1d0e5a10")  # 정규화와 같은 값 (event_id = uuid5(이것, dedup_key))
# kind별 대기 시간 (12/14 컨벤션 초안). DB detection_settings에 칸이 없으면 이 값을 쓴다
DEFAULT_THRESHOLDS = {f"{k}_wait_minutes": v for k, v in gl.DEFAULT_WAIT_MIN.items()}
REFRESH_SECONDS = 60


# ---------- 시각 ----------

def dt(ms: int | None) -> datetime | None:
    return None if ms is None else datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def dt_iso(iso: str | None) -> datetime | None:
    return None if not iso else datetime.fromisoformat(iso.replace("Z", "+00:00"))


def ms(d: datetime | None) -> int | None:
    return None if d is None else int(d.timestamp() * 1000)


# ---------- 행 만들기 (순수 함수) ----------

def item_row(item: dict, now: datetime) -> dict:
    """Flink 상태의 항목 하나 -> items 테이블 한 줄. 7개 kind가 같은 모양이다 (gap_logic._new_item)."""
    closed = item.get("closed") or {}
    by = closed.get("by") or {}
    target = item.get("target") or {}
    return {
        "item_key": item["item_key"],
        "project_id": int(item["item_key"].split(":")[1]),
        "kind": item["kind"], "subtype": item.get("subtype"), "status": item["status"],
        "title": item["title"], "summary": item.get("summary") or [],
        "actor_member_id": (item.get("actor") or {}).get("member_id"),
        "target_commit_sha": None, "target_mr_iid": target.get("mr_iid"),
        "target_branch": target.get("branch"), "files": item.get("files") or [],
        "spec_diff": None,
        "changed_at": dt(item["changed_at"]), "due_at": dt(item["due_at"]),
        "gap_at": dt(item.get("gap_at")), "resolved_at": dt(item.get("resolved_at")),
        "resolution_method": closed.get("method"), "resolution_signal": closed.get("signal"),
        "resolved_by_member_id": by.get("member_id"),
        "created_at": now, "updated_at": now,
    }


def recipient_rows(item: dict) -> list[dict]:
    return [{"member_id": r["member_id"], "reason": r["reason"], "role_code": r.get("role_code"),
             "acknowledged_at": dt(r.get("acked_at")), "dismissed_at": dt(r.get("dismissed_at"))}
            for r in item["recipients"]]


def commit_rows(item: dict) -> list[dict]:
    return []  # 12/14부터 항목은 커밋이 아니라 MR·이슈 단위라 item_commits를 안 쓴다


def event_row(e: dict, now: datetime) -> dict | None:
    """events.collab 메시지 -> events 테이블 한 줄. tick(1분 하트비트)은 저장하지 않는다."""
    if e.get("event_type") == "tick":
        return None
    try:
        event_id = str(uuid.UUID(str(e.get("event_id"))))
    except ValueError:  # 리플레이 샘플(e01 같은 짧은 id): 정규화와 같은 규칙으로 만든다
        event_id = str(uuid.uuid5(EVENT_NS, e["dedup_key"]))
    refs = e.get("refs") or {}
    return {
        "event_id": event_id,
        "dedup_key": e["dedup_key"],
        "schema_version": e.get("schema_version", 1),
        "source": e["source"],
        "event_type": e["event_type"],
        "project_id": e["project_id"],
        "actor_member_id": (e.get("actor") or {}).get("member_id"),
        "commit_sha": refs.get("commit_sha"),
        "branch": refs.get("branch"),
        "mr_iid": refs.get("mr_iid"),
        "issue_iid": refs.get("issue_iid"),
        "post_id": refs.get("post_id"),
        "data": e.get("data") or {},
        "occurred_at": dt_iso(e["occurred_at"]),
        "received_at": dt_iso(e.get("received_at") or e["occurred_at"]),
        "stored_at": now,
    }


def fill_item_ids(messages: list[dict], ids: dict[str, int]) -> None:
    """gaps.events 메시지에 DB id와 대시보드 경로를 채운다. 알림 버튼이 이 경로로 간다."""
    for m in messages:
        i = ids.get(m["item"]["item_key"])
        if i is not None:
            m["item"]["id"] = i
            m["item"]["dashboard_path"] = f"/items/{i}"


# ---------- 복구: DB 행 -> Flink 상태 (잡을 새로 올렸을 때) ----------

KINDS = {"review", "comment", "merge", "change", "mm", "issue", "unassigned", "issue_comment"}


def first_note_ids(cur, rows: list[dict]) -> dict[str, int]:
    """코멘트 항목마다 스레드 첫 코멘트의 note_id (events의 note_created, dedup_key gitlab:note:{id}).
    잡을 다시 올리면 상태에 적어 둔 note_id가 없어서 DB에서 채운다 (v2.4 코멘트 수정)."""
    want = {}
    for r in rows:
        parts = r["item_key"].split(":", 3)
        if len(parts) == 4:
            want[(r["project_id"], parts[3])] = r["item_key"]
    if not want:
        return {}
    cur.execute("""SELECT DISTINCT ON (project_id, data->>'discussion_id') project_id, data->>'discussion_id' AS disc,
                          dedup_key
                   FROM events WHERE event_type = 'note_created' AND data->>'discussion_id' = ANY(%s)
                   ORDER BY project_id, data->>'discussion_id', occurred_at, id""",
                ([d for _, d in want],))
    out = {}
    for row in cur.fetchall():
        key = want.get((row["project_id"], row["disc"]))
        tail = (row["dedup_key"] or "").rsplit(":", 1)[-1]
        if key and tail.isdigit():
            out[key] = int(tail)
    return out


def item_from_db(row: dict, recipients: list[dict], members: list[dict]) -> dict | None:
    """item_row·recipient_rows의 반대. DB에 남은 열린 항목을 슬롯 상태 모양으로 되돌린다.
    돌려주는 것: {"slot": 슬롯 키, "item": 항목}. 옛 형식(12/14 전) 항목은 None."""
    by_id = {m["member_id"]: m for m in members}
    key, kind = row["item_key"], row["kind"]
    parts = key.split(":")
    if kind not in KINDS or parts[0] != kind:
        return None
    if kind == "change" and not (len(parts) == 4 and parts[2].isdigit() and parts[3].isdigit()):
        return None  # 옛 변경 항목 change:{p}:{규칙}:{sha}
    issue_iid = int(parts[2]) if kind in ("issue", "unassigned", "issue_comment") else \
        (int(parts[3][2:]) if kind == "mm" and parts[3].startswith("is") else None)
    mr_iid = row.get("target_mr_iid")
    if mr_iid is None and kind in ("review", "comment", "merge", "change"):
        mr_iid = int(parts[2])
    target = {"mr_iid": mr_iid, "issue_iid": issue_iid if issue_iid is not None
              else gl.issue_of_branch(row.get("target_branch")),
              "branch": row.get("target_branch"), "url": None}
    item = {
        "item_key": key, "kind": kind, "subtype": row.get("subtype"), "status": row["status"],
        "title": row["title"], "summary": row.get("summary") or [], "files": row.get("files") or [],
        "actor": gl.person(by_id.get(row["actor_member_id"]), row["actor_member_id"]),
        "recipients": [{**gl.person(by_id.get(r["member_id"]), r["member_id"]), "reason": r["reason"],
                        "role_code": r.get("role_code"), "acked_at": ms(r.get("acknowledged_at")),
                        "dismissed": r.get("dismissed_at") is not None,
                        "dismissed_at": ms(r.get("dismissed_at"))} for r in recipients],
        "target": target,
        "changed_at": ms(row["changed_at"]), "due_at": ms(row["due_at"]), "gap_at": ms(row.get("gap_at")),
    }
    slot = gl.slot_of_key(key, lambda _iid: row.get("target_branch"))
    return {"slot": slot, "item": item} if slot else None


# ---------- 프로젝트별 팀원 (v0.4, ERD project_members · project_member_roles) ----------

def project_members_from_rows(rows) -> dict:
    """(project_id, member_id, [role_code…] | None) 행들 -> {project_id: {member_id: [role_code…] | None}}.
    역할이 None이면 project_member_roles 테이블이 아직 없다는 뜻 -> 사람의 공통 역할(member_roles)을 쓴다."""
    out: dict = {}
    for pid, mid, roles in rows:
        out.setdefault(pid, {})[mid] = None if roles is None else list(roles)
    return out


_warned_empty: set = set()

# 정규화가 member_id를 채우는 data 칸 (normalize.py). 하나짜리와 목록
_ID_ONE = ("author_member_id", "mr_author_member_id", "issue_author_member_id")
_ID_LIST = ("reviewers", "approved_by", "assignees", "issue_assignees")


def project_view(event: dict, cfg: dict) -> dict:
    """이벤트를 그 프로젝트 기준으로 다시 본다: 그 프로젝트 팀원이 아닌 사람의 member_id를 지운다.
    정규화가 팀원이 아닌 계정(봇·CI)을 None으로 두는 것과 같아서, gap_logic은 그대로 두고
    "다른 프로젝트 사람은 이 프로젝트에서 봇처럼"이 된다 (리뷰어로 지정돼도 항목이 안 생김 등).
    events 테이블에는 원래 이벤트(전체 팀원 기준)가 그대로 쌓인다. 이건 판정에 넘길 때만."""
    pm = cfg.get("project_members")
    if pm is None:
        return event
    ids = pm.get(event.get("project_id"), {})
    keep = lambda i: i if i in ids else None  # noqa: E731
    d = dict(event.get("data") or {})
    for k in _ID_ONE:
        if d.get(k) is not None:
            d[k] = keep(d[k])
    for k in _ID_LIST:
        if d.get(k):
            d[k] = [i for i in d[k] if i in ids]
    actor = dict(event.get("actor") or {})
    if actor.get("member_id") is not None:
        actor["member_id"] = keep(actor["member_id"])
    return {**event, "data": d, "actor": actor}


def members_for(cfg: dict, project_id) -> list[dict]:
    """그 프로젝트의 팀원 표. 판정(gap_logic)에는 project_view로 거른 이벤트와 이걸 같이 넘긴다.
    - 그 프로젝트 팀원만 남는다 -> MM 멘션·담당자 없는 이슈(팀 전체)·리뷰어 필요 후보가 그 프로젝트 팀원으로
    - roles는 그 프로젝트에서의 역할로 바꿔 끼운다 -> 리뷰어 필요 규칙(공통)을 프로젝트별 역할로 본다
    project_members 테이블이 없으면(마이그레이션 전, JSON 설정) 전체 팀원 그대로."""
    pm = cfg.get("project_members")
    if pm is None:
        return cfg["members"]
    roles = pm.get(project_id, {})
    if not roles and project_id not in _warned_empty:
        _warned_empty.add(project_id)
        log.warning("project_members가 비어 있는 프로젝트라 항목을 안 만든다: %s", project_id)
    return [{**m, "roles": m.get("roles", []) if roles[m["member_id"]] is None else roles[m["member_id"]]}
            for m in cfg["members"] if m["member_id"] in roles]


# ---------- 설정: JSON 파일 (DB 없을 때) ----------

def load_json_config(config_dir: str) -> dict:
    d = Path(config_dir)
    read = lambda name: json.loads((d / name).read_text(encoding="utf-8"))
    return {"members": read("members.json"), "rules": read("rules.json"),
            "thresholds": {**DEFAULT_THRESHOLDS, **read("thresholds.json")}, "projects": None,
            "project_members": None}


# ---------- DB ----------

def dsn_from_env() -> str | None:
    host = os.getenv("POSTGRES_HOST")
    if not host:
        return None
    return (f"host={host} port={os.getenv('POSTGRES_PORT', '5432')} "
            f"dbname={os.getenv('POSTGRES_DB', 'sotong')} user={os.getenv('POSTGRES_USER', 'sotong')} "
            f"password={os.getenv('POSTGRES_PASSWORD', '')} connect_timeout=5")


ITEM_COLS = ["item_key", "project_id", "kind", "subtype", "status", "title", "summary",
             "actor_member_id", "target_commit_sha", "target_mr_iid", "target_branch", "files",
             "spec_diff", "changed_at", "due_at", "gap_at", "resolved_at", "resolution_method",
             "resolution_signal", "resolved_by_member_id", "created_at", "updated_at"]
# 처음 만든 뒤 바뀔 수 있는 칸. created_at·item_key·kind·actor·changed_at·due_at은 그대로 둔다
ITEM_UPDATE = ["status", "subtype", "title", "summary",  # subtype: v2.4 코멘트 머리말 고침([질문]→[제안])
                "target_mr_iid", "files", "gap_at", "resolved_at",
               "resolution_method", "resolution_signal", "resolved_by_member_id", "updated_at"]
EVENT_COLS = ["event_id", "dedup_key", "schema_version", "source", "event_type", "project_id",
              "actor_member_id", "commit_sha", "branch", "mr_iid", "issue_iid", "post_id",
              "data", "occurred_at", "received_at", "stored_at"]
JSON_COLS = {"summary", "files", "spec_diff", "data"}


class Store:
    """연결 하나를 들고 있는다. 연결이 끊기면 한 번 다시 붙고 재시도한다 (Postgres 재시작 대비).
    그래도 실패하면 예외를 그대로 올려서 Flink가 잡을 재시작하게 둔다 (체크포인트부터 다시 = 멱등 쓰기)."""

    def __init__(self, dsn: str):
        import psycopg  # DB를 안 쓰는 테스트에서는 psycopg가 없어도 되게

        self._psycopg = psycopg
        self.dsn = dsn
        self.conn = None
        self.columns: dict[str, set[str]] = {}

    # --- 연결 ---

    def _connect(self):
        self.conn = self._psycopg.connect(self.dsn, autocommit=True)
        self._load_columns(self.conn)

    def _load_columns(self, conn):
        """members.emails, item_recipients.dismissed_at처럼 나중에 생긴 칸이 있는지 본다.
        설정을 다시 읽을 때마다 같이 봐서, 잡을 다시 올리지 않아도 마이그레이션 뒤 60초 안에 반영된다."""
        with conn.cursor() as cur:
            cur.execute("""SELECT table_name, column_name FROM information_schema.columns
                           WHERE table_schema = current_schema()
                             AND table_name IN ('members', 'item_recipients', 'detection_settings',
                                                'project_members', 'project_member_roles')""")
            columns = {}
            for t, c in cur.fetchall():
                columns.setdefault(t, set()).add(c)
        self.columns = columns

    def _run(self, fn):
        for attempt in (1, 2):
            try:
                if self.conn is None or self.conn.closed:
                    self._connect()
                return fn(self.conn)
            except self._psycopg.OperationalError:
                self.conn = None
                if attempt == 2:
                    raise
                time.sleep(1)

    def _adapt(self, row: dict) -> dict:
        Json = self._psycopg.types.json.Jsonb
        return {k: (Json(v) if k in JSON_COLS and v is not None else v) for k, v in row.items()}

    def has_column(self, table, col) -> bool:
        return col in self.columns.get(table, set())

    # --- 설정 읽기 ---

    def load_config(self) -> dict:
        def q(conn):
            self._load_columns(conn)
            with conn.cursor() as cur:
                emails = ", m.emails" if self.has_column("members", "emails") else ""
                cur.execute(f"""
                    SELECT m.id, m.name, m.gitlab_username, m.gitlab_user_id, m.mm_username,
                           m.is_active, COALESCE(array_agg(mr.role_code ORDER BY mr.id)
                                                 FILTER (WHERE mr.role_code IS NOT NULL), '{{}}'){emails}
                    FROM members m LEFT JOIN member_roles mr ON mr.member_id = m.id
                    GROUP BY m.id ORDER BY m.id""")
                members = [{"member_id": r[0], "name": r[1], "gitlab_username": r[2],
                            "gitlab_user_id": r[3], "mm_username": r[4], "is_active": r[5],
                            "roles": list(r[6]), "emails": list(r[7]) if emails else []}
                           for r in cur.fetchall()]
                cur.execute("""
                    SELECT r.id, r.patterns, r.subtype, r.notify_all, r.include_recent_worker,
                           r.notice_text, r.enabled,
                           COALESCE(array_agg(rr.role_code ORDER BY rr.id)
                                    FILTER (WHERE rr.role_code IS NOT NULL), '{}')
                    FROM rules r LEFT JOIN rule_roles rr ON rr.rule_id = r.id
                    GROUP BY r.id ORDER BY r.sort_order, r.id""")
                rules = [{"id": r[0], "patterns": r[1], "subtype": r[2], "notify_all": r[3],
                          "include_recent_worker": r[4], "notice_text": r[5], "enabled": r[6],
                          "notify_roles": list(r[7])} for r in cur.fetchall()]
                # 은아가 칸을 추가하기 전이면(comment_wait_minutes 등) 그 칸만 기본값으로
                cols = [c for c in DEFAULT_THRESHOLDS if self.has_column("detection_settings", c)]
                row = None
                if cols:
                    cur.execute(f"SELECT {', '.join(cols)} FROM detection_settings WHERE id = 1")
                    row = cur.fetchone()
                thresholds = {**DEFAULT_THRESHOLDS, **(dict(zip(cols, row)) if row else {})}
                cur.execute("SELECT id FROM projects")
                projects = {r[0] for r in cur.fetchall()}
                project_members = None  # 테이블이 없으면(v0.4 마이그레이션 전) 전체 팀원
                if self.has_column("project_members", "member_id"):
                    roles = ("COALESCE(array_agg(pmr.role_code ORDER BY pmr.role_code) "
                             "FILTER (WHERE pmr.role_code IS NOT NULL), '{}')"
                             if self.has_column("project_member_roles", "role_code") else "NULL::text[]")
                    join = ("LEFT JOIN project_member_roles pmr ON pmr.project_member_id = pm.id"
                            if self.has_column("project_member_roles", "role_code") else "")
                    cur.execute(f"""SELECT pm.project_id, pm.member_id, {roles}
                                    FROM project_members pm {join}
                                    GROUP BY pm.id ORDER BY pm.id""")
                    project_members = project_members_from_rows(cur.fetchall())
            return {"members": members, "rules": rules, "thresholds": thresholds, "projects": projects,
                    "project_members": project_members}

        return self._run(q)

    # --- 쓰기 ---

    def upsert_items(self, items: list[dict], cfg: dict) -> dict[str, int]:
        """항목들을 저장하고 {item_key: id}를 돌려준다. 항목 하나 = 트랜잭션 하나
        (items + item_recipients + item_commits가 같이 들어가거나 같이 안 들어간다)."""
        known_members = {m["member_id"] for m in cfg["members"]}
        projects = cfg["projects"]
        now = datetime.now(timezone.utc)
        ids = {}

        def one(conn, item):
            row = item_row(item, now)
            if projects is not None and row["project_id"] not in projects:
                log.warning("projects에 없는 프로젝트라 저장 안 함: %s", row["item_key"])
                return None
            if row["actor_member_id"] not in known_members:
                log.warning("members에 없는 사람이라 저장 안 함: %s", row["item_key"])
                return None
            if row["resolved_by_member_id"] not in known_members:
                row["resolved_by_member_id"] = None
            row = self._adapt(row)
            sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in ITEM_UPDATE)
            with conn.transaction(), conn.cursor() as cur:
                cur.execute(f"""INSERT INTO items ({', '.join(ITEM_COLS)})
                                VALUES ({', '.join('%(' + c + ')s' for c in ITEM_COLS)})
                                ON CONFLICT (item_key) DO UPDATE SET {sets}
                                RETURNING id""", row)
                item_id = cur.fetchone()[0]
                for r in recipient_rows(item):
                    if r["member_id"] not in known_members:
                        continue
                    cols = ["item_id", "member_id", "reason", "role_code", "acknowledged_at"]
                    upd = ["acknowledged_at"]
                    for extra in ("dismissed_at",):  # 칸이 있을 때만 같이 쓴다
                        if self.has_column("item_recipients", extra):
                            cols.append(extra)
                            upd.append(extra)
                    cur.execute(f"""INSERT INTO item_recipients ({', '.join(cols)})
                                    VALUES ({', '.join('%(' + c + ')s' for c in cols)})
                                    ON CONFLICT (item_id, member_id) DO UPDATE SET
                                    {', '.join(f'{c} = EXCLUDED.{c}' for c in upd)}""",
                                {**r, "item_id": item_id})
                for c in commit_rows(item):
                    cur.execute("""INSERT INTO item_commits (item_id, commit_sha, added_at)
                                   VALUES (%(item_id)s, %(commit_sha)s, %(added_at)s)
                                   ON CONFLICT (item_id, commit_sha) DO NOTHING""",
                                {**c, "item_id": item_id})
            return item_id

        for item in items:
            item_id = self._run(lambda conn: one(conn, item))
            if item_id is not None:
                ids[item["item_key"]] = item_id
        return ids

    def load_open_items(self, cfg: dict) -> list[dict]:
        """잡을 새로 올렸을 때 슬롯 상태로 되돌릴 대기·정체 항목들 (12/14 형식만)."""
        dismissed = ", r.dismissed_at" if self.has_column("item_recipients", "dismissed_at") else ", NULL"

        def q(conn):
            with conn.cursor(row_factory=self._psycopg.rows.dict_row) as cur:
                cur.execute("""
                    SELECT id, item_key, project_id, kind, subtype, status, title, summary,
                           actor_member_id, target_mr_iid, target_branch, files,
                           changed_at, due_at, gap_at
                    FROM items WHERE status IN ('waiting', 'gap') ORDER BY changed_at, id""")
                rows = cur.fetchall()
                if not rows:
                    return []
                cur.execute(f"""SELECT r.item_id, r.member_id, r.reason, r.role_code,
                                       r.acknowledged_at{dismissed} AS dismissed_at
                                FROM item_recipients r WHERE r.item_id = ANY(%s) ORDER BY r.id""",
                            ([r["id"] for r in rows],))
                rcpts = cur.fetchall()
                openers = first_note_ids(cur, [r for r in rows if r["kind"] in ("comment", "issue_comment")])
            out = []
            for r in rows:
                got = item_from_db(r, [x for x in rcpts if x["item_id"] == r["id"]], cfg["members"])
                if got is not None:
                    if r["item_key"] in openers:  # v2.4: 고친 코멘트가 이 항목을 연 코멘트인지 알아보려고
                        got["item"]["note_id"] = openers[r["item_key"]]
                    out.append(got)
            return out

        return self._run(q)

    def insert_event(self, e: dict, cfg: dict) -> bool:
        row = event_row(e, datetime.now(timezone.utc))
        if row is None:
            return False
        if cfg["projects"] is not None and row["project_id"] not in cfg["projects"]:
            log.warning("projects에 없는 프로젝트라 이벤트 저장 안 함: %s", row["dedup_key"])
            return False
        if row["actor_member_id"] not in {m["member_id"] for m in cfg["members"]}:
            row["actor_member_id"] = None
        row = self._adapt(row)

        def q(conn):
            with conn.cursor() as cur:
                # dedup_key·event_id 둘 다 unique라 대상 없이 DO NOTHING (다시 처리해도 한 줄)
                cur.execute(f"""INSERT INTO events ({', '.join(EVENT_COLS)})
                                VALUES ({', '.join('%(' + c + ')s' for c in EVENT_COLS)})
                                ON CONFLICT DO NOTHING""", row)
                return cur.rowcount == 1

        return self._run(q)


class Config:
    """설정을 들고 있다가 60초마다 다시 읽는다 (DB일 때만). 연산자마다 하나씩 만든다.
    다시 읽다 실패하면 직전 설정으로 계속 간다. 처음 읽기가 실패하면 예외 -> 잡 재시작."""

    def __init__(self, config_dir: str):
        dsn = dsn_from_env()
        self.store = Store(dsn) if dsn else None
        self.config_dir = config_dir
        self.loaded_at = 0.0
        self.cfg = None
        self.get()

    def get(self) -> dict:
        if self.cfg is not None and (self.store is None or time.monotonic() - self.loaded_at < REFRESH_SECONDS):
            return self.cfg
        try:
            self.cfg = self.store.load_config() if self.store else load_json_config(self.config_dir)
        except Exception:
            if self.cfg is None:
                raise
            log.exception("설정 다시 읽기 실패, 직전 설정으로 계속")
        self.loaded_at = time.monotonic()
        return self.cfg
