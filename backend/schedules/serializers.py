"""일정 응답·요청 모양 (API 명세서 v0.3 4.4).

can_edit이 로그인한 사람마다 달라서 context로 viewer를 받는다.
    ScheduleSerializer(schedule, context={"viewer": member})
"""

from rest_framework import serializers

from items.serializers import TimeField
from members.serializers import MemberSummarySerializer, ProjectRolesMixin

from .models import Schedule, ScheduleType


class ScheduleSerializer(ProjectRolesMixin, serializers.ModelSerializer):
    # PUT은 통째로 바꾸므로 안 보낸 선택 칸은 기본값으로 돌아간다 (default가 있으면 수정 때도 채워짐)
    end_date = serializers.DateField(allow_null=True, default=None)  # 여러 날 일정의 끝나는 날짜 (12/22)
    time = serializers.TimeField(format="%H:%M", input_formats=["%H:%M"], allow_null=True, default=None)
    end_time = serializers.TimeField(format="%H:%M", input_formats=["%H:%M"], allow_null=True, default=None)
    title = serializers.CharField(min_length=1, max_length=100)  # 앞뒤 공백은 잘라서 센다
    type = serializers.ChoiceField(ScheduleType.choices, default=ScheduleType.EVENT)
    memo = serializers.CharField(max_length=500, allow_null=True, allow_blank=True, default=None)
    created_by = MemberSummarySerializer(read_only=True)
    created_at = TimeField(read_only=True)
    updated_at = TimeField(read_only=True)
    can_edit = serializers.SerializerMethodField()

    class Meta:
        model = Schedule
        fields = [
            "id",
            "date",
            "end_date",
            "time",
            "end_time",
            "title",
            "type",
            "memo",
            "created_by",
            "created_at",
            "updated_at",
            "can_edit",
        ]

    def validate(self, attrs):
        day, end_day = attrs.get("date"), attrs.get("end_date")
        if end_day is not None and day is not None and end_day < day:
            raise serializers.ValidationError({"end_date": "끝나는 날짜는 시작 날짜와 같거나 뒤여야 해요"})
        if end_day == day:
            attrs["end_date"] = end_day = None  # 하루짜리는 비워 둔다
        start, end = attrs.get("time"), attrs.get("end_time")
        if end is not None and start is None:
            raise serializers.ValidationError({"end_time": "시작 시간이 있어야 끝나는 시간을 정할 수 있어요"})
        if end is not None and end_day is None and end <= start:  # 여러 날이면 끝나는 시간이 더 일러도 된다
            raise serializers.ValidationError({"end_time": "끝나는 시간은 시작 시간보다 뒤여야 해요"})
        return attrs

    def validate_memo(self, value):
        return value or None  # 빈 문자열은 null로

    def get_can_edit(self, obj) -> bool:
        viewer = self.context.get("viewer")
        return viewer is not None and obj.created_by_id == viewer.id


class ScheduleListSerializer(serializers.Serializer):
    """문서용. 응답은 뷰에서 dict로 만든다."""

    schedules = ScheduleSerializer(many=True)
