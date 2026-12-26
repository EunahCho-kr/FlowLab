"""관리자 화면 (/admin): 프로젝트 등록 (ADR-002, ERD v0.4).

프로젝트 하나 = GitLab 레포 하나 + MM 채널 하나 + 비밀 값 4개 + 팀원.
비밀 값 칸은 넣기만 한다. 저장한 값은 다시 보여 주지 않고 "저장됨"만 보인다. 비워 두면 그대로 둔다.
"""

from django import forms
from django.conf import settings
from django.contrib import admin

from .models import Member, Project, ProjectMember, Role
from .secrets import SecretsKeyMissing, encrypt

admin.site.site_header = "FlowLab 관리"
admin.site.site_title = "FlowLab 관리"
admin.site.index_title = "프로젝트 · 팀원"


def _secret_field(label: str, help_text: str) -> forms.CharField:
    return forms.CharField(
        label=label,
        required=False,
        strip=True,
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password", "size": 60}),
        help_text=help_text + " 비워 두면 저장된 값을 그대로 둬요.",
    )


class ProjectForm(forms.ModelForm):
    webhook_secret = _secret_field(
        "GitLab 웹훅 secret",
        "레포 Settings → Webhooks에서 우리 수신 주소로 웹훅을 만들 때 직접 정한 문자열 (X-Gitlab-Token).",
    )
    api_token = _secret_field(
        "GitLab API 토큰",
        "레포 Settings → Access Tokens에서 read_api 권한으로 만든 Project Access Token.",
    )
    outgoing_token = _secret_field(
        "MM Outgoing 웹훅 토큰",
        "채널의 Integrations → Outgoing Webhooks를 이 채널로 만들면 나오는 토큰.",
    )
    incoming_url = _secret_field(
        "MM Incoming 웹훅 URL",
        "채널의 Integrations → Incoming Webhooks를 이 채널로 만들면 나오는 주소. 알림이 여기로 가요.",
    )

    class Meta:
        model = Project
        fields = ["id", "path", "web_url", "default_branch", "mm_channel_id", "mm_channel_name", "is_active"]
        labels = {
            "id": "GitLab 프로젝트 ID",
            "path": "레포 경로",
            "web_url": "레포 주소",
            "default_branch": "기본 브랜치",
            "mm_channel_id": "MM 채널 ID",
            "mm_channel_name": "MM 채널 이름",
            "is_active": "연결 중",
        }
        help_texts = {
            "id": "레포 첫 화면 제목 아래에 보이는 숫자 (Project ID).",
            "path": "예: tjdgus1947/final-pjt",
            "web_url": "비워 두면 GITLAB_BASE_URL + 레포 경로로 채워요.",
            "mm_channel_id": "채널 이름 옆 ⓘ → 채널 ID (26자). 이 채널 메시지가 이 프로젝트 것이 돼요.",
            "mm_channel_name": "설정 화면에 #이름으로 보여요. 예: final-pjt",
            "is_active": "끄면 드롭다운에서 빠지고 새 이벤트를 받지 않아요. 지우지 말고 꺼 주세요.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["web_url"].required = False
        if self.instance.pk:  # GitLab 프로젝트 ID는 항목·이벤트 키에 들어가서 바꾸지 않는다
            self.fields["id"].disabled = True

    def clean_path(self):
        return self.cleaned_data["path"].strip().strip("/")

    def clean_mm_channel_id(self):
        return self.cleaned_data.get("mm_channel_id") or None

    def clean_mm_channel_name(self):
        return (self.cleaned_data.get("mm_channel_name") or "").lstrip("#") or None

    def clean(self):
        data = super().clean()
        if not data.get("web_url") and data.get("path"):
            data["web_url"] = f"{settings.GITLAB_BASE_URL.rstrip('/')}/{data['path']}"
            self.instance.web_url = data["web_url"]
        if data.get("api_token") or data.get("incoming_url"):
            try:  # 암호화 키가 없거나 깨졌으면 저장 전에 알려 준다
                encrypt("check")
            except SecretsKeyMissing as e:
                raise forms.ValidationError(f"{e} .env에 넣고 백엔드를 다시 띄워 주세요.") from e
        return data

    def save(self, commit=True):
        project = super().save(commit=False)
        d = self.cleaned_data
        project.set_secrets(
            webhook_secret=d.get("webhook_secret"),
            api_token=d.get("api_token"),
            outgoing_token=d.get("outgoing_token"),
            incoming_url=d.get("incoming_url"),
        )
        if commit:
            project.save()
            self.save_m2m()
        return project


class ProjectMemberForm(forms.ModelForm):
    """팀원 한 줄 + 이 프로젝트에서의 역할 (ERD v0.4 확인 필요 9). 역할은 through 모델이라 칸을 따로 둔다."""

    roles = forms.ModelMultipleChoiceField(
        label="이 프로젝트에서의 역할",
        queryset=Role.objects.all(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = ProjectMember
        fields = ["member"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["roles"].label_from_instance = lambda r: r.name
        if self.instance.pk:
            self.fields["roles"].initial = self.instance.role_codes()

    def _save_m2m(self):
        super()._save_m2m()
        self.instance.set_roles([r.code for r in self.cleaned_data.get("roles", [])])


class ProjectMemberInline(admin.TabularInline):
    model = ProjectMember
    form = ProjectMemberForm
    fields = ["member", "roles"]
    extra = 1
    autocomplete_fields = ["member"]
    verbose_name = "팀원"
    verbose_name_plural = "팀원 (이 프로젝트를 드롭다운에서 고를 수 있는 사람)"


def _saved(value) -> str:
    return "저장됨" if value else "—"


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    form = ProjectForm
    inlines = [ProjectMemberInline]
    list_display = ["path", "id", "mm_channel_name", "is_active", "member_count", "secrets_state"]
    list_filter = ["is_active"]
    search_fields = ["path", "mm_channel_name"]
    readonly_fields = [
        "saved_webhook_secret", "saved_api_token", "saved_outgoing_token", "saved_incoming_url",
    ]
    fieldsets = [
        ("GitLab 레포", {"fields": ["id", "path", "web_url", "default_branch"]}),
        ("Mattermost 채널", {"fields": ["mm_channel_id", "mm_channel_name"]}),
        (
            "비밀 값 (넣기만 해요)",
            {
                "fields": [
                    ("webhook_secret", "saved_webhook_secret"),
                    ("api_token", "saved_api_token"),
                    ("outgoing_token", "saved_outgoing_token"),
                    ("incoming_url", "saved_incoming_url"),
                ],
                "description": "검증에만 쓰는 값은 해시로, 꺼내 써야 하는 값은 암호화해서 저장해요. "
                "처음 프로젝트(.env의 GITLAB_PROJECT_ID)는 칸이 비어 있으면 .env 값을 써요.",
            },
        ),
        ("상태", {"fields": ["is_active"]}),
    ]

    @admin.display(description="팀원 수")
    def member_count(self, obj):
        return obj.project_members.count()

    @admin.display(description="비밀 값 (웹훅·API·Outgoing·Incoming)")
    def secrets_state(self, obj):
        values = [obj.gitlab_webhook_secret_hash, obj.gitlab_api_token_enc, obj.mm_outgoing_token_hash,
                  obj.mm_incoming_webhook_url_enc]
        return " · ".join("○" if v else "×" for v in values)

    @admin.display(description="저장된 값")
    def saved_webhook_secret(self, obj):
        return _saved(obj.gitlab_webhook_secret_hash)

    @admin.display(description="저장된 값")
    def saved_api_token(self, obj):
        return _saved(obj.gitlab_api_token_enc)

    @admin.display(description="저장된 값")
    def saved_outgoing_token(self, obj):
        return _saved(obj.mm_outgoing_token_hash)

    @admin.display(description="저장된 값")
    def saved_incoming_url(self, obj):
        return _saved(obj.mm_incoming_webhook_url_enc)


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    """프로젝트 팀원을 고를 때 찾으려고 등록한다. 팀원 정보는 설정 화면(팀원 · 계정 연결)에서 고친다."""

    list_display = ["name", "gitlab_username", "mm_username", "is_active"]
    search_fields = ["name", "gitlab_username", "mm_username"]
    list_filter = ["is_active"]
    fields = [
        "name", "gitlab_username", "gitlab_user_id", "mm_username",
        "emails", "owned_paths", "is_active", "user",
    ]
    raw_id_fields = ["user"]
