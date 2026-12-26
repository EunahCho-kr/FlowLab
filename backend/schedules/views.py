"""일정 캘린더 API (API 명세서 v0.4 4.4).

같은 프로젝트 팀원이 같은 캘린더를 본다(고른 프로젝트 기준, v0.4). 보기·추가는 누구나,
수정·삭제는 등록한 사람만 (확인 필요 3번 결정).
"""

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from config.exceptions import Forbidden
from members.models import ROLES_PREFETCH
from members.projects import PROJECT_HEADER, current_project

from .models import Schedule
from .serializers import ScheduleListSerializer, ScheduleSerializer

KST = ZoneInfo(settings.QUIET_HOURS_TZ)
MONTH = re.compile(r"^(\d{4})-(\d{2})$")


def month_range(raw: str | None) -> tuple[date, date]:
    """month=2026-12 → [12/1, 1/1). 없으면 한국 기준 이번 달."""
    if raw is None:
        today = datetime.now(KST).date()
        year, month = today.year, today.month
    else:
        m = MONTH.match(raw)
        if not m or not 1 <= int(m.group(2)) <= 12:
            raise serializers.ValidationError({"month": ["YYYY-MM 형식이어야 해요. 예: 2026-12"]})
        year, month = int(m.group(1)), int(m.group(2))
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return start, end


def schedule_qs(project):
    return (
        Schedule.objects.filter(project=project)
        .select_related("created_by")
        .prefetch_related(f"created_by__{ROLES_PREFETCH}")
    )


class ScheduleListView(APIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("month", str, required=False, description="YYYY-MM (한국 기준)"),
            PROJECT_HEADER,
        ],
        responses={200: ScheduleListSerializer},
    )
    def get(self, request):
        project = current_project(request)
        start, end = month_range(request.query_params.get("month"))
        # 그 달에 하루라도 걸친 일정 (여러 날 일정은 앞 달에 시작했어도 나온다)
        # 날짜순, 같은 날은 하루 종일 일정 먼저, 그다음 시간순
        rows = (
            schedule_qs(project)
            .filter(Q(date__gte=start) | Q(end_date__gte=start), date__lt=end)
            .order_by("date", F("time").asc(nulls_first=True), "id")
        )
        ctx = {"viewer": request.user.member}
        return Response({"schedules": ScheduleSerializer(rows, many=True, context=ctx).data})

    @extend_schema(
        parameters=[PROJECT_HEADER], request=ScheduleSerializer, responses={201: ScheduleSerializer}
    )
    def post(self, request):
        me = request.user.member
        project = current_project(request)
        s = ScheduleSerializer(data=request.data, context={"viewer": me})
        s.is_valid(raise_exception=True)
        s.save(created_by=me, project=project)
        return Response(s.data, status=status.HTTP_201_CREATED)


class ScheduleDetailView(APIView):
    def _own(self, request, schedule_id: int) -> Schedule:
        # 고른 프로젝트의 일정만. 다른 프로젝트 일정은 없는 것처럼 404
        schedule = get_object_or_404(schedule_qs(current_project(request)), pk=schedule_id)
        if schedule.created_by_id != request.user.member.id:
            raise Forbidden("본인이 올린 일정만 고칠 수 있어요.")
        return schedule

    @extend_schema(
        parameters=[PROJECT_HEADER], request=ScheduleSerializer, responses={200: ScheduleSerializer}
    )
    def put(self, request, schedule_id: int):
        """통째로 바꾼다."""
        schedule = self._own(request, schedule_id)
        s = ScheduleSerializer(schedule, data=request.data, context={"viewer": request.user.member})
        s.is_valid(raise_exception=True)
        s.save()
        return Response(s.data)

    @extend_schema(parameters=[PROJECT_HEADER], responses={204: None})
    def delete(self, request, schedule_id: int):
        self._own(request, schedule_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
