# 항목 종류별 대기 시간 (판정규칙 v2.0 8장). 이미 있는 줄(id=1)에는 새 칸만 기본값으로 채워진다.
# review_wait_minutes·change_wait_minutes의 지금 값은 그대로 둔다 (기본값만 바뀜).
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0003_member_emails"),
    ]

    operations = [
        migrations.AddField(model_name="detectionsettings", name="comment_wait_minutes",
                            field=models.PositiveIntegerField(default=1440)),
        migrations.AddField(model_name="detectionsettings", name="mm_wait_minutes",
                            field=models.PositiveIntegerField(default=1440)),
        migrations.AddField(model_name="detectionsettings", name="merge_wait_minutes",
                            field=models.PositiveIntegerField(default=1440)),
        migrations.AddField(model_name="detectionsettings", name="issue_wait_minutes",
                            field=models.PositiveIntegerField(default=4320)),
        migrations.AddField(model_name="detectionsettings", name="unassigned_wait_minutes",
                            field=models.PositiveIntegerField(default=2880)),
        migrations.AlterField(model_name="detectionsettings", name="review_wait_minutes",
                              field=models.PositiveIntegerField(default=1440)),
    ]


def review_default_to_24h(apps, schema_editor):
    """seed(0002)가 넣은 옛 기본값 240분 그대로면 컨벤션 값 24시간으로. 화면에서 바꾼 값은 그대로 둔다."""
    DetectionSettings = apps.get_model("members", "DetectionSettings")
    DetectionSettings.objects.filter(pk=1, review_wait_minutes=240, updated_by__isnull=True).update(review_wait_minutes=1440)


Migration.operations.append(migrations.RunPython(review_default_to_24h, migrations.RunPython.noop))
