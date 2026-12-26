"""이벤트 · 항목 (ERD v0.3 4장).

events · items · item_recipients는 Flink만 쓴다. 백엔드는 읽기만 한다 (API 명세 v0.3 1장 "항목은 읽기만").
item_commits(12/14~)와 item_actions(v0.3~)는 안 쓰지만 예전 행이 있어서 테이블은 남긴다.
"""

from django.db import models

from members.models import Member, Project, Role, Subtype


class ItemSubtype(models.TextChoices):
    """change는 규칙 subtype, review는 request, comment는 코멘트 머리말 (판정규칙 v2.0)."""

    API_BREAKING = Subtype.API_BREAKING.value, Subtype.API_BREAKING.label
    API_ADDITIVE = Subtype.API_ADDITIVE.value, Subtype.API_ADDITIVE.label
    DB_MIGRATION = Subtype.DB_MIGRATION.value, Subtype.DB_MIGRATION.label
    DEPENDENCY = Subtype.DEPENDENCY.value, Subtype.DEPENDENCY.label
    ENV = Subtype.ENV.value, Subtype.ENV.label
    MODEL = Subtype.MODEL.value, Subtype.MODEL.label
    REQUEST = "request", "리뷰 요청"
    REQUIRED = "required", "필수"
    QUESTION = "question", "질문"
    SUGGESTION = "suggestion", "제안"


class Kind(models.TextChoices):
    """MVP 5가지 + 확장 3가지 (판정규칙 v2.1). 확장(mm · unassigned · change)은 API가 내려주지 않는다."""

    REVIEW = "review", "리뷰 요청"
    COMMENT = "comment", "코멘트 답변"
    ISSUE_COMMENT = "issue_comment", "이슈 코멘트 답변"
    MM = "mm", "MM 요청"
    MERGE = "merge", "머지 대기"
    ISSUE = "issue", "이슈 처리"
    UNASSIGNED = "unassigned", "담당자 없음"
    CHANGE = "change", "리뷰어 필요"


class Status(models.TextChoices):
    WAITING = "waiting", "대기"
    GAP = "gap", "정체"
    RESOLVED = "resolved", "해결"
    DISMISSED = "dismissed", "관련 없음"


class ResolutionMethod(models.TextChoices):
    AUTO = "auto", "자동"
    MANUAL = "manual", "수동"


class Signal(models.TextChoices):
    """항목을 닫은 신호 (Kafka 명세 v1.3 7장 closed.signal)."""

    MR_APPROVED = "mr_approved"
    MR_UNAPPROVED = "mr_unapproved"
    MR_MERGED = "mr_merged"
    MR_CLOSED = "mr_closed"
    MR_COMMENT = "mr_comment"
    ISSUE_COMMENT = "issue_comment"
    RESOLVED_REPLY = "resolved_reply"
    ASKER_RESOLVED = "asker_resolved"  # 판정규칙 v2.2 (12/18): 질문한 사람의 "해결했어요" 답글
    PREFIX_REMOVED = "prefix_removed"  # 판정규칙 v2.4 (12/20): 코멘트를 고쳐 머리말을 지움
    REVIEWER_REMOVED = "reviewer_removed"
    REVIEWER_ADDED = "reviewer_added"
    ASSIGNED = "assigned"
    UNASSIGNED = "unassigned"
    ISSUE_CLOSED = "issue_closed"
    ACKNOWLEDGE = "acknowledge"
    DISMISS = "dismiss"


# 화면 종류 필터 4묶음 (API 명세 v0.3 1장 코드값). 여기 없는 kind(확장)는 API에 안 나온다
GROUP = {
    Kind.REVIEW: "review",
    Kind.COMMENT: "comment",
    Kind.ISSUE_COMMENT: "comment",
    Kind.MERGE: "merge",
    Kind.ISSUE: "issue",
}
GROUPS = ("review", "comment", "merge", "issue")
MVP_KINDS = tuple(GROUP)


class Action(models.TextChoices):
    """12/14 전 버튼 기록(item_actions)의 값. v0.3부터 버튼이 없어서 새로 생기지 않는다."""

    DISMISS = "dismiss", "관련 없어요"


class RecipientReason(models.TextChoices):
    REVIEWER = "reviewer", "리뷰어"
    AUTHOR = "author", "작성자"
    ASSIGNEE = "assignee", "담당자"
    MENTIONED = "mentioned", "멘션됨"
    TEAM = "team", "팀 전체"
    RULE = "rule", "규칙 역할"


class Item(models.Model):
    item_key = models.CharField(max_length=300, unique=True)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="items")
    kind = models.CharField(max_length=20, choices=Kind.choices, db_index=True)
    subtype = models.CharField(max_length=30, choices=ItemSubtype.choices, null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, db_index=True)
    title = models.CharField(max_length=300)
    summary = models.JSONField(default=list)
    actor_member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="acted_items")
    target_commit_sha = models.CharField(max_length=40, null=True, blank=True)
    target_mr_iid = models.IntegerField(null=True, blank=True)
    target_branch = models.CharField(max_length=200, null=True, blank=True)
    files = models.JSONField(default=list)
    spec_diff = models.JSONField(null=True, blank=True)
    changed_at = models.DateTimeField()
    due_at = models.DateTimeField()
    gap_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_method = models.CharField(
        max_length=10, choices=ResolutionMethod.choices, null=True, blank=True
    )
    resolution_signal = models.CharField(max_length=30, choices=Signal.choices, null=True, blank=True)
    resolved_by_member = models.ForeignKey(
        Member, null=True, blank=True, on_delete=models.SET_NULL, related_name="resolved_items"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "items"
        indexes = [
            models.Index(fields=["status", "kind"], name="ix_items_status_kind"),
            models.Index(fields=["actor_member", "status"], name="ix_items_actor_status"),
        ]

    def __str__(self) -> str:
        return self.item_key


class ItemRecipient(models.Model):
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="recipients")
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="received_items")
    reason = models.CharField(max_length=20, choices=RecipientReason.choices)
    role = models.ForeignKey(Role, null=True, blank=True, on_delete=models.SET_NULL, db_column="role_code")
    acknowledged_at = models.DateTimeField(null=True, blank=True)  # 확장 mm용. MVP에서는 비어 있다
    dismissed_at = models.DateTimeField(null=True, blank=True)  # 리뷰어에서 빠짐 · 담당자가 바뀜

    class Meta:
        db_table = "item_recipients"
        constraints = [
            models.UniqueConstraint(fields=["item", "member"], name="uq_item_recipients_item_member")
        ]


class ItemCommit(models.Model):
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="commits")
    commit_sha = models.CharField(max_length=40, db_index=True)
    added_at = models.DateTimeField()

    class Meta:
        db_table = "item_commits"
        constraints = [
            models.UniqueConstraint(fields=["item", "commit_sha"], name="uq_item_commits_item_sha")
        ]


class Event(models.Model):
    """events.collab에 들어온 이벤트 그대로."""

    event_id = models.UUIDField(unique=True)
    dedup_key = models.CharField(max_length=200, unique=True)
    schema_version = models.SmallIntegerField()
    source = models.CharField(max_length=20, db_index=True)  # gitlab · mattermost · app
    event_type = models.CharField(max_length=30, db_index=True)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="events")
    actor_member = models.ForeignKey(
        Member, null=True, blank=True, on_delete=models.SET_NULL, related_name="events"
    )
    commit_sha = models.CharField(max_length=40, null=True, blank=True, db_index=True)
    branch = models.CharField(max_length=200, null=True, blank=True)
    mr_iid = models.IntegerField(null=True, blank=True, db_index=True)
    issue_iid = models.IntegerField(null=True, blank=True)
    post_id = models.CharField(max_length=50, null=True, blank=True)
    item = models.ForeignKey(Item, null=True, blank=True, on_delete=models.SET_NULL, related_name="events")
    data = models.JSONField()
    occurred_at = models.DateTimeField(db_index=True)
    received_at = models.DateTimeField()
    stored_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "events"
        # MR 메시지 작성(확장)이 브랜치별 push·commit을 모은다. 인덱스만 더하고 칸은 안 바꾼다(Flink가 INSERT)
        indexes = [
            models.Index(fields=["project", "branch", "occurred_at"], name="events_proj_branch_at_idx"),
        ]


class ItemAction(models.Model):
    """버튼 누른 기록. v0.3부터 안 쓴다 (예전 행만 남음)."""

    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="actions")
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="item_actions")
    action = models.CharField(max_length=20, choices=Action.choices)
    shared_post_id = models.CharField(max_length=50, null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)  # null이면 재발행 대상
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "item_actions"
        indexes = [models.Index(fields=["published_at"], name="ix_item_actions_published")]
