"""일정 캘린더 (ERD v0.4 schedules, 프로젝트별). 쓰는 쪽: 백엔드 일정 API. GitLab과 연동하지 않는다.

날짜·시간은 한국 기준 그대로 저장한다 (캘린더 칸이 한국 날짜라서. 조용한 시간과 같은 예외).
"""

from django.db import models

from members.models import Member, Project


class ScheduleType(models.TextChoices):
    EVENT = "event", "일정"
    DEADLINE = "deadline", "마감"


class Schedule(models.Model):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="schedules")  # v0.4
    date = models.DateField(db_index=True)  # 한국 날짜 (여러 날이면 시작 날짜)
    end_date = models.DateField(null=True, blank=True)  # 끝나는 날짜 (12/22). 여러 날 일정만, date보다 뒤. 하루짜리는 비움
    time = models.TimeField(null=True, blank=True)  # 한국 시간. 없으면 하루 종일
    end_time = models.TimeField(null=True, blank=True)  # 끝나는 시간 (12/22). time이 있을 때만, 같은 날이면 time보다 뒤
    title = models.CharField(max_length=100)
    type = models.CharField(max_length=20, choices=ScheduleType.choices, default=ScheduleType.EVENT)
    memo = models.CharField(max_length=500, null=True, blank=True)
    created_by = models.ForeignKey(
        Member, on_delete=models.PROTECT, related_name="schedules", db_column="created_by_member_id"
    )  # 수정·삭제는 이 사람만
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "schedules"
        indexes = [models.Index(fields=["project", "date"], name="ix_schedules_project_date")]

    def __str__(self) -> str:
        return f"{self.date} {self.title}"
