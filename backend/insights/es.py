"""Elasticsearch 호출 (표준 라이브러리 urllib). 검색 서버가 없거나 느리면 SearchUnavailable(503)."""

import json
import urllib.error
import urllib.request

from django.conf import settings

from config.exceptions import ApiError

INDEX = "sotong-docs"  # airflow/dags/sotong_tasks.py INDEX와 같다


class SearchUnavailable(ApiError):
    status_code = 503
    code = "search_unavailable"
    default_detail = "검색 서버가 응답하지 않아요. 잠시 뒤 다시 시도해 주세요."


def _call(method: str, path: str, body: dict | None = None, timeout: float = 5):
    req = urllib.request.Request(f"{settings.ES_URL.rstrip('/')}/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def search(body: dict, timeout: float = 5) -> dict:
    """색인이 아직 없으면(처음 색인 전) 빈 결과. 연결 실패·5xx·시간 초과는 SearchUnavailable(503)."""
    try:
        return _call("POST", f"{INDEX}/_search", body, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"hits": {"total": {"value": 0}, "hits": []}}
        raise SearchUnavailable() from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SearchUnavailable() from e


def suggest(prefix: str, project_id: int, size: int = 8, timeout: float = 2) -> list[str]:
    """검색창 자동완성 (F1314): completion 칸(제목·키워드)에서 이 글자로 시작하는 후보. 같은 글은 한 번만.
    project_id 프로젝트의 문서만 (색인 v3의 project 문맥).
    색인이 없거나 아직 v3 전이면(다음 색인 전) 빈 목록. 연결 실패·시간 초과는 SearchUnavailable(503)."""
    completion = {"field": "suggest", "size": size, "skip_duplicates": True,
                  "contexts": {"project": [str(project_id)]}}
    body = {"_source": False, "suggest": {"s": {"prefix": prefix, "completion": completion}}}
    try:
        res = _call("POST", f"{INDEX}/_search", body, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):  # 400: suggest 칸이나 project 문맥이 아직 없음(매핑 v1·v2)
            return []
        raise SearchUnavailable() from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SearchUnavailable() from e
    return [o["text"] for o in res.get("suggest", {}).get("s", [{}])[0].get("options", [])]


def count(project_id: int | None = None) -> int | None:
    """색인 건수 (project_id를 주면 그 프로젝트 문서만). 검색 서버가 없으면 None (상태 화면에 "확인 안 됨")."""
    try:
        if project_id is None:
            return _call("GET", f"{INDEX}/_count")["count"]
        return _call("POST", f"{INDEX}/_count", {"query": {"term": {"project_id": project_id}}})["count"]
    except Exception:
        return None
