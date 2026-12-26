"""고정 초깃값: 역할 3개, 기준값·알림 설정 한 줄씩 (ERD 4장).
팀원·규칙은 config 파일과 id를 맞춰야 해서 load_config 명령으로 넣는다."""

from django.db import migrations

ROLES = [("frontend", "프론트"), ("backend", "백엔드"), ("data", "데이터")]


def seed(apps, schema_editor):
    Role = apps.get_model("members", "Role")
    for code, name in ROLES:
        Role.objects.update_or_create(code=code, defaults={"name": name})
    apps.get_model("members", "DetectionSettings").objects.get_or_create(pk=1)
    apps.get_model("members", "NotificationSettings").objects.get_or_create(pk=1)


class Migration(migrations.Migration):
    dependencies = [("members", "0001_initial")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
