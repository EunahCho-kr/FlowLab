# 12/14 협업 컨벤션 기준 항목 7가지 (판정규칙 v2.0). choices만 바뀌어서 DB 컬럼은 그대로다.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("items", "0002_recipient_dismissed_at"),
    ]

    operations = [
        migrations.AlterField(
            model_name="item",
            name="kind",
            field=models.CharField(
                choices=[("review", "리뷰 요청"), ("comment", "코멘트 답변"), ("mm", "MM 요청"), ("merge", "머지 대기"),
                         ("issue", "이슈 처리"), ("unassigned", "담당자 없음"), ("change", "리뷰어 필요")],
                db_index=True, max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="item",
            name="resolution_signal",
            field=models.CharField(
                blank=True, null=True, max_length=30,
                choices=[("mr_approved", "Mr Approved"), ("mr_unapproved", "Mr Unapproved"), ("mr_merged", "Mr Merged"),
                         ("mr_closed", "Mr Closed"), ("mr_comment", "Mr Comment"), ("issue_comment", "Issue Comment"),
                         ("resolved_reply", "Resolved Reply"), ("reviewer_removed", "Reviewer Removed"),
                         ("reviewer_added", "Reviewer Added"), ("assigned", "Assigned"), ("unassigned", "Unassigned"),
                         ("issue_closed", "Issue Closed"), ("acknowledge", "Acknowledge"), ("dismiss", "Dismiss")],
            ),
        ),
        migrations.AlterField(
            model_name="item",
            name="subtype",
            field=models.CharField(
                blank=True, null=True, max_length=30,
                choices=[("api_breaking", "API 변경"), ("api_additive", "API 추가"), ("db_migration", "DB 변경"),
                         ("dependency", "실행 환경"), ("env", "환경변수"), ("model", "공통 모델"), ("request", "리뷰 요청"),
                         ("required", "필수"), ("question", "질문"), ("suggestion", "제안")],
            ),
        ),
        migrations.AlterField(
            model_name="itemaction",
            name="action",
            field=models.CharField(choices=[("dismiss", "관련 없어요")], max_length=20),
        ),
        migrations.AlterField(
            model_name="itemrecipient",
            name="reason",
            field=models.CharField(
                choices=[("reviewer", "리뷰어"), ("author", "작성자"), ("assignee", "담당자"), ("mentioned", "멘션됨"),
                         ("team", "팀 전체"), ("rule", "규칙 역할")],
                max_length=20,
            ),
        ),
    ]
