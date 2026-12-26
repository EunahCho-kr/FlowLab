"""비슷한 지난 MR 찾기 (#32). 검색(F1306)이 찾은 머지된 MR을 초안의 근거(F1308 RAG)로 쓴다.

검색 함수는 검색 모듈(성현님, F1306)이 만든다. 여기서는 모양만 맞춰 두고, settings.MRWRITER_SEARCH_MRS에
그 함수의 경로(insights.search.search_mrs)가 들어오면 부른다. 비어 있으면 찾지 않는다.

검색 함수 모양 (12/18 성현님과 맞춤, insights/search.py):
    search_mrs(query: str, exclude_branch: str, files: list[str], limit: int = 3) -> list[dict]
    - 머지된 MR만, source_branch가 exclude_branch인 MR(지금 쓰는 MR 자신)은 빼고, 점수 순.
      files(이 브랜치가 바꾼 파일)를 건드린 MR은 점수를 더 받는다
    - dict: {"iid": int, "title": str, "description": str, "url": str, "score": float, "highlight": ...}
      여기서는 iid·title·description·url·merged_at(있으면)만 쓴다
    - ES 타임아웃 2초. 실패하면 insights.es.SearchUnavailable을 올린다

검색이 실패해도 초안은 만든다: 예외가 나면 로그만 남기고 "비슷한 MR 없음"으로 간다.
"""

import logging
import re
from dataclasses import dataclass

from django.conf import settings
from django.utils.module_loading import import_string

from .collect import Branch

logger = logging.getLogger(__name__)

LIMIT = 3
QUERY_LIMIT = 300  # 검색어 글자 수
DESCRIPTION_LIMIT = 1500  # AI에 보내는 지난 MR 본문 앞부분

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_COMMIT_PREFIX = re.compile(r"^\s*[a-zA-Z]+(?:\([^)]*\))?!?\s*:\s*")
_ISSUE_TAIL = re.compile(r"\s*\(#\d+\)\s*$")
_FOOTER = re.compile(r"\n*---\n(?:FlowLab|소통 비서) AI로 생성됨\s*$")


@dataclass(frozen=True)
class PastMr:
    iid: int
    title: str
    description: str  # 주석·꼬리말을 뗀 본문 앞부분
    url: str | None = None
    merged_at: str | None = None


def query_for(b: Branch, issue_title: str | None) -> str:
    """검색어: 이슈 제목 + 커밋 제목들(머리말·이슈 번호 뗀 것). 중복은 한 번만."""
    parts = [issue_title or ""] + [c.subject for c in b.commits]
    seen, out = set(), []
    for p in parts:
        p = _ISSUE_TAIL.sub("", _COMMIT_PREFIX.sub("", p or "")).strip()
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return " ".join(out)[:QUERY_LIMIT]


def find(query: str, exclude_branch: str, files: list[str], limit: int = LIMIT,
         project_id: int | None = None) -> list[PastMr]:
    """project_id(v0.4)를 주면 그 프로젝트의 지난 MR만 찾는다."""
    path = getattr(settings, "MRWRITER_SEARCH_MRS", "")
    if not path or not query.strip():
        return []
    extra = {"project_id": project_id} if project_id else {}
    try:
        hits = import_string(path)(query, exclude_branch=exclude_branch, files=files, limit=limit, **extra)
    except Exception:  # 검색 장애(SearchUnavailable·함수 없음·모양 틀림)는 초안을 막지 않는다
        logger.warning("비슷한 MR 검색 실패", exc_info=True)
        return []
    out = []
    for h in hits if isinstance(hits, list) else []:
        mr = _past_mr(h)
        if mr is not None and mr.iid not in {m.iid for m in out}:
            out.append(mr)
    return out[:limit]


def _past_mr(h) -> PastMr | None:
    try:
        iid = int(h["iid"])
    except (KeyError, TypeError, ValueError):
        return None
    desc = _FOOTER.sub("", _COMMENT.sub("", str(h.get("description") or ""))).strip()
    return PastMr(
        iid=iid,
        title=str(h.get("title") or ""),
        description=desc[:DESCRIPTION_LIMIT],
        url=h.get("url"),
        merged_at=h.get("merged_at"),
    )
