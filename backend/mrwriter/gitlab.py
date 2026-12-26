"""MR 메시지 작성이 GitLab에서 읽는 것: MR 템플릿, 이슈 본문, 열린 이슈 목록.
실패해도 초안 만들기를 막지 않는다.

호출은 progress/gitlab.py의 _get을 같이 쓴다(그 프로젝트의 API 토큰, read_api, 5초).
"""

import logging
import urllib.parse

from django.core.cache import cache

from progress.gitlab import GitLabError, _get

logger = logging.getLogger(__name__)

TEMPLATE_PATH = ".gitlab/merge_request_templates/MR.md"
TEMPLATE_CACHE_SECONDS = 300

# GitLab에서 못 읽을 때 쓰는 같은 템플릿 (협업 컨벤션 시나리오 3-1).
# 레포의 MR.md와 같아야 한다: tests/test_mrwriter.py가 비교한다
BUILTIN_TEMPLATE = """<!-- 오른쪽 Reviewer 칸에서 리뷰어를, Assignee 칸에서 담당자(본인)를 꼭 지정하세요 -->

## 관련 이슈
Closes #

## 작업 내용
-

## 리뷰 포인트
- (리뷰어가 특히 봐줬으면 하는 부분)

## 체크리스트
- [ ] 리뷰어를 지정했어요
- [ ] 로컬에서 실행해 봤어요
"""


def mr_template(ref: str, project=None) -> str:
    """기본 브랜치(ref)의 MR.md. 5분 캐시(프로젝트마다). 못 읽으면 BUILTIN_TEMPLATE."""
    key = f"mrwriter:template:{project.id if project else 0}:{ref}"
    text = cache.get(key)
    if text is None:
        path = urllib.parse.quote(TEMPLATE_PATH, safe="")
        try:
            text = _get(f"/repository/files/{path}/raw", {"ref": ref}, raw=True, project=project)
        except GitLabError as e:
            logger.warning("MR 템플릿을 못 읽어 내장 템플릿을 씀: %s", e)
            return BUILTIN_TEMPLATE
        cache.set(key, text, TEMPLATE_CACHE_SECONDS)
    return text


def issue(iid: int, project=None) -> dict | None:
    """{"title", "description", "state"}. 못 읽으면 None (그때는 events의 제목만 쓴다)."""
    try:
        data = _get(f"/issues/{iid}", project=project)
    except GitLabError as e:
        logger.warning("이슈 #%s 본문을 못 읽음: %s", iid, e)
        return None
    return {"title": data.get("title"), "description": data.get("description"), "state": data.get("state")}


def open_issues(project=None) -> list[dict] | None:
    """열린 이슈 [{"iid", "title"}], 최근에 바뀐 순 100개. 못 읽으면 None (열린 이슈가 없는 것과 구분)."""
    params = {"state": "opened", "order_by": "updated_at", "sort": "desc", "per_page": 100}
    try:
        rows = _get("/issues", params, project=project)
    except GitLabError as e:
        logger.warning("열린 이슈 목록을 못 읽음: %s", e)
        return None
    return [{"iid": r["iid"], "title": r.get("title") or ""} for r in rows]


def compare_diff(target: str, branch: str, project=None) -> list[dict] | None:
    """MR에 들어갈 변경 = target과 branch의 공통 조상부터 branch까지 (GitLab compare, straight=false).
    develop을 머지해 온 브랜치여도 develop 쪽 변경은 안 들어간다. 못 읽으면 None (diff 없이 초안을 만든다).
    [{"path", "old_path", "diff", "deleted"}]. 이번 커밋 파일로 좁히기·걸러내기·자르기는
    prompt.own_diffs · safe_diffs가 한다."""
    try:
        params = {"from": target, "to": branch, "straight": "false"}
        data = _get("/repository/compare", params, project=project)
    except GitLabError as e:
        logger.warning("diff를 못 읽어 diff 없이 만듦 (%s...%s): %s", target, branch, e)
        return None
    return [
        {
            "path": d.get("new_path") or d.get("old_path"),
            "old_path": d.get("old_path"),  # 이름을 바꾼 파일도 이번 커밋의 파일과 맞추려고 (#43)
            "diff": d.get("diff") or "",
            "deleted": bool(d.get("deleted_file")),
        }
        for d in data.get("diffs") or []
    ]
