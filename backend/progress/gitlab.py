"""GitLab REST API로 마일스톤과 이슈 수를 읽는다 (ERD 확인 필요 4: 테이블 없이 조회 + 5분 캐시).

토큰은 프로젝트마다 projects 행의 API 토큰(read_api, v0.4). 처음 프로젝트는 비어 있으면 GITLAB_API_TOKEN.
실패하면 GitLabError.
"""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)


class GitLabError(Exception):
    pass


def _get(path: str, params: dict | None = None, *, raw: bool = False, project=None):
    """프로젝트 API GET. raw=True면 JSON으로 풀지 않고 글자 그대로 (파일 원문 읽기, MR 메시지 작성).
    project(members.Project)가 없으면 .env의 처음 프로젝트."""
    if project is not None:
        pid, token = project.id, project.api_token()
    else:
        pid, token = settings.GITLAB_PROJECT_ID, settings.GITLAB_API_TOKEN
    if not token or not pid:
        raise GitLabError(f"프로젝트 {pid or '?'}의 GitLab API 토큰이 없어요")
    base = f"{settings.GITLAB_BASE_URL.rstrip('/')}/api/v4/projects/{pid}"
    url = f"{base}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    req = urllib.request.Request(url, headers={"PRIVATE-TOKEN": token})
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            body = res.read()
            return body.decode() if raw else json.loads(body)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as e:
        raise GitLabError(f"{path}: {e}") from e


def open_milestones(project=None) -> list[dict]:
    """열린 마일스톤과 이슈 수. 명세 4.3 모양."""
    rows = []
    for m in _get("/milestones", {"state": "active", "per_page": 100}, project=project):
        stats = _get("/issues_statistics", {"milestone": m["title"]}, project=project)["statistics"]["counts"]
        rows.append(
            {
                "id": m["id"],
                "title": m["title"],
                "due_date": m.get("due_date"),
                "closed_issues": stats["closed"],
                "total_issues": stats["all"],
                "web_url": m.get("web_url"),
            }
        )
    return rows
