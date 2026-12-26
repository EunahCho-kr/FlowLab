# 12/14 회의 결론 (판정규칙 v2.1): kind에 issue_comment 추가. choices만 바뀌어서 DB 컬럼은 그대로다.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("items", "0003_convention_kinds"),
    ]

    operations = [
        migrations.AlterField(
            model_name="item",
            name="kind",
            field=models.CharField(
                choices=[("review", "리뷰 요청"), ("comment", "코멘트 답변"), ("issue_comment", "이슈 코멘트 답변"),
                         ("mm", "MM 요청"), ("merge", "머지 대기"), ("issue", "이슈 처리"),
                         ("unassigned", "담당자 없음"), ("change", "리뷰어 필요")],
                db_index=True, max_length=20,
            ),
        ),
    ]
