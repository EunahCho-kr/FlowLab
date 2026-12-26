"""논의 문서(docs) 만들기: events(행동 기록) -> docs(사람이 읽는 단위) + 키워드·임베딩 (명세 F1302·F1303).

감지 잡 안에서 이벤트가 저장된 직후에 돈다 (detector.DocBuilder). 이벤트 하나가 오면
  1. 그 이벤트가 속한 문서 키를 정한다 (doc_key_of)
  2. events 테이블에서 그 문서에 해당하는 이벤트를 다시 읽어 문서를 통째로 만든다 (build_doc)
     -> 스레드에 답글이 달리면 스레드 문서의 본문·상태가 바뀐다. 같은 이벤트가 다시 와도 결과가 같다
  3. 내용 해시(content_hash)가 같으면 아무것도 안 바꾼다. 다르면 갱신하고 updated_at을 바꾼다
  4. 바뀐 문서만 키워드를 다시 뽑고, 제목+본문이 바뀐 경우에만 임베딩을 다시 만든다 (외부 API 호출 줄이기)
  5. 임베딩 API가 실패해도 문서는 저장된다. embedding이 NULL인 문서는 Airflow embed_retry가 다시 만든다

외부 호출은 표준 라이브러리(urllib)로 한다. Flink 이미지에 requests가 없어서.

손으로 전체 다시 만들기 (처음 한 번, 또는 규칙을 바꾼 뒤):
  MSYS_NO_PATHCONV=1 docker compose exec taskmanager python /opt/flink/usrlib/docs.py --rebuild
임베딩이 빈 문서만 다시 만들기 (Airflow embed_retry도 이걸 쓴다):
  MSYS_NO_PATHCONV=1 docker compose exec taskmanager python /opt/flink/usrlib/docs.py --retry-embeddings
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import urllib.request
from collections import Counter
from datetime import datetime, timezone

log = logging.getLogger("docs")

MR_EVENTS = ("mr_opened", "mr_updated", "mr_approved", "mr_unapproved", "mr_merged", "mr_closed")
FILES_MAX = 200  # MR 문서에 담는 바뀐 파일 수
BRANCH_ISSUE = re.compile(r"^(?:[^/]+/)?(\d+)-")  # feature/12-gap-api -> 12 (gap_logic.issue_of_branch와 같은 규칙)
TITLE_MAX = 80
KEYWORDS_MAX = 12
EMBED_INPUT_MAX = 6000  # 글자. 임베딩 모델 입력 한도 안쪽으로 자른다
PREFIX_TAG = re.compile(r"^\s*[*_>\s]*\\?\[(필수|질문|제안)\\?\]\s*")


# ---------- 1. 이벤트 -> 문서 키 ----------

def doc_key_of(e: dict) -> str | None:
    """events.collab 메시지(또는 events 행)가 바꾸는 문서. 문서와 상관없는 이벤트(push·commit·tick)는 None."""
    et, p, d = e.get("event_type"), e.get("project_id"), e.get("data") or {}
    refs = e.get("refs") or {}
    if et in ("note_created", "note_updated"):  # 12/20: 고친 코멘트도 그 스레드 문서를 다시 만든다
        if d.get("system") or d.get("noteable_type") not in ("MergeRequest", "Issue") or not d.get("discussion_id"):
            return None
        return f"thread:{p}:{d['discussion_id']}"
    if et in MR_EVENTS:
        return f"mr:{p}:{d.get('iid')}"
    if et == "issue_changed":
        return f"issue:{p}:{d.get('iid')}"
    if et == "mm_message":
        post = refs.get("post_id") or e.get("post_id")
        return f"mm:{post}" if post else None
    return None


# ---------- 2. 이벤트들 -> 문서 (순수 함수) ----------

def _first_line(text: str, n: int = TITLE_MAX) -> str:
    line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    return line if len(line) <= n else line[: n - 1] + "…"


def _note_text(d: dict) -> str:
    return (d.get("body") or d.get("body_preview") or "").strip()


def _ts(row) -> str:
    v = row["occurred_at"]
    return v.isoformat() if hasattr(v, "isoformat") else str(v)


def hash_of(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False, default=str).encode()).hexdigest()


def mr_meta(rows: list[dict], files: list[str] | None) -> dict:
    """MR 문서의 추가 정보. 브랜치·머지 시각·연결 이슈(브랜치 이름의 번호)·바뀐 파일."""
    d = rows[-1]["data"]
    branch = next((r["data"].get("source_branch") for r in reversed(rows) if r["data"].get("source_branch")), None)
    merged = [r for r in rows if r["event_type"] == "mr_merged" or r["data"].get("state") == "merged"]
    m = BRANCH_ISSUE.match(branch or "")
    return {"source_branch": branch, "target_branch": d.get("target_branch"),
            "merged_at": _ts(merged[-1]) if merged else None,
            "linked_issue_iid": int(m.group(1)) if m else None,
            "files": sorted(files or [])[:FILES_MAX]}


def build_doc(doc_key: str, rows: list[dict], files: list[str] | None = None) -> dict | None:
    """rows = 그 문서에 해당하는 events 행들 (occurred_at 순). 행이 없으면 None.
    files = MR 문서일 때 그 브랜치 커밋들이 바꾼 파일 (DocStore.branch_files)."""
    if not rows:
        return None
    kind, rest = doc_key.split(":", 1)
    rows = sorted(rows, key=lambda r: (_ts(r), str(r.get("received_at") or "")))
    first, last = rows[0], rows[-1]
    doc = {"doc_key": doc_key, "kind": kind, "project_id": first["project_id"], "mr_iid": None, "issue_iid": None,
           "discussion_id": None, "post_id": None, "url": None, "note_count": 0, "prefix": None,
           "created_at": first["occurred_at"], "meta": {}}

    if kind == "thread":
        d0 = first["data"]
        notes = [_note_text(r["data"]) for r in rows]
        mr = d0.get("noteable_type") == "MergeRequest"
        doc.update(
            mr_iid=d0.get("noteable_iid") if mr else None,
            issue_iid=None if mr else d0.get("noteable_iid"),
            discussion_id=d0.get("discussion_id"),
            title=_first_line(PREFIX_TAG.sub("", notes[0])),
            body="\n\n".join(n for n in notes if n),
            author_member_id=first.get("actor_member_id"),
            state="resolved" if any(r["data"].get("resolved_mark") for r in rows[1:]) else "open",
            url=d0.get("issue_url"),
            note_count=len(rows),
            prefix=d0.get("prefix"),
        )
    elif kind in ("mr", "issue"):
        d = last["data"]  # 가장 최근 모습
        # 12/14 전 이벤트에는 제목·설명이 안 실려 있다. 비어 있으면 그 전 이벤트 중 값이 있는 가장 최근 것을 쓴다
        title = next((r["data"].get("title") for r in reversed(rows) if r["data"].get("title")), "") or ""
        desc = next((r["data"].get("description") for r in reversed(rows) if r["data"].get("description")), "") or ""
        doc.update(
            mr_iid=d.get("iid") if kind == "mr" else None,
            issue_iid=d.get("iid") if kind == "issue" else None,
            title=title,
            body="\n\n".join(x for x in (title, desc.strip()) if x),
            author_member_id=d.get("author_member_id"),
            state=d.get("state"),
            url=d.get("url"),
            meta=mr_meta(rows, files) if kind == "mr" else {},
        )
    elif kind == "mm":
        text = (first["data"].get("text") or "").strip()
        doc.update(post_id=rest, title=_first_line(text), body=text,
                   author_member_id=first.get("actor_member_id"), state=None)
    else:
        return None

    doc["text_hash"] = hash_of(doc["title"], doc["body"])
    doc["content_hash"] = hash_of(doc["text_hash"], doc["state"], doc["note_count"], doc["prefix"],
                                  doc["author_member_id"], doc["url"], doc["meta"])
    return doc


# ---------- 3. 키워드 ----------

FILE_PATH = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.(?:py|js|ts|vue|json|ya?ml|md|sql|toml|txt|env|html|css|sh))\b")
API_PATH = re.compile(r"(?<![\w])(/api/[\w/{}:.-]+)")
BACKTICK = re.compile(r"`([^`\n]{2,40})`")


def code_keywords(text: str) -> list[str]:
    """파일 경로·API 경로·백틱 코드. 형태소 분석으로는 깨지는 것들이라 정규식으로 먼저 뽑는다."""
    found = []
    for pat in (API_PATH, FILE_PATH, BACKTICK):
        found += [m.strip().rstrip(".,)") for m in pat.findall(text or "")]
    return list(dict.fromkeys(f for f in found if f))


def nouns_from_analyze(resp: dict, top: int = 8) -> list[str]:
    """ES _analyze(explain=true, nori_tokenizer) 응답에서 일반·고유명사(NNG·NNP) 두 글자 이상을 많이 나온 순으로."""
    tokens = ((resp.get("detail") or {}).get("tokenizer") or {}).get("tokens") or []
    nouns = [t["token"] for t in tokens
             if str(t.get("leftPOS", "")).startswith(("NNG", "NNP")) and len(t["token"]) >= 2]
    return [w for w, _ in Counter(nouns).most_common(top)]


def merge_keywords(code: list[str], nouns: list[str]) -> list[str]:
    return list(dict.fromkeys(code + nouns))[:KEYWORDS_MAX]


# ---------- 외부 호출 (실패하면 None) ----------

def _post_json(url: str, body: dict, headers: dict | None = None, timeout: float = 10):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


class Enricher:
    """키워드(nori)와 임베딩(GMS). 설정이 없거나 실패하면 그 부분만 비운다."""

    def __init__(self, es_url=None, gms_key=None, gms_base=None, model=None):
        self.es_url = es_url if es_url is not None else os.getenv("ES_URL", "")
        self.gms_key = gms_key if gms_key is not None else os.getenv("GMS_KEY", "")
        self.gms_base = (gms_base or os.getenv("GMS_BASE_URL", "https://gms.ssafy.io/gmsapi/api.openai.com/v1")).rstrip("/")
        self.model = model or os.getenv("EMBED_MODEL", "text-embedding-3-small")

    def keywords(self, text: str) -> list[str]:
        code = code_keywords(text)
        nouns = []
        if self.es_url and text:
            try:
                nouns = nouns_from_analyze(_post_json(f"{self.es_url}/_analyze",
                                                      {"tokenizer": "nori_tokenizer", "text": text[:5000],
                                                       "explain": True}))
            except Exception as ex:  # ES가 없어도 코드 키워드는 남긴다
                log.warning("nori 분석 실패: %s", ex)
        return merge_keywords(code, nouns)

    def embedding(self, text: str) -> list[float] | None:
        if not self.gms_key or not text:
            return None
        try:
            r = _post_json(f"{self.gms_base}/embeddings", {"model": self.model, "input": text[:EMBED_INPUT_MAX]},
                           headers={"Authorization": f"Bearer {self.gms_key}"}, timeout=15)
            return r["data"][0]["embedding"]
        except Exception as ex:
            log.warning("임베딩 실패 (문서는 저장, 나중에 다시): %s", ex)
            return None


MIN_TEXT = 10  # 이보다 짧은 글(제목·본문이 비었거나 "오" 같은 한 글자)은 임베딩·추천에서 뺀다


def meaningful(title: str, body: str) -> bool:
    """임베딩할 만한 글인가. 빈 글끼리는 임베딩이 같아서 서로를 "비슷해요"로 추천한다 (12/18 발견)."""
    return len(" ".join(f"{title} {body}".split())) >= MIN_TEXT


def vector_literal(v: list[float] | None) -> str | None:
    return None if v is None else "[" + ",".join(f"{x:.7f}" for x in v) + "]"


# ---------- DB ----------

DOC_COLS = ["doc_key", "project_id", "kind", "mr_iid", "issue_iid", "discussion_id", "post_id", "title", "body",
            "author_member_id", "state", "url", "note_count", "prefix", "created_at", "content_hash", "meta"]

ROWS_SQL = {
    # 12/20: 고친 코멘트는 마지막 수정본(note_updated)의 data를 쓴다. 순서는 처음 단 시각 그대로
    "thread": """SELECT c.*, u.data AS edited_data FROM events c
                 LEFT JOIN LATERAL (SELECT e.data FROM events e WHERE e.event_type = 'note_updated'
                                    AND e.project_id = c.project_id AND e.dedup_key LIKE c.dedup_key || ':edit:%%'
                                    ORDER BY e.occurred_at DESC, e.id DESC LIMIT 1) u ON true
                 WHERE c.event_type = 'note_created' AND c.project_id = %s
                 AND c.data->>'discussion_id' = %s ORDER BY c.occurred_at, c.id""",
    "mr": """SELECT * FROM events WHERE event_type = ANY(%s) AND project_id = %s AND (data->>'iid')::int = %s
             ORDER BY occurred_at, id""",
    "issue": """SELECT * FROM events WHERE event_type = 'issue_changed' AND project_id = %s
                AND (data->>'iid')::int = %s ORDER BY occurred_at, id""",
    "mm": "SELECT * FROM events WHERE event_type = 'mm_message' AND post_id = %s ORDER BY occurred_at, id",
}


def apply_edit(row: dict) -> dict:
    """스레드 행에 마지막 수정본이 있으면 data를 그걸로 (본문·머리말). 나머지(시각·작성자)는 처음 단 그대로."""
    row = dict(row)
    edited = row.pop("edited_data", None)
    if edited:
        row["data"] = edited
    return row


class DocStore:
    def __init__(self, dsn: str, enricher: Enricher | None = None):
        import psycopg
        from psycopg.rows import dict_row
        self._psycopg, self._dict_row = psycopg, dict_row
        self.dsn = dsn
        self.conn = None
        self.enricher = enricher or Enricher()

    def _run(self, fn):
        for attempt in (1, 2):  # 연결이 끊겼으면 한 번 다시 붙는다 (store.Store와 같은 방식)
            try:
                if self.conn is None or self.conn.closed:
                    self.conn = self._psycopg.connect(self.dsn, autocommit=True, row_factory=self._dict_row)
                return fn(self.conn)
            except self._psycopg.OperationalError:
                self.conn = None
                if attempt == 2:
                    raise

    def rows_for(self, doc_key: str) -> list[dict]:
        kind, rest = doc_key.split(":", 1)
        if kind == "mm":
            args = (rest,)
        else:
            p, x = rest.split(":", 1)
            args = (int(p), x) if kind == "thread" else \
                (list(MR_EVENTS), int(p), int(x)) if kind == "mr" else (int(p), int(x))
        rows = self._run(lambda c: c.execute(ROWS_SQL[kind], args).fetchall())
        return [apply_edit(r) for r in rows] if kind == "thread" else rows

    def branch_files(self, project_id, branch: str | None) -> list[str]:
        """그 브랜치 커밋들이 바꾼 파일. 머지 커밋("Merge branch …")은 이미 센 파일을 또 싣으므로 뺀다."""
        if not branch:
            return []
        rows = self._run(lambda c: c.execute(
            """SELECT data->'files' AS f FROM events
               WHERE event_type = 'commit' AND project_id = %s AND branch = %s
                 AND coalesce(data->>'message', '') NOT LIKE 'Merge branch%%'""", (project_id, branch)).fetchall())
        out = set()
        for r in rows:
            f = r["f"] or {}
            out.update(f.get("added", []) + f.get("modified", []) + f.get("removed", []))
        return sorted(out)

    def keys_for_event(self, e: dict) -> list[str]:
        """이벤트 하나가 바꾸는 문서들. 커밋은 그 브랜치의 MR 문서(바뀐 파일 목록)를 바꾼다."""
        key = doc_key_of(e)
        if key:
            return [key]
        branch = (e.get("refs") or {}).get("branch")
        if e.get("event_type") == "commit" and branch:
            rows = self._run(lambda c: c.execute(
                "SELECT doc_key FROM docs WHERE kind = 'mr' AND project_id = %s AND meta->>'source_branch' = %s",
                (e["project_id"], branch)).fetchall())
            return [r["doc_key"] for r in rows]
        return []

    def upsert(self, doc: dict) -> dict | None:
        """바뀌었으면 {id, old_text_hash}, 그대로면 None."""
        cols = ", ".join(DOC_COLS)
        vals = ", ".join(f"%({c})s" for c in DOC_COLS)
        sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in DOC_COLS if c not in ("doc_key", "created_at"))
        sql = f"""
            WITH old AS (SELECT text_hash FROM docs WHERE doc_key = %(doc_key)s)
            INSERT INTO docs ({cols}, updated_at) VALUES ({vals}, now())
            ON CONFLICT (doc_key) DO UPDATE SET {sets}, updated_at = now()
              WHERE docs.content_hash IS DISTINCT FROM EXCLUDED.content_hash
            RETURNING id, (SELECT text_hash FROM old) AS old_text_hash"""
        from psycopg.types.json import Jsonb
        return self._run(lambda c: c.execute(sql, {**doc, "meta": Jsonb(doc["meta"])}).fetchone())

    def save_enrichment(self, doc_id: int, keywords: list[str], embedding: list[float] | None,
                        text_hash: str | None, embed_changed: bool):
        if embed_changed:  # 본문이 바뀌었으면 예전 임베딩은 틀린 값이다: 새 값(실패면 NULL)으로 바꾼다
            sql = """UPDATE docs SET keywords = %s, embedding = %s::vector, text_hash = %s,
                     processed_at = now(), updated_at = now() WHERE id = %s"""
            args = (keywords, vector_literal(embedding), text_hash if embedding is not None else None, doc_id)
        else:
            sql = "UPDATE docs SET keywords = %s, processed_at = now(), updated_at = now() WHERE id = %s"
            args = (keywords, doc_id)
        self._run(lambda c: c.execute(sql, args))

    def process(self, doc_key: str) -> str:
        """문서 하나를 다시 만든다. 돌려주는 값: created / updated / unchanged / empty."""
        rows = self.rows_for(doc_key)
        files = None
        if doc_key.startswith("mr:") and rows:
            branch = next((r["data"].get("source_branch") for r in reversed(rows) if r["data"].get("source_branch")), None)
            files = self.branch_files(rows[0]["project_id"], branch)
        doc = build_doc(doc_key, rows, files)
        if doc is None:
            return "empty"
        got = self.upsert(doc)
        if got is None:
            return "unchanged"
        embed_changed = got["old_text_hash"] != doc["text_hash"]
        text = f"{doc['title']}\n\n{doc['body']}"
        emb = self.enricher.embedding(text) if embed_changed and meaningful(doc["title"], doc["body"]) else None
        self.save_enrichment(got["id"], self.enricher.keywords(text), emb, doc["text_hash"], embed_changed)
        return "updated" if got["old_text_hash"] else "created"

    def retry_missing_embeddings(self, limit: int = 200) -> tuple[int, int]:
        """임베딩이 빈 문서만 다시 만든다 (명세 F1303: 비어 있는 가공 데이터는 다시 가공). (시도, 성공)"""
        rows = self._run(lambda c: c.execute(
            "SELECT id, title, body FROM docs WHERE embedding IS NULL ORDER BY updated_at LIMIT %s", (limit,)).fetchall())
        rows = [r for r in rows if meaningful(r["title"], r["body"])]  # 빈 글은 다시 시도해도 소용없다
        ok = 0
        for r in rows:
            emb = self.enricher.embedding(f"{r['title']}\n\n{r['body']}")
            if emb is None:
                continue
            self._run(lambda c: c.execute(
                """UPDATE docs SET embedding = %s::vector, text_hash = %s, processed_at = now(), updated_at = now()
                   WHERE id = %s""", (vector_literal(emb), hash_of(r["title"], r["body"]), r["id"])))
            ok += 1
        return len(rows), ok

    def all_doc_keys(self) -> list[str]:
        rows = self._run(lambda c: c.execute(
            """SELECT event_type, project_id, post_id, data FROM events
               WHERE event_type = ANY(%s) ORDER BY occurred_at""",
            (["note_created", "note_updated", "issue_changed", "mm_message", *MR_EVENTS],)).fetchall())
        return list(dict.fromkeys(k for k in (doc_key_of(r) for r in rows) if k))


def main():
    import argparse
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from store import dsn_from_env

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description="events로 docs를 다시 만든다")
    ap.add_argument("--rebuild", action="store_true", help="events 전체로 모든 문서를 다시 만든다")
    ap.add_argument("--retry-embeddings", action="store_true", help="임베딩이 빈 문서만 다시 만든다")
    ap.add_argument("--drop-empty-embeddings", action="store_true",
                    help="빈 글(10자 미만)의 임베딩을 지운다 (12/18 이전에 만들어진 것 정리용, 한 번)")
    a = ap.parse_args()
    store = DocStore(dsn_from_env())
    if a.drop_empty_embeddings:
        n = store._run(lambda c: c.execute(
            """UPDATE docs SET embedding = NULL, text_hash = NULL
               WHERE embedding IS NOT NULL AND length(regexp_replace(title || ' ' || body, '\\s+', ' ', 'g')) < %s""",
            (MIN_TEXT,)).rowcount)
        log.info("빈 글 임베딩 %d개 지움", n)
        return
    if a.retry_embeddings:
        tried, ok = store.retry_missing_embeddings()
        log.info("임베딩 다시 만들기: %d개 중 %d개 성공", tried, ok)
        return
    if not a.rebuild:
        ap.print_help()
        return
    keys = store.all_doc_keys()
    result = Counter(store.process(k) for k in keys)
    log.info("문서 %d개: %s", len(keys), dict(result))


if __name__ == "__main__":
    main()
