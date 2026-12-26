# 일정에 끝나는 시간 (12/22). 있던 일정은 비워 둔다.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("schedules", "0002_schedule_project"),
    ]

    operations = [
        migrations.AddField(
            model_name="schedule",
            name="end_time",
            field=models.TimeField(blank=True, null=True),
        ),
    ]
