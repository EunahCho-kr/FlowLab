"""파이프라인이 만든 테이블 (명세 F1309: Django는 읽기만 한다).

전부 managed = False다. 테이블은 pipeline/sql/schema.sql(db-schema 서비스)이 만들고 Flink·Airflow가 쓴다.
Django 마이그레이션은 이 테이블을 만들거나 바꾸지 않는다. embedding(vector)은 API가 안 쓰므로 칸을 두지 않았다.
"""

from django.contrib.postgres.fields import ArrayField
from django.db import models


class Doc(models.Model):
    """논의 문서: 코멘트 스레드 · MR · 이슈 · MM 메시지 (F1302)."""

    doc_key = models.TextField(unique=True)
    project_id = models.BigIntegerField()
    kind = models.TextField()  # thread · mr · issue · mm
    mr_iid = models.IntegerField(null=True)
    issue_iid = models.IntegerField(null=True)
    discussion_id = models.TextField(null=True)
    post_id = models.TextField(null=True)
    title = models.TextField()
    body = models.TextField()
    author_member_id = models.IntegerField(null=True)
    state = models.TextField(null=True)
    url = models.TextField(null=True)
    note_count = models.IntegerField()
    prefix = models.TextField(null=True)
    keywords = ArrayField(models.TextField(), null=True)
    meta = models.JSONField(default=dict)  # MR: source_branch · target_branch · merged_at · linked_issue_iid · files
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()
    processed_at = models.DateTimeField(null=True)

    class Meta:
        managed = False
        db_table = "docs"


class DocRecommendation(models.Model):
    """비슷한 이전 논의 (F1305). Airflow가 매시간 다시 계산한다. 키가 (doc_id, rank)라 doc_id를 pk로 둔다(읽기 전용, 조회만)."""

    doc_id = models.BigIntegerField(primary_key=True)
    rank = models.SmallIntegerField()
    rec_doc_id = models.BigIntegerField()
    score = models.FloatField()
    reasons = models.JSONField()
    computed_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "doc_recommendations"


class DailyStat(models.Model):
    """팀 소통 일지 (F1304). 서울 날짜 × 항목 종류. 복합 키라 day를 pk로 둔다(읽기 전용)."""

    day = models.DateField(primary_key=True)
    project_id = models.BigIntegerField()
    kind = models.TextField()
    opened = models.IntegerField()
    resolved = models.IntegerField()
    dismissed = models.IntegerField()
    gaps = models.IntegerField()
    median_resolve_minutes = models.FloatField(null=True)
    activity = models.JSONField()
    computed_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "daily_stats"


class FileTrend(models.Model):
    """논의가 몰리는 파일 (F1307). 끝 날짜까지 7일."""

    end_day = models.DateField(primary_key=True)
    project_id = models.BigIntegerField()
    path = models.TextField()
    commits = models.IntegerField()
    code_comments = models.IntegerField()
    authors = models.IntegerField()
    score = models.FloatField()
    daily = models.JSONField()
    computed_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "file_trends"


class PipelineRun(models.Model):
    """단계별 건수 기록 (F1311). 배치·색인·추천 작업이 끝날 때 한 줄."""

    stage = models.TextField()
    target_day = models.DateField(null=True)
    source_count = models.BigIntegerField(null=True)
    written_count = models.BigIntegerField(null=True)
    ok = models.BooleanField()
    message = models.TextField(null=True)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField()
    project_id = models.BigIntegerField(null=True)  # 없으면 전체(모든 프로젝트) 줄 (v0.4, 12/20 프로젝트별 상태)

    class Meta:
        managed = False
        db_table = "pipeline_runs"
