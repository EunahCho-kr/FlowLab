"""팀원 · 역할 · 프로젝트 · 규칙 · 설정값 (ERD 4장). 쓰는 쪽: 백엔드 설정 API. 읽는 쪽: Flink, 백엔드."""

import datetime

from django.conf import settings
from django.db import models


class Role(models.Model):
    code = models.CharField(max_length=20, primary_key=True)  # frontend · backend · data
    name = models.CharField(max_length=20)

    class Meta:
        db_table = "roles"

    def __str__(self) -> str:
        return self.code


class Member(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="member"
    )
    name = models.CharField(max_length=50)
    gitlab_username = models.CharField(max_length=100, unique=True)
    gitlab_user_id = models.BigIntegerField(null=True, blank=True, unique=True)
    mm_username = models.CharField(max_length=100, null=True, blank=True, unique=True)
    emails = models.JSONField(default=list, blank=True)  # 커밋 작성자 대조용 (웹훅 커밋엔 이메일만 온다)
    owned_paths = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    roles = models.ManyToManyField(Role, through="MemberRole", related_name="members")  # v0.4부터 안 씀
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "members"
        ordering = ["id"]

    def __str__(self) -> str:
        return self.name

    def role_codes(self, project_id: int | None) -> list[str]:
        """그 프로젝트에서의 역할 (v0.4, ERD 확인 필요 9). 프로젝트가 없거나 그 프로젝트 팀원이 아니면 [].
        여러 사람을 한 번에 볼 때는 ROLES_PREFETCH로 미리 가져온다."""
        if project_id is None:
            return []
        for pm in self.project_members.all():
            if pm.project_id == project_id:
                return pm.role_codes()
        return []


# Member를 가져올 때 같이 붙인다 (role_codes의 N+1 방지). 다른 모델에서 따라갈 때는 "actor_member__" + 이것
ROLES_PREFETCH = "project_members__project_member_roles"


class MemberRole(models.Model):
    """사람마다 하나인 역할. v0.4부터 안 쓴다(→ ProjectMemberRole). 예전 데이터 확인용으로 테이블만 둔다."""

    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="member_roles")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, db_column="role_code")

    class Meta:
        db_table = "member_roles"
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["member", "role"], name="uq_member_roles_member_role")]


class Project(models.Model):
    """연결한 프로젝트 = GitLab 레포 하나 + MM 채널 하나 (ERD v0.4, ADR-002). 관리자가 /admin에서 등록한다.

    비밀 값은 해시(_hash)·암호화(_enc)로만 둔다(members/secrets.py). 처음 프로젝트(.env의 GITLAB_PROJECT_ID)는
    칸이 비어 있으면 .env 값으로 대신한다 (파이프라인이 projects를 읽기 전까지의 호환).
    """

    id = models.BigIntegerField(primary_key=True)  # GitLab 프로젝트 ID 그대로
    path = models.CharField(max_length=200)
    web_url = models.CharField(max_length=300)
    default_branch = models.CharField(max_length=100, default="develop")
    mm_channel_id = models.CharField(max_length=50, null=True, blank=True, unique=True)
    mm_channel_name = models.CharField(max_length=100, null=True, blank=True)
    last_gitlab_event_at = models.DateTimeField(null=True, blank=True)  # 안 씀 (12/15)
    last_mm_event_at = models.DateTimeField(null=True, blank=True)  # 안 씀 (12/15)
    gitlab_webhook_secret_hash = models.CharField(max_length=64, null=True, blank=True)
    gitlab_api_token_enc = models.TextField(null=True, blank=True)
    mm_outgoing_token_hash = models.CharField(max_length=64, null=True, blank=True)
    mm_incoming_webhook_url_enc = models.TextField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    members = models.ManyToManyField("Member", through="ProjectMember", related_name="projects", blank=True)

    class Meta:
        db_table = "projects"
        ordering = ["path"]

    def __str__(self) -> str:
        return self.path

    @property
    def name(self) -> str:
        """드롭다운에 보이는 이름. path의 마지막 칸 (tjdgus1947/final-pjt → final-pjt)."""
        return self.path.rstrip("/").rsplit("/", 1)[-1]

    @property
    def is_env_project(self) -> bool:
        return bool(settings.GITLAB_PROJECT_ID) and self.pk == settings.GITLAB_PROJECT_ID

    def api_token(self) -> str:
        from .secrets import decrypt

        token = decrypt(self.gitlab_api_token_enc)
        return token or (settings.GITLAB_API_TOKEN if self.is_env_project else "")

    def incoming_webhook_url(self) -> str:
        from .secrets import decrypt

        url = decrypt(self.mm_incoming_webhook_url_enc)
        return url or (settings.MM_INCOMING_WEBHOOK_URL if self.is_env_project else "")

    def set_secrets(
        self, *, webhook_secret=None, api_token=None, outgoing_token=None, incoming_url=None
    ) -> None:
        """넣은 값만 바꾼다(None·빈 값은 그대로). 저장은 부르는 쪽이 한다."""
        from .secrets import encrypt, hash_secret

        if webhook_secret:
            self.gitlab_webhook_secret_hash = hash_secret(webhook_secret)
        if outgoing_token:
            self.mm_outgoing_token_hash = hash_secret(outgoing_token)
        if api_token:
            self.gitlab_api_token_enc = encrypt(api_token)
        if incoming_url:
            self.mm_incoming_webhook_url_enc = encrypt(incoming_url)


class ProjectMember(models.Model):
    """누가 어느 프로젝트의 팀원인지 (ERD v0.4). 드롭다운·팀 현황·설정 팀원 표가 이걸로 정해진다."""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="project_members")
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="project_members")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_members"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["project", "member"], name="uq_project_members_project_member")
        ]

    def __str__(self) -> str:
        return f"{self.project} · {self.member}"

    def role_codes(self) -> list[str]:
        return [r.role_id for r in self.project_member_roles.all()]

    def set_roles(self, codes) -> None:
        ProjectMemberRole.objects.filter(project_member=self).exclude(role_id__in=codes).delete()
        for code in codes:
            ProjectMemberRole.objects.get_or_create(project_member=self, role_id=code)


class ProjectMemberRole(models.Model):
    """그 프로젝트에서의 역할 (ERD v0.4 확인 필요 9). 여러 개일 수 있고 비어 있어도 된다.
    규칙(rule_roles)은 공통이고, Flink가 MR 프로젝트에서의 역할로 사람을 찾는다."""

    project_member = models.ForeignKey(
        ProjectMember, on_delete=models.CASCADE, related_name="project_member_roles"
    )
    role = models.ForeignKey(Role, on_delete=models.PROTECT, db_column="role_code")

    class Meta:
        db_table = "project_member_roles"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["project_member", "role"], name="uq_project_member_roles_pm_role")
        ]


class Subtype(models.TextChoices):
    API_BREAKING = "api_breaking", "API 변경"
    API_ADDITIVE = "api_additive", "API 추가"
    DB_MIGRATION = "db_migration", "DB 변경"
    DEPENDENCY = "dependency", "실행 환경"
    ENV = "env", "환경변수"
    MODEL = "model", "공통 모델"


class Rule(models.Model):
    """변경(확정) 항목을 만드는 기준. id는 item_key에 들어가므로 바꾸지 않는다."""

    patterns = models.JSONField()
    subtype = models.CharField(max_length=30, choices=Subtype.choices)
    notify_all = models.BooleanField(default=False)
    include_recent_worker = models.BooleanField(default=False)
    notice_text = models.CharField(max_length=200, null=True, blank=True)
    enabled = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    roles = models.ManyToManyField(Role, through="RuleRole", related_name="rules")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "rules"
        ordering = ["sort_order", "id"]


class RuleRole(models.Model):
    rule = models.ForeignKey(Rule, on_delete=models.CASCADE, related_name="rule_roles")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, db_column="role_code")

    class Meta:
        db_table = "rule_roles"
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["rule", "role"], name="uq_rule_roles_rule_role")]


class SingletonModel(models.Model):
    """한 줄짜리 설정 테이블 (id = 1)."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class DetectionSettings(SingletonModel):
    """항목 종류별 대기 시간 (판정규칙 v2.0 8장). Flink가 60초마다 읽는다. 아래 세 칸(mention·recent·participating)은 12/14부터 안 씀."""

    review_wait_minutes = models.PositiveIntegerField(default=1440)
    comment_wait_minutes = models.PositiveIntegerField(default=1440)
    mm_wait_minutes = models.PositiveIntegerField(default=1440)
    merge_wait_minutes = models.PositiveIntegerField(default=1440)
    issue_wait_minutes = models.PositiveIntegerField(default=4320)
    unassigned_wait_minutes = models.PositiveIntegerField(default=2880)
    change_wait_minutes = models.PositiveIntegerField(default=120)
    mention_window_before_minutes = models.PositiveIntegerField(default=30)
    recent_worker_days = models.PositiveIntegerField(default=14)
    recent_worker_min_commits = models.PositiveIntegerField(default=2)
    participating_days = models.PositiveIntegerField(default=14)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(Member, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        db_table = "detection_settings"


class NotificationSettings(models.Model):
    """MM 알림 설정. 프로젝트마다 한 줄 (12/22, 그 전엔 모든 프로젝트 공통 한 줄).
    알림이 그 프로젝트 채널로 가므로 켜고 끄기·조용한 시간도 그 팀이 정한다."""

    project = models.OneToOneField(Project, on_delete=models.CASCADE, related_name="notification_settings")
    gap_alert_enabled = models.BooleanField(default=True)
    cc_actor = models.BooleanField(default=True)
    close_alert_enabled = models.BooleanField(default=True)
    quiet_start = models.TimeField(default=datetime.time(22, 0))  # 한국 시간
    quiet_end = models.TimeField(default=datetime.time(8, 0))  # 한국 시간
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(Member, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        db_table = "notification_settings"

    @classmethod
    def for_project(cls, project_id: int | None) -> "NotificationSettings":
        """그 프로젝트의 설정. 처음이면 기본값으로 만든다. 프로젝트를 모르면(옛 항목) 저장 안 한 기본값."""
        if project_id and Project.objects.filter(pk=project_id).exists():
            return cls.objects.get_or_create(project_id=project_id)[0]
        return cls()
