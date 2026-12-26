"""항목(items) ↔ 논의 문서(docs) 짝짓기와 화면용 계산. Django·DB 없이 테스트한다.

항목 키 (판정규칙 v2.2)                 문서 키 (pipeline/sql/schema.sql)
  comment:{p}:{mr}:{discussion}          thread:{p}:{discussion}
  issue_comment:{p}:{issue}:{discussion} thread:{p}:{discussion}
  review:{p}:{mr}:{reviewer}             mr:{p}:{mr}
  merge:{p}:{mr}                         mr:{p}:{mr}
  issue:{p}:{issue}                      issue:{p}:{issue}
"""

from __future__ import annotations

from datetime import date, timedelta
from html import escape

SNIPPET_MAX = 90


def doc_key_of_item(item_key: str) -> str | None:
    parts = item_key.split(":")
    kind, p = parts[0], parts[1]
    if kind in ("comment", "issue_comment") and len(parts) >= 4:
        return f"thread:{p}:{':'.join(parts[3:])}"
    if kind in ("review", "merge"):
        return f"mr:{p}:{parts[2]}"
    if kind == "issue":
        return f"issue:{p}:{parts[2]}"
    return None


def item_keys_of_doc(doc: dict) -> tuple[list[str], list[str]]:
    """문서에 붙은 항목 키. (정확히 같은 키들, 이 글자로 시작하는 키들)"""
    p, kind = doc["project_id"], doc["kind"]
    if kind == "thread":
        if doc.get("mr_iid") is not None:
            return [f"comment:{p}:{doc['mr_iid']}:{doc['discussion_id']}"], []
        return [f"issue_comment:{p}:{doc['issue_iid']}:{doc['discussion_id']}"], []
    if kind == "mr":
        return [f"merge:{p}:{doc['mr_iid']}"], [f"review:{p}:{doc['mr_iid']}:"]
    if kind == "issue":
        return [f"issue:{p}:{doc['issue_iid']}"], []
    return [], []  # mm 메시지는 항목이 없다


def gitlab_url(web_url: str | None, doc: dict, first_note_id: int | None = None) -> str | None:
    """문서의 GitLab 주소. 스레드는 첫 코멘트로 바로 간다 (#note_…)."""
    if doc.get("url") and doc["kind"] != "thread":
        return doc["url"]
    if not web_url:
        return doc.get("url")
    base = web_url.rstrip("/")
    if doc.get("mr_iid") is not None:
        url = f"{base}/-/merge_requests/{doc['mr_iid']}"
    elif doc.get("issue_iid") is not None:
        url = f"{base}/-/issues/{doc['issue_iid']}"
    else:
        return doc.get("url")
    return f"{url}#note_{first_note_id}" if doc["kind"] == "thread" and first_note_id else url


def snippet_html(highlight: dict | None, field: str, fallback: str) -> str:
    """ES 강조 조각(이미 이스케이프되고 <mark>만 남음). 없으면 원문을 이스케이프해서 앞부분만."""
    frags = (highlight or {}).get(field)
    if frags:
        return frags[0]
    text = " ".join((fallback or "").split())
    return escape(text if len(text) <= SNIPPET_MAX else text[: SNIPPET_MAX - 1] + "…")


def search_query(q: str, project_id: int | None, size: int = 50) -> dict:
    """검색어는 점수(multi_match), 프로젝트는 필터(점수에 안 들어감). 검색어 단어가 전부 들어간 문서만 (operator and).
    cross_fields: 단어가 제목·본문·키워드에 나뉘어 있어도 걸린다 (best_fields면 한 칸에 다 있어야 함). 세 칸 다 ko 분석기."""
    filters = [{"term": {"project_id": project_id}}] if project_id else []
    return {
        "size": size,
        "query": {"bool": {
            "must": [{"multi_match": {"query": q, "fields": ["title^2", "body", "keywords^1.5"],
                                      "type": "cross_fields", "operator": "and"}}],
            "filter": filters,
        }},
        "highlight": {
            "encoder": "html",  # 본문의 <, >, & 를 이스케이프하고 우리가 넣는 <mark>만 남긴다 (명세 F1310)
            "pre_tags": ["<mark>"], "post_tags": ["</mark>"],
            "fields": {"title": {"number_of_fragments": 0},
                       "body": {"fragment_size": SNIPPET_MAX, "number_of_fragments": 1}},
        },
        "_source": ["doc_id", "doc_key", "project_id", "kind", "mr_iid", "issue_iid", "discussion_id", "title", "body"],
    }


def similar_query(text: str, project_id: int, exclude_doc_id: int | None, mr_iid: int | None,
                  issue_iid: int | None, size: int = 3) -> dict:
    """12/20 바로 보이는 추천: 질문 글과 단어가 많이 겹치는 같은 프로젝트 문서 (ES, 키워드 기반).
    배치 추천(임베딩)과 같은 기준으로 같은 MR·이슈 안의 문서는 뺀다. 단어가 30% 이상 겹쳐야 나온다."""
    must_not = [{"term": {"doc_id": exclude_doc_id}}] if exclude_doc_id else []
    if mr_iid:
        must_not.append({"term": {"mr_iid": mr_iid}})
    if issue_iid:
        must_not.append({"term": {"issue_iid": issue_iid}})
    return {
        "size": size,
        "query": {"bool": {
            "must": [{"multi_match": {"query": text, "fields": ["title^2", "body", "keywords^1.5"],
                                      "minimum_should_match": "30%"}}],
            "filter": [{"term": {"project_id": project_id}}],
            "must_not": must_not,
        }},
        "_source": ["doc_id"],
    }


def day_range(end: date, days: int) -> list[date]:
    return [end - timedelta(days=i) for i in range(days - 1, -1, -1)]


def fill_days(rows: list[dict], days: list[date], kinds: tuple[str, ...]) -> list[dict]:
    """daily_stats 행들 -> 날짜별 묶음. 계산 안 된 날도 0으로 채운다 (차트 날짜 축이 끊기지 않게)."""
    by = {}
    for r in rows:
        by.setdefault(r["day"], {})[r["kind"]] = r
    out = []
    for d in days:
        got = by.get(d, {})
        total = got.get("all")
        by_kind = {k: {"opened": got[k]["opened"], "resolved": got[k]["resolved"], "dismissed": got[k]["dismissed"],
                       "gaps": got[k]["gaps"], "median_resolve_minutes": got[k]["median_resolve_minutes"]}
                   if k in got else {"opened": 0, "resolved": 0, "dismissed": 0, "gaps": 0,
                                     "median_resolve_minutes": None} for k in kinds}
        out.append({
            "day": d.isoformat(), "computed": bool(got),
            "opened": total["opened"] if total else 0, "resolved": total["resolved"] if total else 0,
            "dismissed": total["dismissed"] if total else 0, "gaps": total["gaps"] if total else 0,
            "activity": (total or {}).get("activity") or {},
            "by_kind": by_kind,
        })
    return out


# ---------- 기간별 비교 (F1312) ----------

TOTAL_KEYS = ("opened", "resolved", "dismissed", "gaps", "activity")


def period_totals(days: list[dict]) -> dict:
    """fill_days 결과 -> 기간 합계. activity는 그날 이벤트 종류별 건수의 합."""
    t = {k: 0 for k in TOTAL_KEYS}
    for d in days:
        for k in TOTAL_KEYS[:-1]:
            t[k] += d[k]
        t["activity"] += sum((d["activity"] or {}).values())
    return t


def change_of(cur: dict, prev: dict) -> dict:
    """항목마다 {current, previous, diff, rate}. 지난 기간이 0이면 비율은 null (0으로 나누지 않는다)."""
    return {k: {"current": cur[k], "previous": prev[k], "diff": cur[k] - prev[k],
                "rate": round((cur[k] - prev[k]) / prev[k] * 100, 1) if prev[k] else None} for k in cur}


def reconcile(days: list[dict], source: dict) -> dict:
    """기간 전체 건수 대조: 집계(activity 합) vs 원본 events(서울 날짜별 건수). 다른 날은 다시 집계할 날짜."""
    bad, agg_sum, src_sum = [], 0, 0
    for d in days:
        agg = sum((d["activity"] or {}).values()) if d["computed"] else 0
        src = source.get(date.fromisoformat(d["day"]), 0)
        agg_sum += agg
        src_sum += src
        if agg != src:
            bad.append({"day": d["day"], "computed": d["computed"], "aggregated": agg, "source": src})
    return {"ok": not bad, "aggregated": agg_sum, "source": src_sum, "mismatch_days": bad}
