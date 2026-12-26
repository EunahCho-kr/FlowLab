"""DAG들이 부르는 작업 본체. DAG 파일은 일정만 정하고 여기 함수를 부른다 (pytest로 따로 테스트한다).

  collect        주기 수집 (F1301): GitLab API로 최근 구간을 다시 읽어 raw.gitlab에 넣는다 (백필 코드 그대로).
                 v0.4부터 활성 프로젝트마다 그 프로젝트의 토큰으로, 워터마크도 프로젝트마다
  index_docs     검색 색인 (F1306): docs에서 바뀐 문서만 ES(nori)에 색인하고 건수를 대조한다.
                 색인 매핑 판(INDEX_VERSION)이 오르면 그때 한 번 전체를 다시 색인한다 (F1314 자동완성 칸)
  embed_retry    가공 다시 하기 (F1303): 임베딩이 빈 문서만 다시 만든다
  recommend      추천 (F1305): 문서마다 "비슷한 이전 논의"를 미리 계산해 doc_recommendations를 바꾼다
"""

from __future__ import annotations

import math
import os
import re
import sys
from datetime import datetime, timedelta, timezone

INDEX = "sotong-docs"
TOP_N = 5
CANDIDATES = 20
MIN_SIM = 0.25          # 이보다 덜 비슷하면 추천하지 않는다 (아무거나 채우지 않게)
W_SIM, W_KW, W_RECENT = 0.7, 0.2, 0.1
RESOLVED_BONUS = 0.05   # 이미 해결된 논의를 조금 앞으로 (답이 있는 곳으로 안내하려고)
RECENT_DAYS = 14        # 최신성: 14일 지나면 약 0.37배
DONE_STATES = {"resolved", "merged", "closed"}


# ---------- 공통 ----------

def dsn() -> str:
    return (f"host={os.environ.get('POSTGRES_HOST', 'postgres')} port={os.environ.get('POSTGRES_PORT', '5432')} "
            f"dbname={os.environ['POSTGRES_DB']} user={os.environ['POSTGRES_USER']} "
            f"password={os.environ.get('POSTGRES_PASSWORD', '')}")


def pg():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(dsn(), autocommit=True, row_factory=dict_row)


def record_run(stage, source, written, ok, message, started, day=None, project_id=None):
    """project_id가 있으면 그 프로젝트 줄, 없으면 전체(모든 프로젝트를 한 번에 도는 단계의 합계) 줄.
    12/20: 파이프라인 상태를 프로젝트마다 따로 보이게, 전체를 도는 단계도 프로젝트별 줄을 같이 남긴다."""
    with pg() as conn:
        conn.execute("""INSERT INTO pipeline_runs (stage, target_day, source_count, written_count, ok, message,
                                                   started_at, finished_at, project_id)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, now(), %s)""",
                     (stage, day, source, written, ok, message, started, project_id))


def _now():
    return datetime.now(timezone.utc)


# ---------- F1301 주기 수집 ----------

COLLECT_MIN = timedelta(minutes=30)   # 적어도 이만큼은 읽는다 (10분 주기라 앞 구간과 겹친다)
COLLECT_OVERLAP = timedelta(minutes=20)
COLLECT_MAX = timedelta(days=6)       # 백필과 같은 한도 (감지 단계 dedup TTL 7일 안쪽)


def collect_since(last_ok_started: datetime | None, now: datetime) -> datetime:
    """어디서부터 읽을지. 마지막으로 성공한 수집이 시작한 때부터(20분 겹침) 지금까지.
    12/19: 30분 고정이라 노트북이 꺼지거나 네트워크가 끊긴 구간(30분 넘게)이 통째로 빠졌다 → 워터마크로."""
    start = now - COLLECT_MIN
    if last_ok_started is not None:
        start = min(start, last_ok_started - COLLECT_OVERLAP)
    return max(start, now - COLLECT_MAX)


def last_ok_collect(project_id: int, env_project_id: int = 0) -> datetime | None:
    """그 프로젝트의 마지막 성공 수집 시작 시각. project_id 칸이 생기기 전 줄(NULL)은 처음 프로젝트 것으로 본다."""
    with pg() as conn:
        row = conn.execute("""SELECT max(started_at) AS t FROM pipeline_runs
                              WHERE stage = 'collect' AND ok
                                AND (project_id = %s OR (project_id IS NULL AND %s))""",
                           (project_id, project_id == env_project_id)).fetchone()
    return row["t"] if row else None


def _short(path) -> str:
    return str(path).rstrip("/").rsplit("/", 1)[-1]  # tjdgus1947/final-pjt -> final-pjt (화면 드롭다운과 같게)


def collect(since: str | None = None):
    """활성 프로젝트마다 마지막 성공 이후를 읽는다(겹침 20분, 최소 30분, 최대 6일). 겹친 것은 dedup_key로
    감지 단계에서 버려진다. since를 주면(손으로 실행) 모든 프로젝트를 그 구간만 읽는다.
    한 프로젝트가 실패해도 나머지는 돈다. 기록은 프로젝트마다 한 줄이고, 실패가 있으면 끝에 예외를 올려
    Airflow가 다시 시도하게 한다(성공한 프로젝트를 다시 읽어도 dedup_key로 걸러진다)."""
    sys.path.insert(0, "/opt/pipeline/backfill")
    import backfill as bf
    import projects as pj
    started = _now()
    base_url = os.environ.get("GITLAB_BASE_URL", "https://lab.ssafy.com")
    env_id = pj.env_project()["id"]
    try:
        targets = pj.active_projects()
    except Exception as ex:  # DB를 못 읽으면 어느 프로젝트도 못 돈다
        record_run("collect", None, None, False, f"프로젝트 목록을 못 읽음: {type(ex).__name__}: {ex}", started)
        raise
    total, failed = 0, []
    for project in targets:
        name = _short(project["path"] or project["id"])
        if not project["token"]:
            record_run("collect", None, None, False, f"{name}: API 토큰이 없거나 풀지 못함", started,
                       project_id=project["id"] or None)
            failed.append(name)
            continue
        try:
            api, project_id = bf.resolve(project, base_url)
            start = bf.parse_since(since, started) if since else \
                collect_since(last_ok_collect(project_id, env_id), started)
            envs = bf.plan(api, project_id, start, started)
            n = bf.produce_all(envs, project_id, os.environ.get("KAFKA_BOOTSTRAP", "kafka:9092"))
        except Exception as ex:  # 실패 원인을 남기고 다음 프로젝트로 (다음 주기에도 그 구간부터 다시 읽는다)
            record_run("collect", None, None, False, f"{name}: {type(ex).__name__}: {ex}", started,
                       project_id=project["id"] or None)
            failed.append(name)
            continue
        hours = (started - start).total_seconds() / 3600
        record_run("collect", len(envs), n, True,
                   f"{name}: {start:%m-%d %H:%M}Z부터 {hours:.1f}시간: 봉투 {len(envs)}개", started,
                   project_id=project_id)
        total += n
    if failed:
        raise RuntimeError(f"주기 수집 실패: {', '.join(failed)}")
    return total


# ---------- F1306 검색 색인 ----------

INDEX_BODY = {
    "settings": {
        "number_of_shards": 1, "number_of_replicas": 0,
        "analysis": {
            "tokenizer": {"ko_tok": {"type": "nori_tokenizer", "decompound_mode": "mixed"}},
            "filter": {"ko_pos": {"type": "nori_part_of_speech"}},  # 조사·어미 등은 버린다 (기본 품사 목록)
            "analyzer": {"ko": {"type": "custom", "tokenizer": "ko_tok", "filter": ["ko_pos", "lowercase"]}},
        },
    },
    "mappings": {"properties": {
        "doc_id": {"type": "long"}, "doc_key": {"type": "keyword"}, "project_id": {"type": "long"},
        "kind": {"type": "keyword"}, "state": {"type": "keyword"}, "prefix": {"type": "keyword"},
        "mr_iid": {"type": "integer"}, "issue_iid": {"type": "integer"}, "discussion_id": {"type": "keyword"},
        "author_member_id": {"type": "integer"},
        "title": {"type": "text", "analyzer": "ko"},
        "body": {"type": "text", "analyzer": "ko"},
        "keywords": {"type": "text", "analyzer": "ko", "fields": {"raw": {"type": "keyword"}}},
        "url": {"type": "keyword", "index": False},
        "created_at": {"type": "date"}, "updated_at": {"type": "date"},
    }},
}
# 12/18: MR 문서 칸 (docs.meta). MR 메시지 작성이 "비슷한 지난 MR"을 찾을 때 필터·점수로 쓴다
MR_PROPS = {
    "source_branch": {"type": "keyword"}, "target_branch": {"type": "keyword"},
    "merged_at": {"type": "date"}, "linked_issue_iid": {"type": "integer"}, "files": {"type": "keyword"},
}
INDEX_BODY["mappings"]["properties"].update(MR_PROPS)

# 12/18 F1314 검색 자동완성: 제목·키워드를 completion 칸(메모리의 접두어 트리)에 넣는다.
# 칸을 더하면 이미 색인된 문서는 비어 있으니, 매핑 판(_meta.version)을 올려서 다음 실행 때 한 번 전체를 다시 색인한다.
# 12/19 v3: 프로젝트가 여러 개라(ADR-002) 자동완성도 그 프로젝트 것만 나오게 category 문맥(project)을 붙인다.
#   completion 칸의 문맥은 이미 있는 칸에 더할 수 없어서(매핑 충돌) 판이 오르면 색인을 지우고 다시 만든다.
INDEX_VERSION = 3  # 1: 처음(12/18 오전) · 2: suggest 칸 · 3: suggest에 프로젝트 문맥
SUGGEST_PROPS = {"suggest": {"type": "completion", "analyzer": "simple", "max_input_length": 50,
                             "contexts": [{"name": "project", "type": "category"}]}}
INDEX_BODY["mappings"]["properties"].update(SUGGEST_PROPS)
INDEX_BODY["mappings"]["_meta"] = {"version": INDEX_VERSION}
SUGGEST_MAX = 20
# "feat: 로그인 폼" -> "로그인 폼", "Draft: docs: …" -> "…" (머리말로 시작하면 자동완성이 머리말에만 걸린다)
TITLE_HEAD = re.compile(r"^(?:(?:draft|\w+(?:\([^)]*\))?):\s*)+", re.IGNORECASE)


def suggest_inputs(title: str | None, keywords: list[str] | None) -> list[str]:
    """자동완성 후보: 제목, 머리말 뗀 제목, 키워드. 2글자 이상, 50자에서 자르고, 같은 건 한 번만."""
    out = []
    for t in [title, TITLE_HEAD.sub("", title or "")] + list(keywords or []):
        t = " ".join((t or "").split())[:50]
        if len(t) >= 2 and t not in out:
            out.append(t)
    return out[:SUGGEST_MAX]


def needs_full_reindex(mapping: dict) -> bool:
    """get_mapping 응답 {index: {mappings: {_meta: {version}}}}의 판이 지금보다 낮으면 전체 다시 색인."""
    meta = next(iter(mapping.values()), {}).get("mappings", {}).get("_meta") or {}
    return int(meta.get("version", 1)) < INDEX_VERSION
DOC_FIELDS = ["doc_key", "project_id", "kind", "state", "prefix", "mr_iid", "issue_iid", "discussion_id",
              "author_member_id", "title", "body", "keywords", "url", "created_at", "updated_at", "meta"]


def to_es_doc(row: dict) -> dict:
    out = {k: row.get(k) for k in DOC_FIELDS if k != "meta"}
    meta = row.get("meta") or {}
    for k in MR_PROPS:  # MR이 아니면 비어 있다
        if meta.get(k) not in (None, []):
            out[k] = meta[k]
    out["doc_id"] = row["id"]
    out["keywords"] = row.get("keywords") or []
    inputs = suggest_inputs(out.get("title"), out["keywords"])
    if inputs:
        out["suggest"] = {"input": inputs, "contexts": {"project": [str(row.get("project_id") or 0)]}}
    for k in ("created_at", "updated_at"):
        if hasattr(out[k], "isoformat"):
            out[k] = out[k].isoformat()
    return out


def index_watermark(es) -> str | None:
    """색인에 들어간 문서 중 가장 늦은 updated_at. 이것보다 늦게 바뀐 문서만 다시 색인한다."""
    r = es.search(index=INDEX, size=0, aggs={"wm": {"max": {"field": "updated_at"}}})
    return (r["aggregations"]["wm"] or {}).get("value_as_string")


def index_docs():
    from elasticsearch import Elasticsearch, helpers
    started = _now()
    es = Elasticsearch(os.environ.get("ES_URL", "http://elasticsearch:9200"), request_timeout=30)
    full = False
    if es.indices.exists(index=INDEX) and needs_full_reindex(dict(es.indices.get_mapping(index=INDEX))):
        # 판이 낮으면 지우고 새 매핑으로 다시 만든다 (원본은 Postgres docs라 잃는 건 없다. 몇 초 동안 검색이 빈다)
        es.indices.delete(index=INDEX)
        full = True
    if not es.indices.exists(index=INDEX):
        es.indices.create(index=INDEX, **INDEX_BODY)
        full = True
    wm = None if full else index_watermark(es)
    with pg() as conn:
        # 1초 겹치게 읽는다 (같은 시각에 바뀐 문서를 놓치지 않게). 같은 doc_id로 덮어써서 겹쳐도 한 건
        rows = conn.execute(f"""SELECT id, {', '.join(DOC_FIELDS)} FROM docs
                                WHERE %(wm)s::timestamptz IS NULL OR updated_at > %(wm)s::timestamptz - interval '1 second'
                                ORDER BY updated_at""", {"wm": wm}).fetchall()
        total = conn.execute("SELECT count(*) AS n FROM docs").fetchone()["n"]
    if rows:
        helpers.bulk(es, ({"_index": INDEX, "_id": r["id"], "_source": to_es_doc(r)} for r in rows))
    es.indices.refresh(index=INDEX)
    indexed = es.count(index=INDEX)["count"]
    ok = indexed == total
    record_run("search_index", total, indexed, ok,
               (f"매핑 v{INDEX_VERSION}로 올려 전체 {len(rows)}건 다시 색인" if full else
                f"바뀐 문서 {len(rows)}건 색인 (기준선 {wm or '처음'})") + f", 원본 {total} / 색인 {indexed}", started)
    # 프로젝트마다: 그 프로젝트 원본 문서 수 = 색인 수
    with pg() as conn:
        per = {r["project_id"]: r["n"] for r in conn.execute(
            "SELECT project_id, count(*) AS n FROM docs GROUP BY project_id").fetchall()}
    changed = {}
    for r in rows:
        changed[r.get("project_id")] = changed.get(r.get("project_id"), 0) + 1
    for pid, n in sorted(per.items()):
        got = es.count(index=INDEX, query={"term": {"project_id": pid}})["count"]
        record_run("search_index", n, got, got == n, f"바뀐 문서 {changed.get(pid, 0)}건 색인, 원본 {n} / 색인 {got}",
                   started, project_id=pid)
    return len(rows)


# ---------- F1303 가공 다시 하기 ----------

def embed_retry():
    sys.path.insert(0, "/opt/pipeline/detector")
    import docs
    started = _now()
    tried, ok = docs.DocStore(dsn()).retry_missing_embeddings()
    record_run("embed_retry", tried, ok, True, f"임베딩 빈 문서 {tried}개 중 {ok}개 다시 만듦", started)
    return ok


# ---------- F1305 추천 ----------

def jaccard(a, b) -> float:
    a, b = set(a or []), set(b or [])
    return len(a & b) / len(a | b) if a and b else 0.0


def recency(created_at, now) -> float:
    days = max((now - created_at).total_seconds() / 86400, 0)
    return math.exp(-days / RECENT_DAYS)


def reasons_of(shared: list[str], sim: float) -> list[str]:
    files = [k for k in shared if "/" in k or "." in k]
    words = [k for k in shared if k not in files]
    out = []
    if files:
        out.append("같은 파일 " + "·".join(files[:2]))
    if words:
        out.append("같은 키워드 " + "·".join(words[:2]))
    if sim >= 0.8 or not out:
        out.append("내용이 비슷해요")
    return out


def rank_candidates(keywords: list[str], cands: list[dict], now: datetime, top: int = TOP_N) -> list[dict]:
    """cands: [{id, sim, keywords, created_at, state}] (코사인 유사도 순 후보). 점수 순 상위 top개."""
    scored = []
    for c in cands:
        if c["sim"] is None or c["sim"] < MIN_SIM:
            continue
        score = (W_SIM * c["sim"] + W_KW * jaccard(keywords, c["keywords"]) + W_RECENT * recency(c["created_at"], now)
                 + (RESOLVED_BONUS if c.get("state") in DONE_STATES else 0))
        shared = [k for k in (keywords or []) if k in set(c["keywords"] or [])]
        scored.append({"rec_doc_id": c["id"], "score": round(score, 4), "reasons": reasons_of(shared, c["sim"])})
    scored.sort(key=lambda x: (-x["score"], x["rec_doc_id"]))
    return [{**s, "rank": i + 1} for i, s in enumerate(scored[:top])]


CANDIDATE_SQL = """
    SELECT c.id, c.keywords, c.created_at, c.state, 1 - (c.embedding <=> d.embedding) AS sim
    FROM docs c, docs d
    WHERE d.id = %(id)s AND c.id <> d.id AND c.project_id = d.project_id AND c.embedding IS NOT NULL
      AND length(btrim(c.title || ' ' || c.body)) >= 10              -- 빈 글·한 글자 메시지는 추천하지 않는다
      AND NOT (c.mr_iid IS NOT NULL AND c.mr_iid = d.mr_iid)          -- 같은 MR·이슈 안의 문서는 이미 그 화면에 보인다
      AND NOT (c.issue_iid IS NOT NULL AND c.issue_iid = d.issue_iid)
    ORDER BY c.embedding <=> d.embedding
    LIMIT %(n)s"""


def recommend():
    import json
    started, now = _now(), _now()
    with pg() as conn:
        docs_ = conn.execute("""SELECT id, project_id, keywords FROM docs WHERE embedding IS NOT NULL
                                AND length(btrim(title || ' ' || body)) >= 10 ORDER BY id""").fetchall()
        # 빈 글이라 추천 대상에서 빠진 문서의 예전 결과도 지운다
        conn.execute("""DELETE FROM doc_recommendations r USING docs d
                        WHERE r.doc_id = d.id AND length(btrim(d.title || ' ' || d.body)) < 10""")
        # 임베딩이 없는 문서는 추천 목록을 비운다 (예전 결과가 남지 않게)
        conn.execute("""DELETE FROM doc_recommendations r USING docs d
                        WHERE r.doc_id = d.id AND d.embedding IS NULL""")
        with_recs, per = 0, {}
        for d in docs_:
            cands = conn.execute(CANDIDATE_SQL, {"id": d["id"], "n": CANDIDATES}).fetchall()
            recs = rank_candidates(d["keywords"], cands, now)
            with conn.transaction():  # 그 문서 것을 통째로 바꾼다
                conn.execute("DELETE FROM doc_recommendations WHERE doc_id = %s", (d["id"],))
                for r in recs:
                    conn.execute("""INSERT INTO doc_recommendations (doc_id, rank, rec_doc_id, score, reasons, computed_at)
                                    VALUES (%s, %s, %s, %s, %s::jsonb, now())""",
                                 (d["id"], r["rank"], r["rec_doc_id"], r["score"], json.dumps(r["reasons"],
                                                                                                ensure_ascii=False)))
            with_recs += bool(recs)
            n, w = per.get(d["project_id"], (0, 0))
            per[d["project_id"]] = (n + 1, w + bool(recs))
    record_run("recommend", len(docs_), with_recs, True,
               f"임베딩 있는 문서 {len(docs_)}개 중 {with_recs}개에 추천", started)
    for pid, (n, w) in sorted(per.items()):
        record_run("recommend", n, w, True, f"임베딩 있는 문서 {n}개 중 {w}개에 추천", started, project_id=pid)
    return with_recs
