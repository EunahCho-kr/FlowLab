"""다른 기능이 부르는 검색 함수 (명세 F1306·F1308).

MR 메시지 작성(mrwriter)이 초안을 쓸 때 "비슷한 지난 MR"을 근거로 넣으려고 부른다.
검색 서버가 없거나 2초 안에 답이 없으면 es.SearchUnavailable을 올린다. 부르는 쪽은 그것만 잡아서
"비슷한 MR 없이" 계속하면 된다.

    from insights.search import search_mrs
    from insights.es import SearchUnavailable
    try:
        similar = search_mrs("로그인 API 응답 형식", exclude_branch="feature/31-x", files=["backend/items/views.py"])
    except SearchUnavailable:
        similar = []
"""

from django.conf import settings

from . import es

DESC_MAX = 300


def mr_query(query: str, exclude_branch: str | None, files: list[str] | None, limit: int, project_id) -> dict:
    """머지된 MR만(filter), 지금 쓰는 브랜치 자기 MR은 빼고(must_not), 검색어는 제목·본문 점수,
    같은 파일을 건드린 MR은 점수를 더 준다(should)."""
    must = [{"multi_match": {"query": query, "fields": ["title^2", "body", "keywords^1.5"]}}] if query.strip() else []
    should = [{"terms": {"files": files[:200], "boost": 2.0}}] if files else []
    filters = [{"term": {"kind": "mr"}}, {"term": {"state": "merged"}}]
    if project_id:
        filters.append({"term": {"project_id": project_id}})
    return {
        "size": limit,
        "query": {"bool": {
            "must": must, "should": should, "filter": filters,
            "must_not": [{"term": {"source_branch": exclude_branch}}] if exclude_branch else [],
            # 검색어가 없으면(파일만) 파일이 하나라도 겹치는 MR만
            **({"minimum_should_match": 1} if should and not must else {}),
        }},
        "highlight": {"encoder": "html", "pre_tags": ["<mark>"], "post_tags": ["</mark>"],
                      "fields": {"title": {"number_of_fragments": 0},
                                 "body": {"fragment_size": 120, "number_of_fragments": 1}}},
        "_source": ["mr_iid", "title", "body", "url", "source_branch", "merged_at", "files", "linked_issue_iid"],
    }


def search_mrs(query: str, exclude_branch: str | None = None, files: list[str] | None = None,
               limit: int = 3, timeout: float = 2, project_id: int | None = None) -> list[dict]:
    """비슷한 지난 MR (머지된 것만). [{iid, title, description, url, score, highlight, source_branch,
    merged_at, linked_issue_iid, files, shared_files}] 점수 순. 검색어도 파일도 없으면 [].
    project_id는 그 프로젝트 MR만 (v0.4). 없으면 .env의 처음 프로젝트."""
    if not (query or "").strip() and not files:
        return []
    pid = project_id or settings.GITLAB_PROJECT_ID or None
    res = es.search(mr_query(query or "", exclude_branch, files, limit, pid), timeout=timeout)
    mine = set(files or [])
    out = []
    for h in res["hits"]["hits"]:
        s, hl = h["_source"], h.get("highlight") or {}
        body = s.get("body") or ""
        title = s.get("title") or ""
        desc = body[len(title):].strip() if body.startswith(title) else body  # 본문 = 제목 + 설명
        out.append({
            "iid": s.get("mr_iid"), "title": title,
            "description": desc if len(desc) <= DESC_MAX else desc[: DESC_MAX - 1] + "…",
            "url": s.get("url"), "score": round(h["_score"], 3),
            "highlight": (hl.get("body") or hl.get("title") or [None])[0],
            "source_branch": s.get("source_branch"), "merged_at": s.get("merged_at"),
            "linked_issue_iid": s.get("linked_issue_iid"), "files": s.get("files") or [],
            "shared_files": sorted(mine & set(s.get("files") or [])),
        })
    return out
