"""검색 · 추천 · 집계 · 파이프라인 상태 API (명세 F1305·F1306·F1304·F1307·F1311).

파이프라인이 만든 결과(docs · doc_recommendations · daily_stats · file_trends · pipeline_runs · ES 색인)를
읽어서 JSON으로 준다. 쓰는 일은 없다.
"""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from items import presenters
from items.models import GROUP, GROUPS, MVP_KINDS, Item
from members.projects import PROJECT_HEADER, current_project, my_projects

from . import es, mapping, queries
from .serializers import (
    CompareSerializer,
    DailyStatsSerializer,
    FileTrendsSerializer,
    PipelineStatusSerializer,
    SearchSerializer,
    SimilarSerializer,
    SuggestSerializer,
)

KST = ZoneInfo("Asia/Seoul")
Q_MAX = 100
KINDS = ("review", "comment", "issue_comment", "merge", "issue")


def _project_id(request) -> int:
    """고른 프로젝트 (API 명세 v0.4 1장). 검색·집계는 그 프로젝트 것만."""
    return current_project(request).id


def _items_for_docs(docs: list[dict]) -> dict[str, list[Item]]:
    """문서마다 붙은 MVP 항목들 {doc_key: [Item]}. 한 번의 쿼리로."""
    cond, want = Q(pk__in=[]), {}
    for d in docs:
        exact, prefix = mapping.item_keys_of_doc(d)
        want[d["doc_key"]] = (exact, prefix)
        if exact:
            cond |= Q(item_key__in=exact)
        for p in prefix:
            cond |= Q(item_key__startswith=p)
    items = list(Item.objects.filter(cond, kind__in=MVP_KINDS).order_by("-changed_at", "-id"))
    out = {}
    for key, (exact, prefix) in want.items():
        out[key] = [i for i in items if i.item_key in exact or any(i.item_key.startswith(p) for p in prefix)]
    return out


# 오류는 전부 {"error": {code, message, details}} (config.exceptions)
BAD = OpenApiResponse(description="잘못된 요청 (validation_error)")
DOWN = OpenApiResponse(description="검색 서버 장애 (search_unavailable)")


class SearchView(APIView):
    """현황 화면 검색창: 검색어가 제목·본문에 들어간 항목. 화면은 지금 보고 있는 목록을 이 item_id로 거른다."""

    @extend_schema(
        parameters=[OpenApiParameter("q", str, required=True, description=f"검색어 (1~{Q_MAX}자)"),
                    OpenApiParameter("group", str, enum=list(GROUPS), description="종류 4묶음 중 하나로 거르기"),
                    PROJECT_HEADER],
        responses={200: SearchSerializer, 400: BAD, 503: DOWN},
    )
    def get(self, request):
        q = " ".join((request.query_params.get("q") or "").split())
        grp = request.query_params.get("group")
        if not q:
            raise serializers.ValidationError({"q": ["검색어를 입력해 주세요."]})
        if len(q) > Q_MAX:
            raise serializers.ValidationError({"q": [f"검색어는 {Q_MAX}자까지예요."]})
        if grp is not None and grp not in GROUPS:
            raise serializers.ValidationError({"group": [f"{', '.join(GROUPS)} 중 하나여야 해요."]})

        res = es.search(mapping.search_query(q, _project_id(request)))
        hits = res["hits"]["hits"]
        docs = [h["_source"] for h in hits]
        by_doc = _items_for_docs(docs)
        results, seen = [], set()
        for h in hits:  # 점수 순. 한 항목이 여러 문서에 걸리면 가장 높은 것 하나만
            d = h["_source"]
            for item in by_doc.get(d["doc_key"], []):
                if item.id in seen or (grp and GROUP[item.kind] != grp):
                    continue
                seen.add(item.id)
                hl = h.get("highlight")
                results.append({
                    "item_id": item.id, "kind": item.kind, "group": GROUP[item.kind], "status": item.status,
                    "doc_kind": d["kind"], "score": h["_score"],
                    "title_html": mapping.snippet_html(hl, "title", d.get("title")),
                    "snippet_html": mapping.snippet_html(hl, "body", d.get("body")),
                })
        return Response({"query": q, "matched_docs": res["hits"]["total"]["value"], "results": results})


SUGGEST_MAX = 50


class SuggestView(APIView):
    """검색창 자동완성 (F1314): 입력한 글자로 시작하는 제목·키워드 후보. 고르면 화면이 그 말로 /api/search를 부른다."""

    @extend_schema(
        parameters=[
            OpenApiParameter("q", str, required=True,
                             description=f"지금까지 입력한 글자 (1~{SUGGEST_MAX}자)"),
            PROJECT_HEADER,
        ],
        responses={200: SuggestSerializer, 400: BAD, 503: DOWN},
    )
    def get(self, request):
        q = " ".join((request.query_params.get("q") or "").split())
        if not q:
            raise serializers.ValidationError({"q": ["글자를 입력해 주세요."]})
        if len(q) > SUGGEST_MAX:
            raise serializers.ValidationError({"q": [f"{SUGGEST_MAX}자까지예요."]})
        # 프로젝트가 없거나 남의 것이면 404. 후보도 그 프로젝트 문서에서만
        return Response({"query": q, "suggestions": es.suggest(q, _project_id(request))})


KEYWORD_RECS = 3  # 바로 찾는 키워드 추천 개수
KEYWORD_REASON = "같은 단어가 많아요"
MIN_TEXT = 10  # 배치 추천과 같게, 이보다 짧은 글은 찾지 않는다


def keyword_recs(text: str, project_id: int, doc: dict | None) -> list[dict]:
    """12/20: 상세를 여는 순간 ES에서 바로 찾는 추천. [{rec_doc_id, score, reasons}] ES 점수 순.
    검색 서버가 없거나 느리면 조용히 빈 목록 (배치 추천은 그대로 보인다)."""
    if len("".join(text.split())) < MIN_TEXT:
        return []
    body = mapping.similar_query(text[:1000], project_id, doc and doc["id"], doc and doc.get("mr_iid"),
                                 doc and doc.get("issue_iid"), KEYWORD_RECS)
    try:
        hits = es.search(body, timeout=1.5)["hits"]["hits"]
    except Exception:  # noqa: BLE001 - 추천은 없어도 화면은 떠야 한다
        return []
    return [{"rec_doc_id": h["_source"]["doc_id"], "score": h.get("_score") or 0, "reasons": [KEYWORD_REASON]}
            for h in hits if h.get("_source", {}).get("doc_id")]


def merge_recs(keyword: list[dict], batch: list[dict]) -> list[dict]:
    """연관 높은 순으로 합친다. 화면은 앞의 3개만 먼저 보여 준다.
    ① 키워드·배치(임베딩) 둘 다 찾은 문서(배치 순위 순) ② 키워드만 ③ 배치만.
    ES 점수와 배치 점수는 크기가 달라 바로 비교하지 않는다. 둘 다 찾은 문서는 한 줄로 합치고 이유를 더한다."""
    quick = {r["rec_doc_id"]: r for r in keyword}
    batch_ids = {r["rec_doc_id"] for r in batch}
    both = []
    for r in batch:
        if (k := quick.get(r["rec_doc_id"])) is not None:
            reasons = [*r["reasons"], *[x for x in k["reasons"] if x not in r["reasons"]]]
            both.append({**r, "score": max(r["score"], k["score"]), "reasons": reasons})
    out = [*both, *[r for r in keyword if r["rec_doc_id"] not in batch_ids],
           *[r for r in batch if r["rec_doc_id"] not in quick]]
    return [{**r, "rank": i + 1} for i, r in enumerate(out)]


class SimilarView(APIView):
    """항목 상세 "비슷한 이전 논의".
    12/20: 여는 순간 ES로 단어가 겹치는 문서를 바로 찾고(키워드), Airflow가 5분마다 계산하는 임베딩 순위와 합친다.
    질문한 사람이 보고 있으면, 추천마다 GitLab에 붙여 넣을 "해결했어요" 답글 문구를 같이 준다 (판정규칙 v2.2)."""

    @extend_schema(responses={200: SimilarSerializer, 404: OpenApiResponse(description="없는 항목 (not_found)")})
    def get(self, request, item_id: int):
        item = get_object_or_404(
            Item.objects.filter(kind__in=MVP_KINDS, project__in=my_projects(request.user.member))
            .select_related("project"),
            pk=item_id,
        )
        key = mapping.doc_key_of_item(item.item_key)
        doc = queries.doc_by_key(key) if key else None
        can_self_resolve = (item.kind in ("comment", "issue_comment") and item.status in presenters.OPEN
                            and item.actor_member_id == request.user.member.id)
        # 문서가 아직 없으면(방금 단 코멘트) 항목 제목·인용으로 찾는다
        text = queries.doc_text(doc["id"]) if doc else " ".join([item.title or "", *(item.summary or [])])
        quick = keyword_recs(text, item.project_id, doc)
        recs = merge_recs(quick, queries.recs_for(doc["id"]) if doc else [])
        if not recs:
            return Response({"doc_key": key, "computed": False, "can_self_resolve": can_self_resolve,
                             "similar": []})
        rec_docs = queries.docs_by_ids(r["rec_doc_id"] for r in recs)
        linked = _items_for_docs(list(rec_docs.values()))
        web = item.project.web_url
        similar = []
        for r in recs:
            d = rec_docs.get(r["rec_doc_id"])
            if d is None:
                continue
            url = mapping.gitlab_url(web, d, queries.first_note_id(d.get("discussion_id")))
            items = linked.get(d["doc_key"], [])
            similar.append({
                "rank": r["rank"], "score": round(r["score"], 3), "reasons": r["reasons"],
                "doc": {"kind": d["kind"], "title": d["title"], "state": d["state"], "prefix": d["prefix"],
                        "mr_iid": d["mr_iid"], "issue_iid": d["issue_iid"], "note_count": d["note_count"],
                        "created_at": d["created_at"], "keywords": d["keywords"] or [], "url": url},
                "item_id": items[0].id if items else None,
                "resolve_reply": f"해결했어요 (참고: {url})" if can_self_resolve and url else None,
            })
        return Response({"doc_key": key, "computed": bool(recs), "can_self_resolve": can_self_resolve,
                         "similar": similar})


def _int_param(request, name, default, lo, hi):
    raw = request.query_params.get(name)
    if raw is None:
        return default
    if not raw.isdigit() or not lo <= int(raw) <= hi:
        raise serializers.ValidationError({name: [f"{lo}~{hi} 사이 숫자여야 해요."]})
    return int(raw)


class DailyStatsView(APIView):
    """팀 소통 일지 (F1304): 어제까지 N일 (서울 날짜). 계산 안 된 날도 0으로 채운다."""

    @extend_schema(parameters=[OpenApiParameter("days", int, description="어제까지 며칠 (1~31, 기본 7)"),
                               PROJECT_HEADER],
                   responses={200: DailyStatsSerializer, 400: BAD})
    def get(self, request):
        days = _int_param(request, "days", 7, 1, 31)
        end = timezone.now().astimezone(KST).date() - timedelta(days=1)  # 오늘은 아직 하루가 안 끝남
        rng = mapping.day_range(end, days)
        rows = queries.daily_rows(rng[0], rng[-1], _project_id(request))
        return Response({"start": rng[0].isoformat(), "end": rng[-1].isoformat(), "kinds": list(KINDS),
                         "days": mapping.fill_days(rows, rng, KINDS)})


class CompareView(APIView):
    """기간별 비교 (F1312): 어제까지 N일(이번 기간)과 그 앞 N일(지난 기간)을 daily_stats로 묶어 비교한다.
    빈 날은 0으로 채우고, 기간마다 집계 건수(activity 합)를 원본 events 건수와 대조해서 같이 준다."""

    @extend_schema(parameters=[OpenApiParameter("days", int, description="기간 길이 (1~15일, 기본 7)"),
                               PROJECT_HEADER],
                   responses={200: CompareSerializer, 400: BAD})
    def get(self, request):
        days = _int_param(request, "days", 7, 1, 15)
        end = timezone.now().astimezone(KST).date() - timedelta(days=1)
        cur = mapping.day_range(end, days)
        prev = mapping.day_range(cur[0] - timedelta(days=1), days)
        pid = _project_id(request)
        rows = queries.daily_rows(prev[0], cur[-1], pid)
        source = queries.events_per_day(prev[0], cur[-1], pid)
        out = {}
        for name, rng in (("current", cur), ("previous", prev)):
            filled = mapping.fill_days(rows, rng, KINDS)
            out[name] = {"start": rng[0].isoformat(), "end": rng[-1].isoformat(),
                         "computed_days": sum(d["computed"] for d in filled),
                         "totals": mapping.period_totals(filled), "daily": filled,
                         "check": mapping.reconcile(filled, source)}
        out["change"] = mapping.change_of(out["current"]["totals"], out["previous"]["totals"])
        return Response({"days": days, **out})


class FileTrendsView(APIView):
    """논의가 몰리는 파일 (F1307): 가장 최근에 계산한 7일."""

    @extend_schema(parameters=[OpenApiParameter("limit", int, description="파일 몇 개 (1~50, 기본 10)"),
                               PROJECT_HEADER],
                   responses={200: FileTrendsSerializer, 400: BAD})
    def get(self, request):
        limit = _int_param(request, "limit", 10, 1, 50)
        end, rows = queries.file_rows(limit, _project_id(request))
        return Response({"end_day": end.isoformat() if end else None, "files": rows})


class PipelineStatusView(APIView):
    """파이프라인 상태 (F1311): 단계별 건수 · 최신 시각 · 가공이 빈 건수 · 단계별 마지막 실행.
    12/20: 고른 프로젝트(X-Project-Id) 것만 보인다. 프로젝트마다 따로."""

    @extend_schema(parameters=[PROJECT_HEADER], responses={200: PipelineStatusSerializer})
    def get(self, request):
        pid = _project_id(request)
        n = queries.status_numbers(pid)
        indexed = es.count(pid)
        hdfs = n["runs"].get("hdfs_load")
        stages = [
            # 수집 칸의 시각은 웹훅·주기 수집 중 늦은 쪽 (둘 다 수집이다)
            {"key": "events", "label": "수집 (이벤트)", "count": n["events"],
             "latest_at": max((t for t in (n["latest_webhook_at"], n["latest_backfill_at"]) if t), default=None)},
            {"key": "docs", "label": "논의 문서", "count": n["docs"], "latest_at": n["docs_updated_at"]},
            {"key": "search", "label": "검색 색인", "count": indexed,
             "latest_at": (n["runs"].get("search_index") or {}).get("finished_at")},
            {"key": "recommend", "label": "추천 계산된 문서", "count": n["recommended_docs"],
             "latest_at": (n["runs"].get("recommend") or {}).get("finished_at")},
            {"key": "hdfs", "label": "HDFS 적재 (최근 날짜)", "count": hdfs["written_count"] if hdfs else None,
             "day": hdfs["target_day"] if hdfs else None, "latest_at": hdfs["finished_at"] if hdfs else None},
        ]
        return Response({
            "stages": stages,
            "latest_webhook_at": n["latest_webhook_at"], "latest_backfill_at": n["latest_backfill_at"],
            "embedding_missing": n["embedding_missing"], "keywords_missing": n["keywords_missing"],
            "search_matches_docs": indexed == n["docs"] if indexed is not None else None,
            "runs": list(n["runs"].values()),
        })
