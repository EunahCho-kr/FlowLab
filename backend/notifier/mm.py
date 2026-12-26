"""MM 팀 채널에 글 올리기 (Incoming 웹훅). 정체·닫힘 알림과 아침 요약이 쓴다.

v0.4(ADR-002)부터 채널은 항목 프로젝트의 projects 행 Incoming URL이다. 처음 프로젝트는 비어 있으면
MM_INCOMING_WEBHOOK_URL. 행이 없는 프로젝트(옛 항목 등)도 MM_INCOMING_WEBHOOK_URL로 보낸다.
"""

import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

from config.exceptions import MMPostFailed
from members.models import Project

logger = logging.getLogger(__name__)


def project_id_of(item_key: str | None) -> int | None:
    """item_key 두 번째 칸이 project_id (review:{pid}:… · issue:{pid}:…)."""
    parts = (item_key or "").split(":")
    return int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None


def webhook_url_for(project_id: int | None) -> str:
    project = Project.objects.filter(pk=project_id).first() if project_id else None
    return project.incoming_webhook_url() if project else settings.MM_INCOMING_WEBHOOK_URL


def post_to_mm(text: str, url: str | None = None) -> None:
    """url이 없으면 MM_INCOMING_WEBHOOK_URL. 실패하면 MMPostFailed."""
    url = url if url is not None else settings.MM_INCOMING_WEBHOOK_URL
    if not url:
        raise MMPostFailed("이 프로젝트의 MM 웹훅 주소(Incoming URL)가 설정되지 않았어요.")
    req = urllib.request.Request(
        url,
        data=json.dumps({"text": text}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            if res.status >= 300:
                raise MMPostFailed()
    except (urllib.error.URLError, TimeoutError) as e:
        logger.warning("MM 게시 실패: %s", e)
        raise MMPostFailed() from e
