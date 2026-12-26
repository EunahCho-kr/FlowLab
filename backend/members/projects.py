"""요청이 어느 프로젝트 기준인지 정한다 (API 명세 v0.4 1장 "프로젝트 고르기", ADR-002).

화면은 고른 프로젝트를 X-Project-Id 헤더로 보낸다.
- 헤더가 없으면 기본 프로젝트: .env의 GITLAB_PROJECT_ID가 내 프로젝트면 그것,
  아니면 내 프로젝트 중 id가 가장 작은 것
- 내 프로젝트가 아니면(없음·팀원 아님·연결 끊음) 404 not_found.
  다른 팀 프로젝트가 있는지 알려 주지 않으려고 403이 아니다
- 내 프로젝트가 하나도 없으면 404 no_project

    project = current_project(request)
"""

from drf_spectacular.utils import OpenApiParameter
from rest_framework import serializers, status

from config.exceptions import ApiError, NotFoundError

from .models import Member, Project

HEADER = "X-Project-Id"

# 프로젝트 기준 API의 openapi 문서용
PROJECT_HEADER = OpenApiParameter(
    HEADER,
    int,
    OpenApiParameter.HEADER,
    required=False,
    description="고른 프로젝트(GitLab 프로젝트 ID). 없으면 기본 프로젝트 (API 명세 1장)",
)


class NoProject(ApiError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "no_project"
    default_detail = "참여 중인 프로젝트가 없어요. 관리자에게 프로젝트 등록을 요청해 주세요."


def my_projects(member: Member):
    """내가 팀원인 활성 프로젝트. 이름(path) 순."""
    return Project.objects.filter(is_active=True, project_members__member=member).order_by("path", "id")


def default_project(projects) -> Project | None:
    projects = list(projects)
    env = next((p for p in projects if p.is_env_project), None)
    return env or min(projects, key=lambda p: p.id, default=None)


def is_member_of(member: Member, project_id: int) -> bool:
    return my_projects(member).filter(pk=project_id).exists()


def roles_project_id(request, member: Member) -> int | None:
    """공통 API(로그인·me)의 roles를 어느 프로젝트 기준으로 줄지 (API 명세 v0.4 2장).
    헤더가 내 프로젝트면 그것, 아니면 기본 프로젝트. 이 API들은 프로젝트 때문에 실패하지 않는다."""
    raw = (request.headers.get(HEADER) or "").strip()
    projects = list(my_projects(member))
    if raw.isdigit() and any(p.id == int(raw) for p in projects):
        return int(raw)
    default = default_project(projects)
    return default.id if default else None


def current_project(request) -> Project:
    cached = getattr(request, "_sotong_project", None)
    if cached is not None:
        return cached
    member = request.user.member
    raw = (request.headers.get(HEADER) or "").strip()
    if raw:
        if not raw.isdigit():
            raise serializers.ValidationError({HEADER: ["숫자여야 해요."]})
        project = my_projects(member).filter(pk=int(raw)).first()
        if project is None:
            raise NotFoundError("프로젝트를 찾을 수 없어요.")
    else:
        project = default_project(my_projects(member))
        if project is None:
            raise NoProject()
    request._sotong_project = project
    return project
