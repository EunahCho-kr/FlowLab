"""파이프라인 테이블 읽기 (managed = False 모델). 뷰 테스트에서는 이 함수들을 바꿔 끼운다."""

from django.db import connection
from django.db.models import Max, Q

from items.models import Event

from .models import DailyStat, Doc, DocRecommendation, FileTrend, PipelineRun

DOC_FIELDS = ("id", "doc_key", "project_id", "kind", "mr_iid", "issue_iid", "discussion_id", "title", "state",
              "url", "note_count", "prefix", "keywords", "created_at", "author_member_id")
STAGES = ("collect", "hdfs_load", "daily_report", "file_trends", "search_index", "recommend", "embed_retry")


def doc_by_key(key: str) -> dict | None:
    return Doc.objects.filter(doc_key=key).values(*DOC_FIELDS).first()


def recs_for(doc_id: int) -> list[dict]:
    return list(DocRecommendation.objects.filter(doc_id=doc_id).order_by("rank")
                .values("rank", "rec_doc_id", "score", "reasons"))


def doc_text(doc_id: int) -> str:
    """추천 검색에 쓸 문서 글 (제목 + 본문)."""
    d = Doc.objects.filter(id=doc_id).values("title", "body").first()
    return f"{d['title']} {d['body']}".strip() if d else ""


def docs_by_ids(ids) -> dict[int, dict]:
    return {d["id"]: d for d in Doc.objects.filter(id__in=list(ids)).values(*DOC_FIELDS)}


def first_note_id(discussion_id: str | None) -> int | None:
    if not discussion_id:
        return None
    key = (Event.objects.filter(event_type="note_created", data__discussion_id=discussion_id)
           .order_by("occurred_at", "id").values_list("dedup_key", flat=True).first())
    return int(key.rsplit(":", 1)[1]) if key and key.startswith("gitlab:note:") else None


def events_per_day(start, end, project_id) -> dict:
    """원본 events 건수를 서울 날짜별로 (HDFS 적재와 같은 기준: occurred_at의 서울 날짜, 종류 안 거름)."""
    sql = """SELECT (occurred_at AT TIME ZONE 'Asia/Seoul')::date AS day, count(*) AS n FROM events
               WHERE (occurred_at AT TIME ZONE 'Asia/Seoul')::date BETWEEN %s AND %s"""
    args = [start, end]
    if project_id:
        sql += " AND project_id = %s"
        args.append(project_id)
    with connection.cursor() as cur:
        cur.execute(sql + " GROUP BY 1", args)
        return {d: n for d, n in cur.fetchall()}


def daily_rows(start, end, project_id) -> list[dict]:
    qs = DailyStat.objects.filter(day__gte=start, day__lte=end)
    if project_id:
        qs = qs.filter(project_id=project_id)
    return list(qs.values("day", "kind", "opened", "resolved", "dismissed", "gaps", "median_resolve_minutes",
                          "activity"))


def file_rows(limit: int, project_id) -> tuple[object, list[dict]]:
    qs = FileTrend.objects.all()
    if project_id:
        qs = qs.filter(project_id=project_id)
    end = qs.aggregate(m=Max("end_day"))["m"]
    if end is None:
        return None, []
    rows = (qs.filter(end_day=end).order_by("-score", "path")
            .values("path", "commits", "code_comments", "authors", "score", "daily")[:limit])
    return end, list(rows)


def latest_received(events) -> tuple:
    """(웹훅으로 받은 마지막 시각, 백필·주기 수집으로 넣은 마지막 시각).
    exclude(data__via="backfill")는 쓰지 않는다: JSON 키가 없는 행(= 웹훅)은 비교 결과가 NULL이라 같이 빠져서
    웹훅 시각이 늘 비었다(12/19 버그). 키가 없는 행을 따로 넣는다."""
    webhook = events.filter(Q(data__via__isnull=True) | ~Q(data__via="backfill"))
    backfill = events.filter(data__via="backfill")
    return (webhook.aggregate(m=Max("received_at"))["m"], backfill.aggregate(m=Max("received_at"))["m"])


def latest_runs(project_id: int) -> dict:
    """단계마다 그 프로젝트의 마지막 실행. 12/20: 프로젝트별 줄이 아직 없는 단계(예전 기록, 임베딩 재시도처럼
    전체만 남기는 단계)는 전체 줄(project_id 없음)로 채운다."""
    runs = {}
    cols = ("stage", "target_day", "source_count", "written_count", "ok", "message", "finished_at", "project_id")
    for stage in STAGES:
        mine = PipelineRun.objects.filter(stage=stage, project_id=project_id)
        r = mine.order_by("-finished_at").values(*cols).first()
        if r is None:
            r = (PipelineRun.objects.filter(stage=stage, project_id__isnull=True)
                 .order_by("-finished_at").values(*cols).first())
        if r:
            runs[stage] = r
    return runs


def status_numbers(project_id: int) -> dict:
    """단계별 건수와 최신 시각 (F1311). 12/20: 고른 프로젝트 것만."""
    events = Event.objects.exclude(event_type="tick").filter(project_id=project_id)
    with connection.cursor() as cur:
        cur.execute("""SELECT count(*), max(updated_at), count(*) FILTER (WHERE embedding IS NULL),
                              count(*) FILTER (WHERE keywords IS NULL) FROM docs WHERE project_id = %s""",
                    [project_id])
        n_docs, docs_at, no_emb, no_kw = cur.fetchone()
        cur.execute("""SELECT count(DISTINCT r.doc_id) FROM doc_recommendations r JOIN docs d ON d.id = r.doc_id
                       WHERE d.project_id = %s""", [project_id])
        recommended = cur.fetchone()[0]
    webhook_at, backfill_at = latest_received(events)
    return {
        "events": events.count(),
        "latest_webhook_at": webhook_at,
        "latest_backfill_at": backfill_at,
        "docs": n_docs, "docs_updated_at": docs_at, "embedding_missing": no_emb, "keywords_missing": no_kw,
        "recommended_docs": recommended,
        "runs": latest_runs(project_id),
    }
