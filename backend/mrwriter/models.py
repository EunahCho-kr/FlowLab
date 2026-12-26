"""MR 메시지 작성(확장, ERD v0.3 mr_drafts). 쓰는 쪽: 백엔드 MR 메시지 API.

events와는 외래 키로 묶지 않는다. 같은 (project, branch)의 push·commit 행이 근거이고,
based_on_after_sha로 "어느 push까지 봤는지", sources[].refs로 "어느 커밋에서 나온 문장인지"를 남긴다.
"""

from django.db import models

from members.models import Member, Project, SingletonModel


class MrDraft(models.Model):
    """[MR 메시지 만들기]·[다시 만들기]를 누를 때마다 한 줄. 화면을 다시 열면 마지막 줄을 보여 준다."""

    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="mr_drafts")
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="mr_drafts")  # 만든 사람
    branch = models.CharField(max_length=200, db_index=True)  # 소스 브랜치
    issue_iid = models.IntegerField(null=True, blank=True)  # 만들 때 쓴 이슈 (브랜치 이름 또는 고른 것)
    based_on_after_sha = models.CharField(max_length=40)  # 만들 때 마지막 push의 after_sha (stale 판단)
    push_count = models.IntegerField()  # 근거로 쓴 push 수
    title = models.CharField(max_length=300)
    body = models.TextField()
    # [{"section", "text", "refs": {"commit": [...], "file": [...], "issue": [...], "branch": [...]}}] (#32).
    # #32 전 행은 [{"text", "type", "refs": [...]}]이고, API가 읽을 때 지금 모양으로 바꾼다
    # (prompt.normalize_sources)
    sources = models.JSONField(default=list)
    # 검색(F1306)이 찾아 AI에 보낸 비슷한 지난 MR [{"iid", "title", "url"}] (#32).
    # 인용됐으면 sources refs.mr에도 있다
    past_mrs = models.JSONField(default=list)
    # AI가 열린 이슈 중에서 추천한 관련 이슈 {"iid", "title"}. 본문의 Closes는 사람이 고른다 (#41)
    suggested_issue = models.JSONField(null=True, blank=True)
    # 코드 diff를 AI에 실제로 보냈는지 (설정이 켜져 있고, GitLab에서 읽었고, 거른 뒤에도 남았을 때)
    sent_diff = models.BooleanField(default=False)
    model = models.CharField(max_length=50, null=True, blank=True)  # 쓴 LLM 이름
    tokens_used = models.IntegerField(null=True, blank=True)  # 이 초안에 쓴 토큰 (GMS usage.total_tokens)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "mr_drafts"

    def __str__(self) -> str:
        return f"{self.branch} {self.title}"


class MrWriterSettings(SingletonModel):
    """MR 메시지 작성 설정 (한 줄, API 명세 4.7 settings/mr-writer). 팀 전체에 적용된다.

    지금 바꿀 수 있는 건 코드 diff 보내기 하나다. 템플릿 경로·제목 머리말·커밋 메시지·파일 이름·이슈 내용·
    이전 초안은 코드에 고정돼 있고 API로는 읽기만 한다.
    """

    # 켜면 바뀐 코드 줄(GitLab compare diff)이 외부 AI(SSAFY GMS)로 나간다. diff까지 종합해야 쓸 만한 초안이
    # 나와서 12/18부터 기본으로 켠다(#32, 기획서 v0.9의 "기본 꺼짐"을 바꿈). 화면의 주의 문구는 그대로 둔다
    send_code_diff = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(Member, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        db_table = "mr_writer_settings"
