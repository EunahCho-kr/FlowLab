# 알림 설정을 프로젝트별로 (12/22) 3/3: 0008에서 모든 줄에 프로젝트를 채운 뒤 프로젝트 칸을 필수로.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0008_notification_settings_copy_per_project"),
    ]

    operations = [
        migrations.AlterField(
            model_name="notificationsettings",
            name="project",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="notification_settings",
                to="members.project",
            ),
        ),
    ]
