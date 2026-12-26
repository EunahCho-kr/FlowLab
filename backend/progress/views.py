"""팀 전체 진행 (API 명세서 v0.4 4.3). 팀 현황의 MVP 완성 진행 막대. 고른 프로젝트의 마일스톤."""

import logging

from django.core.cache import cache
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from members.projects import PROJECT_HEADER, current_project

from .gitlab import GitLabError, open_milestones

logger = logging.getLogger(__name__)

CACHE_KEY = "progress:milestones:{}"  # 프로젝트 ID
CACHE_SECONDS = 5 * 60


class MilestoneSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    due_date = serializers.CharField(allow_null=True)
    closed_issues = serializers.IntegerField()
    total_issues = serializers.IntegerField()
    web_url = serializers.CharField(allow_null=True)


class MilestonesSerializer(serializers.Serializer):
    milestones = MilestoneSerializer(many=True)
    primary_milestone_id = serializers.IntegerField(allow_null=True)


def primary_id(milestones: list[dict]) -> int | None:
    """제목이 MVP로 시작하는 열린 마일스톤 중 마감이 가장 가까운 것. 마감 없는 것은 뒤로."""
    mvp = [m for m in milestones if m["title"].strip().upper().startswith("MVP")]
    mvp.sort(key=lambda m: (m["due_date"] is None, m["due_date"] or "", m["id"]))
    return mvp[0]["id"] if mvp else None


class MilestonesView(APIView):
    @extend_schema(parameters=[PROJECT_HEADER], responses={200: MilestonesSerializer})
    def get(self, request):
        project = current_project(request)
        key = CACHE_KEY.format(project.id)
        milestones = cache.get(key)
        if milestones is None:
            try:
                milestones = open_milestones(project)
            except GitLabError as e:
                # 진행 막대만 안 보이면 되니 화면 전체를 막지 않는다.
                # 실패는 캐시하지 않아 다음 요청에 다시 시도한다
                logger.warning("마일스톤 조회 실패: %s", e)
                return Response({"milestones": [], "primary_milestone_id": None})
            cache.set(key, milestones, CACHE_SECONDS)
        return Response({"milestones": milestones, "primary_milestone_id": primary_id(milestones)})
