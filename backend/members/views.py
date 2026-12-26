from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.db import transaction
from django.db.models import Max, Q, Sum
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from items.models import Event

from .models import (
    ROLES_PREFETCH,
    DetectionSettings,
    Member,
    NotificationSettings,
    ProjectMember,
    Rule,
    RuleRole,
)
from .projects import PROJECT_HEADER, current_project, default_project, my_projects, roles_project_id
from .serializers import (
    LoginSerializer,
    MemberSettingSerializer,
    MemberSettingsSerializer,
    MemberSummarySerializer,
    NotificationSettingsSerializer,
    ProjectListSerializer,
    RuleSettingSerializer,
    RuleSettingsSerializer,
    ThresholdSettingsSerializer,
)

MemberEnvelope = inline_serializer("MemberEnvelope", {"member": MemberSummarySerializer()})


def member_qs():
    return Member.objects.prefetch_related(ROLES_PREFETCH)


# ---- 인증 ----


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses={204: None})
    def get(self, request):
        return Response(status=status.HTTP_204_NO_CONTENT)


@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=LoginSerializer, responses={200: MemberEnvelope})
    def post(self, request):
        s = LoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = authenticate(
            request, username=s.validated_data["username"], password=s.validated_data["password"]
        )
        member = getattr(user, "member", None) if user else None
        if member is None or not member.is_active:
            raise serializers.ValidationError({"non_field_errors": ["아이디나 비밀번호가 맞지 않아요."]})
        login(request, user)
        ctx = {"project_id": roles_project_id(request, member)}
        return Response({"member": MemberSummarySerializer(member_qs().get(pk=member.pk), context=ctx).data})


class LogoutView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    @extend_schema(responses={200: MemberEnvelope})
    def get(self, request):
        member = member_qs().get(pk=request.user.member.pk)
        ctx = {"project_id": roles_project_id(request, member)}  # 헤더의 프로젝트에서의 역할 (v0.4)
        return Response({"member": MemberSummarySerializer(member, context=ctx).data})


class ProjectsView(APIView):
    """사이드바 프로젝트 드롭다운 (API 명세 v0.4 4.0): 내가 팀원인 활성 프로젝트. 비밀 값은 넣지 않는다."""

    @extend_schema(responses={200: ProjectListSerializer})
    def get(self, request):
        projects = list(my_projects(request.user.member))
        default = default_project(projects)
        return Response(
            {
                "default_project_id": default.id if default else None,
                "projects": [ProjectListSerializer.row(p) for p in projects],
            }
        )


# ---- 설정 ----


class MemberSettingsView(APIView):
    """고른 프로젝트의 팀원 (v0.4). 이름·계정은 사람마다 하나라 고치면 모든 프로젝트에 같이 바뀌고,
    역할은 이 프로젝트에서만 바뀐다(project_member_roles, ERD 확인 필요 9)."""

    def _body(self, project):
        members = member_qs().filter(project_members__project=project)
        return {"members": [MemberSettingSerializer.to_dict(m, project.id) for m in members]}

    @extend_schema(parameters=[PROJECT_HEADER], responses={200: MemberSettingsSerializer})
    def get(self, request):
        return Response(self._body(current_project(request)))

    @extend_schema(
        parameters=[PROJECT_HEADER],
        request=MemberSettingsSerializer,
        responses={200: MemberSettingsSerializer},
    )
    @transaction.atomic
    def put(self, request):
        """목록 전체를 바꾼다. member_id 없는 행은 새로 만들어 이 프로젝트에 넣고,
        빠진 팀원은 이 프로젝트에서만 뺀다(다른 프로젝트에서는 그대로, is_active도 그대로)."""
        project = current_project(request)
        s = MemberSettingsSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        rows = s.validated_data["members"]

        resolved: list[tuple[Member, dict]] = []
        for row in rows:
            if row.get("member_id"):
                member = Member.objects.get(pk=row["member_id"])
            else:
                # member_id 없이 와도 같은 GitLab 계정이 있으면 그 행을 쓴다 (빠졌던 팀원 되살리기)
                member = Member.objects.filter(gitlab_username=row["gitlab_username"]).first()
            resolved.append((member or Member(), row))

        kept = [m.pk for m, _ in resolved if m.pk]
        others = Member.objects.exclude(pk__in=kept)  # 이 목록에 없는 모든 사람 (다른 프로젝트 팀원 포함)
        if others.filter(gitlab_username__in=[r["gitlab_username"] for r in rows]).exists():
            raise serializers.ValidationError(
                {"members": ["다른 팀원과 GitLab 계정이 겹쳐요. 그 팀원의 member_id로 보내 주세요."]}
            )
        # 쉬는(is_active=false) 사람이 쥐고 있던 MM 이름을 새 행이 쓰면 유일 제약에 걸리니 그쪽을 비운다.
        # 다른 프로젝트에서 활동 중인 사람의 MM 이름이면 겹친다고 알려 준다
        mm_names = [r["mm_username"] for r in rows if r["mm_username"]]
        if others.filter(is_active=True, mm_username__in=mm_names).exists():
            raise serializers.ValidationError({"members": ["다른 팀원과 MM 계정이 겹쳐요."]})
        others.filter(is_active=False, mm_username__in=mm_names).update(mm_username=None)
        ProjectMember.objects.filter(project=project).exclude(member_id__in=kept).delete()

        for member, row in resolved:
            for f in ("name", "gitlab_username", "mm_username", "owned_paths", "is_active"):
                setattr(member, f, row[f])
            member.save()
            pm, _ = ProjectMember.objects.get_or_create(project=project, member=member)
            pm.set_roles(row["roles"])

        return Response(self._body(project))


class RuleSettingsView(APIView):
    """리뷰어 필요 규칙 (확장 change). v0.3에서 라우트를 뺐다. 확장 때 config/urls.py에 다시 붙인다."""

    def _body(self):
        rules = Rule.objects.prefetch_related("rule_roles")
        return {"rules": [RuleSettingSerializer.to_dict(r) for r in rules]}

    @extend_schema(responses={200: RuleSettingsSerializer})
    def get(self, request):
        return Response(self._body())

    @extend_schema(request=RuleSettingsSerializer, responses={200: RuleSettingsSerializer})
    @transaction.atomic
    def put(self, request):
        """목록 전체를 바꾼다. id 없는 행은 새로 만들고, 빠진 규칙은 지운다.
        규칙 id는 Flink item_key에 들어가므로 있는 행의 id는 그대로 둔다."""
        s = RuleSettingsSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        rows = s.validated_data["rules"]

        Rule.objects.exclude(pk__in=[r["id"] for r in rows if r.get("id")]).delete()
        for order, row in enumerate(rows):
            rule = Rule.objects.get(pk=row["id"]) if row.get("id") else Rule()
            for f in ("patterns", "subtype", "notify_all", "include_recent_worker", "notice_text", "enabled"):
                setattr(rule, f, row[f])
            rule.sort_order = order
            rule.save()
            RuleRole.objects.filter(rule=rule).exclude(role_id__in=row["notify_roles"]).delete()
            for code in row["notify_roles"]:
                RuleRole.objects.get_or_create(rule=rule, role_id=code)

        return Response(self._body())


class SingletonSettingsView(APIView):
    model = None
    serializer_class = None

    def get(self, request):
        return Response(self.serializer_class(self.model.load()).data)

    def put(self, request):
        obj = self.model.load()
        s = self.serializer_class(obj, data=request.data)
        s.is_valid(raise_exception=True)
        s.save(**self.extra_save_fields(request))
        return Response(s.data)

    def extra_save_fields(self, request) -> dict:
        return {}


@extend_schema(responses=ThresholdSettingsSerializer, request=ThresholdSettingsSerializer)
class ThresholdSettingsView(SingletonSettingsView):
    """바뀐 값은 새로 생기는 항목부터 적용된다(이미 대기 중인 항목의 타이머는 그대로)."""

    model = DetectionSettings
    serializer_class = ThresholdSettingsSerializer

    def extra_save_fields(self, request) -> dict:
        return {"updated_by": request.user.member}


class NotificationSettingsView(APIView):
    """알림 설정은 프로젝트별 (12/22). 고른 프로젝트(X-Project-Id)의 설정을 읽고 쓴다.
    그 프로젝트 팀원만 고를 수 있으니(current_project) 다른 팀 설정은 못 바꾼다."""

    @extend_schema(parameters=[PROJECT_HEADER], responses={200: NotificationSettingsSerializer})
    def get(self, request):
        obj = NotificationSettings.for_project(current_project(request).id)
        return Response(NotificationSettingsSerializer(obj).data)

    @extend_schema(
        parameters=[PROJECT_HEADER],
        request=NotificationSettingsSerializer,
        responses={200: NotificationSettingsSerializer},
    )
    def put(self, request):
        obj = NotificationSettings.for_project(current_project(request).id)
        s = NotificationSettingsSerializer(obj, data=request.data)
        s.is_valid(raise_exception=True)
        s.save(updated_by=request.user.member)
        return Response(s.data)


ConnectionStatus = inline_serializer(
    "Connections",
    {
        "gitlab": inline_serializer(
            "GitLabConnection",
            {
                "project_path": serializers.CharField(allow_null=True),
                "web_url": serializers.CharField(allow_null=True),
                "last_event_at": serializers.DateTimeField(allow_null=True),
                "ok": serializers.BooleanField(),
            },
        ),
        "mattermost": inline_serializer(
            "MattermostConnection",
            {
                "channel_name": serializers.CharField(allow_null=True),
                "last_event_at": serializers.DateTimeField(allow_null=True),
                "ok": serializers.BooleanField(),
            },
        ),
        # MR 메시지 작성(AI). GMS 키가 없으면 null
        "ai": inline_serializer(
            "AiConnection",
            {
                "provider": serializers.CharField(),
                "model": serializers.CharField(),
                "ok": serializers.BooleanField(),
                "tokens_this_week": serializers.IntegerField(
                    help_text="지난 7일 동안 MR 메시지 작성에 쓴 토큰"
                ),
            },
            allow_null=True,
        ),
    },
)


class ConnectionsView(APIView):
    """고른 프로젝트의 GitLab · MM 연결 상태와 AI 연결 상태 (읽기 전용). 마지막 수신이 24시간 안이면 ok.
    AI는 GMS 키가 있으면 연결됨 (모든 프로젝트 공통)."""

    @extend_schema(parameters=[PROJECT_HEADER], responses={200: ConnectionStatus})
    def get(self, request):
        project = current_project(request)
        since = timezone.now() - timedelta(hours=24)

        def fresh(at):
            return at is not None and at >= since

        def iso(at):
            return serializers.DateTimeField().to_representation(at) if at else None

        # 12/15: projects.last_*_event_at을 채우는 곳이 없어서 events에서 바로 읽는다.
        # 12/18: 백필(data.via = backfill)이 넣은 행은 뺀다. 웹훅이 끊겨도 백필이 돌면 정상으로 보이기 때문.
        # 백필 마지막 실행 시각은 파이프라인 상태 화면에서 따로 보여 준다
        def last_at(source):
            # exclude(data__via=...)만 쓰면 via 키가 없는 웹훅 행(NULL 비교)까지 빠진다
            not_backfill = Q(data__via__isnull=True) | ~Q(data__via="backfill")
            rows = Event.objects.filter(not_backfill, source=source, project=project)
            return rows.aggregate(at=Max("received_at"))["at"]

        gl_at = last_at("gitlab")
        mm_at = last_at("mattermost")
        return Response(
            {
                "gitlab": {
                    "project_path": project.path,
                    "web_url": project.web_url,
                    "last_event_at": iso(gl_at),
                    "ok": fresh(gl_at),
                },
                "mattermost": {
                    "channel_name": project.mm_channel_name,
                    "last_event_at": iso(mm_at),
                    "ok": fresh(mm_at),
                },
                "ai": ai_connection(),
            }
        )


def ai_connection() -> dict | None:
    """MR 메시지 작성(AI) 연결 상태. 키가 있으면 연결됨으로 보고, 지난 7일 동안 쓴 토큰을 같이 준다
    (외부 AI 비용을 팀이 볼 수 있게, 12/18 #32).
    키가 맞는지는 실제로 불러 봐야 알아서 따로 확인하지 않는다."""
    if not settings.GMS_KEY:
        return None
    from mrwriter.models import MrDraft  # mrwriter가 members를 가져다 써서 여기선 늦게 가져온다

    week = MrDraft.objects.filter(created_at__gte=timezone.now() - timedelta(days=7))
    tokens = week.aggregate(n=Sum("tokens_used"))["n"] or 0
    return {"provider": "SSAFY GMS", "model": settings.LLM_MODEL, "ok": True, "tokens_this_week": tokens}
