# 일정을 프로젝트별로 (ERD v0.4). 있던 일정은 처음 프로젝트(GITLAB_PROJECT_ID, 없으면 가장 먼저 만든 프로젝트)로 채운다.
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def fill_project(apps, schema_editor):
    Schedule = apps.get_model("schedules", "Schedule")
    Project = apps.get_model("members", "Project")
    if not Schedule.objects.exists():
        return
    project = Project.objects.filter(pk=settings.GITLAB_PROJECT_ID).first() or Project.objects.order_by("id").first()
    if project is None:
        raise RuntimeError("일정이 있는데 프로젝트가 없어요. load_config로 프로젝트를 먼저 만든 뒤 다시 migrate해 주세요.")
    Schedule.objects.filter(project__isnull=True).update(project=project)


class Migration(migrations.Migration):
    dependencies = [
        ("schedules", "0001_initial"),
        ("members", "0005_multi_project"),
    ]

    operations = [
        migrations.AddField(
            model_name="schedule", name="project",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name="schedules", to="members.project"),
        ),
        migrations.RunPython(fill_project, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="schedule", name="project",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="schedules",
                                    to="members.project"),
        ),
        migrations.AddIndex(
            model_name="schedule",
            index=models.Index(fields=["project", "date"], name="ix_schedules_project_date"),
        ),
    ]
