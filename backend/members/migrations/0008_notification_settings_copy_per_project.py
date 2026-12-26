# 알림 설정을 프로젝트별로 (12/22) 2/3: 모든 프로젝트 공통이던 한 줄(id = 1)의 값을 프로젝트마다 한 줄씩 복사하고
# 공통 줄은 지운다. 프로젝트가 없으면 줄도 없다(처음 알림을 보낼 때 기본값으로 만든다).
from django.db import migrations

FIELDS = ("gap_alert_enabled", "cc_actor", "close_alert_enabled", "quiet_start", "quiet_end")


def split_per_project(apps, schema_editor):
    Settings = apps.get_model("members", "NotificationSettings")
    Project = apps.get_model("members", "Project")
    common = Settings.objects.filter(project__isnull=True).order_by("id").first()
    values = {f: getattr(common, f) for f in FIELDS} if common else {}
    # 공통 줄을 먼저 지운다: SingletonModel이 id = 1을 직접 넣어서 id 시퀀스가 1에 머물러 있을 수 있다
    Settings.objects.filter(project__isnull=True).delete()
    Settings.objects.bulk_create([Settings(project_id=p.id, **values) for p in Project.objects.order_by("id")])


def merge_back(apps, schema_editor):
    """되돌릴 때: 가장 먼저 만든 프로젝트의 값을 공통 한 줄(id = 1)로."""
    Settings = apps.get_model("members", "NotificationSettings")
    first = Settings.objects.order_by("project_id").first()
    values = {f: getattr(first, f) for f in FIELDS} if first else {}
    Settings.objects.all().delete()
    Settings.objects.create(pk=1, **values)


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0007_notification_settings_per_project"),
    ]

    operations = [
        migrations.RunPython(split_per_project, merge_back),
    ]
