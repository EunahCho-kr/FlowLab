# 여러 날 일정의 끝나는 날짜 (12/22). 있던 일정은 하루짜리라 비워 둔다.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("schedules", "0003_schedule_end_time"),
    ]

    operations = [
        migrations.AddField(
            model_name="schedule",
            name="end_date",
            field=models.DateField(blank=True, null=True),
        ),
    ]
