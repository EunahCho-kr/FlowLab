from rest_framework import serializers

from .models import DetectionSettings, Member, NotificationSettings, Project, Role, Rule, Subtype


def role_codes_field():
    return serializers.ListField(child=serializers.CharField(max_length=20), allow_empty=True)


def validate_role_codes(codes: list[str]) -> list[str]:
    known = set(Role.objects.values_list("code", flat=True))
    unknown = sorted(set(codes) - known)
    if unknown:
        raise serializers.ValidationError(f"없는 역할: {', '.join(unknown)}")
    return list(dict.fromkeys(codes))  # 순서 유지하며 중복 제거


class MemberSummarySerializer(serializers.ModelSerializer):
    """공통 객체 Member (API 명세서 2장). roles는 context의 project_id 기준 (v0.4, 없으면 [])."""

    member_id = serializers.IntegerField(source="id", read_only=True)
    roles = serializers.SerializerMethodField()

    class Meta:
        model = Member
        fields = ["member_id", "name", "roles", "mm_username"]

    def get_roles(self, obj: Member) -> list[str]:
        return obj.role_codes(self.context.get("project_id"))


# 응답 안 Member의 roles를 이 객체(항목·일정)의 프로젝트 기준으로 맞춘다 (API 명세 v0.4 2장).
# 목록이면 객체마다 context의 project_id를 바꿔 끼운다. (docstring을 쓰면 openapi 설명으로 새어 나가서 주석)
class ProjectRolesMixin:
    def to_representation(self, instance):
        self.context["project_id"] = instance.project_id
        return super().to_representation(instance)


class ProjectSummarySerializer(serializers.Serializer):
    project_id = serializers.IntegerField()
    name = serializers.CharField(help_text="path의 마지막 칸")
    path = serializers.CharField()
    web_url = serializers.CharField()
    mm_channel_name = serializers.CharField(allow_null=True)


class ProjectListSerializer(serializers.Serializer):
    """GET /api/projects (v0.4). 문서용. 응답은 뷰에서 row()로 만든다."""

    default_project_id = serializers.IntegerField(allow_null=True)
    projects = ProjectSummarySerializer(many=True)

    @staticmethod
    def row(p: Project) -> dict:
        return {
            "project_id": p.id,
            "name": p.name,
            "path": p.path,
            "web_url": p.web_url,
            "mm_channel_name": p.mm_channel_name,
        }


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)


# ---- 설정: 팀원 ----


class MemberSettingSerializer(serializers.Serializer):
    member_id = serializers.IntegerField(required=False, allow_null=True)
    name = serializers.CharField(max_length=50)
    roles = role_codes_field()
    gitlab_username = serializers.CharField(max_length=100)
    mm_username = serializers.CharField(max_length=100, allow_null=True, required=False, default=None)
    owned_paths = serializers.ListField(
        child=serializers.CharField(max_length=300), required=False, default=list
    )
    is_active = serializers.BooleanField(required=False, default=True)

    def validate_roles(self, value):
        return validate_role_codes(value)

    def validate_mm_username(self, value):
        return value or None  # 빈 문자열은 null로

    @staticmethod
    def to_dict(m: Member, project_id: int) -> dict:
        return {
            "member_id": m.id,
            "name": m.name,
            "roles": m.role_codes(project_id),
            "gitlab_username": m.gitlab_username,
            "mm_username": m.mm_username,
            "owned_paths": m.owned_paths,
            "is_active": m.is_active,
        }


class MemberSettingsSerializer(serializers.Serializer):
    members = MemberSettingSerializer(many=True)

    def validate_members(self, rows):
        errors = {}
        for field in ("gitlab_username", "mm_username"):
            seen: dict[str, int] = {}
            for i, row in enumerate(rows):
                v = row.get(field)
                if v is None:
                    continue
                if v in seen:
                    errors.setdefault(str(i), {})[field] = [f"{seen[v]}번째 줄과 겹쳐요."]
                seen[v] = i
        ids = [r["member_id"] for r in rows if r.get("member_id")]
        if len(ids) != len(set(ids)):
            errors["member_id"] = ["같은 member_id가 두 번 있어요."]
        missing = set(ids) - set(Member.objects.filter(id__in=ids).values_list("id", flat=True))
        if missing:
            errors["member_id"] = [f"없는 팀원: {sorted(missing)}"]
        if errors:
            raise serializers.ValidationError(errors)
        return rows


# ---- 설정: 규칙 ----


class RuleSettingSerializer(serializers.Serializer):
    id = serializers.IntegerField(required=False, allow_null=True)
    patterns = serializers.ListField(child=serializers.CharField(max_length=300), allow_empty=False)
    subtype = serializers.ChoiceField(choices=Subtype.choices)
    notify_roles = role_codes_field()
    notify_all = serializers.BooleanField(default=False)
    include_recent_worker = serializers.BooleanField(default=False)
    notice_text = serializers.CharField(
        max_length=200, allow_null=True, allow_blank=True, required=False, default=None
    )
    enabled = serializers.BooleanField(default=True)

    def validate_notify_roles(self, value):
        return validate_role_codes(value)

    def validate_notice_text(self, value):
        return value or None

    def validate(self, attrs):
        if attrs["notify_all"]:
            attrs["notify_roles"] = []  # 팀 전체면 역할은 비운다 (ERD rule_roles)
        elif not attrs["notify_roles"] and not attrs["include_recent_worker"]:
            raise serializers.ValidationError(
                "알릴 사람이 없어요. 팀 전체, 역할, 최근 작업자 중 하나는 골라 주세요."
            )
        return attrs

    @staticmethod
    def to_dict(r: Rule) -> dict:
        return {
            "id": r.id,
            "patterns": r.patterns,
            "subtype": r.subtype,
            "notify_roles": [rr.role_id for rr in r.rule_roles.all()],
            "notify_all": r.notify_all,
            "include_recent_worker": r.include_recent_worker,
            "notice_text": r.notice_text,
            "enabled": r.enabled,
        }


class RuleSettingsSerializer(serializers.Serializer):
    rules = RuleSettingSerializer(many=True)

    def validate_rules(self, rows):
        ids = [r["id"] for r in rows if r.get("id")]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("같은 id가 두 번 있어요.")
        missing = set(ids) - set(Rule.objects.filter(id__in=ids).values_list("id", flat=True))
        if missing:
            raise serializers.ValidationError(f"없는 규칙: {sorted(missing)}")
        return rows


# ---- 설정: 기준값 · 알림 ----


class ThresholdSettingsSerializer(serializers.ModelSerializer):
    """MVP 4묶음 대기 시간(분). 1분 ~ 7일. comment는 issue_comment에도 쓴다.
    확장 칸(mm · unassigned · change)은 DB에 남아 있지만 API에는 안 나온다 (API 명세 v0.3 4.7)."""

    class Meta:
        model = DetectionSettings
        fields = [
            "review_wait_minutes",
            "comment_wait_minutes",
            "merge_wait_minutes",
            "issue_wait_minutes",
        ]
        extra_kwargs = {f: {"min_value": 1, "max_value": 10080} for f in fields}


class NotificationSettingsSerializer(serializers.ModelSerializer):
    quiet_start = serializers.TimeField(format="%H:%M", input_formats=["%H:%M"])
    quiet_end = serializers.TimeField(format="%H:%M", input_formats=["%H:%M"])

    class Meta:
        model = NotificationSettings
        fields = ["gap_alert_enabled", "cc_actor", "close_alert_enabled", "quiet_start", "quiet_end"]
