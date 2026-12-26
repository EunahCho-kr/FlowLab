"""항목 응답 모양 (API 명세서 v0.3 2장 Item, 4.1, 4.2, 4.6).

go_text · todo_text가 로그인한 사람마다 달라서 context로 viewer를 받는다.
코멘트 항목의 target.url(#note_…)은 context의 note_ids({item_id: note_id})로 만든다.
    ItemSerializer(item, context={"viewer": member, "note_ids": {...}})
"""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from members.serializers import MemberSummarySerializer, ProjectRolesMixin

from . import presenters
from .models import GROUPS, Item, ItemRecipient


class TimeField(serializers.DateTimeField):
    """명세서 시각 형식 (UTC, 초 단위, Z)."""

    def to_representation(self, value):
        return presenters.iso(value)


class RecipientSerializer(serializers.ModelSerializer):
    member_id = serializers.IntegerField(source="member.id")
    name = serializers.CharField(source="member.name")
    roles = serializers.SerializerMethodField()
    dismissed = serializers.SerializerMethodField()

    class Meta:
        model = ItemRecipient
        fields = ["member_id", "name", "roles", "reason", "dismissed"]

    def get_roles(self, obj) -> list[str]:
        return obj.member.role_codes(self.context.get("project_id"))

    def get_dismissed(self, obj) -> bool:
        return obj.dismissed_at is not None


class TargetSerializer(serializers.Serializer):
    """항목이 가리키는 MR·이슈. issue_iid는 item_key·브랜치 이름에서 꺼낸다 (presenters.issue_iid)."""

    mr_iid = serializers.IntegerField(source="target_mr_iid", allow_null=True)
    issue_iid = serializers.SerializerMethodField()
    branch = serializers.CharField(source="target_branch", allow_null=True)
    url = serializers.SerializerMethodField()

    def get_issue_iid(self, obj) -> int | None:
        return presenters.issue_iid(obj)

    def get_url(self, obj) -> str | None:
        return presenters.gitlab_url(obj, self.context.get("note_ids", {}).get(obj.id))


class ResolutionSerializer(serializers.Serializer):
    method = serializers.CharField()
    signal = serializers.CharField(allow_null=True)
    by = MemberSummarySerializer(allow_null=True)


class ItemSerializer(ProjectRolesMixin, serializers.ModelSerializer):
    group = serializers.SerializerMethodField()
    summary = serializers.SerializerMethodField()
    actor = MemberSummarySerializer(source="actor_member")
    recipients = RecipientSerializer(many=True)
    target = TargetSerializer(source="*")
    changed_at = TimeField()
    # 12/20: 항목이 생긴 시각 (목록 정렬용). DB에 처음 들어온 시각이라 웹훅 기준이면 이벤트 직후다
    opened_at = TimeField(source="created_at")
    due_at = TimeField()
    gap_at = TimeField(allow_null=True)
    resolved_at = TimeField(allow_null=True)
    resolution = serializers.SerializerMethodField()
    go_text = serializers.SerializerMethodField()
    todo_text = serializers.SerializerMethodField()

    class Meta:
        model = Item
        fields = [
            "id",
            "project_id",
            "kind",
            "group",
            "subtype",
            "status",
            "title",
            "summary",
            "actor",
            "recipients",
            "target",
            "changed_at",
            "opened_at",
            "due_at",
            "gap_at",
            "resolved_at",
            "resolution",
            "go_text",
            "todo_text",
        ]

    @extend_schema_field(serializers.ChoiceField(GROUPS))
    def get_group(self, obj):
        return presenters.group(obj)

    @extend_schema_field(ResolutionSerializer(allow_null=True))
    def get_resolution(self, obj):
        res = presenters.resolution(obj)
        return ResolutionSerializer(res, context=self.context).data if res else None

    def get_summary(self, obj) -> list[str]:
        return presenters.summary(obj)

    def get_go_text(self, obj) -> str | None:
        return presenters.go_todo(obj, self.context.get("viewer"))[0]

    def get_todo_text(self, obj) -> str | None:
        return presenters.go_todo(obj, self.context.get("viewer"))[1]


# ---- 4.6 항목 상세 ----


class TurnPersonSerializer(serializers.Serializer):
    member = MemberSummarySerializer()
    role_text = serializers.CharField()
    why = serializers.CharField()


class TurnSerializer(serializers.Serializer):
    now = TurnPersonSerializer(many=True)
    waiting = TurnPersonSerializer(many=True)


class CloseConditionSerializer(serializers.Serializer):
    text = serializers.CharField()
    met = serializers.BooleanField()
    at = serializers.CharField(allow_null=True)


class PositionSerializer(serializers.Serializer):
    file = serializers.CharField()
    line = serializers.IntegerField(allow_null=True)


class NoteSerializer(serializers.Serializer):
    author = MemberSummarySerializer(allow_null=True)
    at = serializers.CharField()
    body = serializers.CharField()
    resolved_mark = serializers.BooleanField()


class ThreadSerializer(serializers.Serializer):
    position = PositionSerializer(allow_null=True)
    notes = NoteSerializer(many=True)


class MrCommentSerializer(serializers.Serializer):
    item_id = serializers.IntegerField()
    prefix = serializers.CharField(allow_null=True)
    text = serializers.CharField()
    status = serializers.CharField()
    resolved_at = serializers.CharField(allow_null=True)
    is_this = serializers.BooleanField()


class HistorySerializer(serializers.Serializer):
    at = serializers.CharField()
    type = serializers.ChoiceField(["detected", "gap", "notified", "resolved", "dismissed"])
    text = serializers.CharField()


class DetailSerializer(serializers.Serializer):
    turn = TurnSerializer()
    close_conditions = CloseConditionSerializer(many=True)
    close_note = serializers.CharField(allow_null=True)
    thread = ThreadSerializer(allow_null=True)
    mr_comments = MrCommentSerializer(many=True)
    history = HistorySerializer(many=True)


class ItemDetailSerializer(ItemSerializer):
    """context: viewer, note_ids, thread, mr_comments, notifications (뷰가 미리 만든다)."""

    detail = serializers.SerializerMethodField()

    class Meta(ItemSerializer.Meta):
        fields = ItemSerializer.Meta.fields + ["detail"]

    @extend_schema_field(DetailSerializer)
    def get_detail(self, obj):
        return DetailSerializer(
            {
                "turn": presenters.turn(obj),
                "close_conditions": presenters.close_conditions(obj),
                "close_note": presenters.close_note(obj),
                "thread": self.context["thread"],
                "mr_comments": self.context["mr_comments"],
                "history": presenters.history(obj, self.context["notifications"]),
            },
            context=self.context,
        ).data


# ---- 4.1 나의 현황 ----


class ClosedItemSerializer(ProjectRolesMixin, serializers.ModelSerializer):
    item_id = serializers.IntegerField(source="id")
    group = serializers.SerializerMethodField()
    resolution = serializers.SerializerMethodField()
    resolved_at = TimeField()
    closed_text = serializers.SerializerMethodField()

    class Meta:
        model = Item
        fields = ["item_id", "kind", "group", "title", "status", "resolution", "resolved_at", "closed_text"]

    @extend_schema_field(serializers.ChoiceField(GROUPS))
    def get_group(self, obj):
        return presenters.group(obj)

    @extend_schema_field(ResolutionSerializer)
    def get_resolution(self, obj):
        return ResolutionSerializer(presenters.resolution(obj), context=self.context).data

    def get_closed_text(self, obj) -> str:
        return presenters.closed_text(obj, self.context.get("viewer"))


class GroupCountsSerializer(serializers.Serializer):
    all = serializers.IntegerField()
    review = serializers.IntegerField()
    comment = serializers.IntegerField()
    merge = serializers.IntegerField()
    issue = serializers.IntegerField()


class MeCountsSerializer(serializers.Serializer):
    received = GroupCountsSerializer()
    sent = GroupCountsSerializer()


class MeItemsSerializer(serializers.Serializer):
    """문서용. 응답은 뷰에서 dict로 만든다."""

    counts = MeCountsSerializer()
    received = ItemSerializer(many=True)
    sent = ItemSerializer(many=True)
    recently_closed = ClosedItemSerializer(many=True)


# ---- 4.2 팀 현황 ----


class StatusCountsSerializer(serializers.Serializer):
    gap = serializers.IntegerField()
    waiting = serializers.IntegerField()


class TeamMemberItemsSerializer(serializers.Serializer):
    member = MemberSummarySerializer()
    counts = StatusCountsSerializer()
    items = ItemSerializer(many=True)


class TeamItemsSerializer(serializers.Serializer):
    """문서용. member_counts는 {"all": n, "{member_id}": n}."""

    members = TeamMemberItemsSerializer(many=True)
    member_counts = serializers.DictField(child=serializers.IntegerField())
