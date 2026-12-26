# 프로젝트 여러 개 연결 (ERD v0.4, ADR-002).
# projects에 비밀 값 칸(해시·암호화)·is_active·created_at, mm_channel_id UNIQUE, project_members 추가.
# 이미 있는 프로젝트에는 지금 활성 팀원을 모두 넣는다 (지금까지는 팀원 전원이 그 프로젝트 팀원이었다).
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


def everyone_joins_existing_projects(apps, schema_editor):
    Project = apps.get_model("members", "Project")
    Member = apps.get_model("members", "Member")
    ProjectMember = apps.get_model("members", "ProjectMember")
    member_ids = list(Member.objects.filter(is_active=True).values_list("id", flat=True))
    ProjectMember.objects.bulk_create(
        [ProjectMember(project_id=p, member_id=m) for p in Project.objects.values_list("id", flat=True)
         for m in member_ids],
        ignore_conflicts=True,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0004_wait_minutes_by_kind"),
    ]

    operations = [
        migrations.AlterModelOptions(name="project", options={"ordering": ["path"]}),
        migrations.AlterField(
            model_name="project", name="mm_channel_id",
            field=models.CharField(blank=True, max_length=50, null=True, unique=True),
        ),
        migrations.AddField(model_name="project", name="gitlab_webhook_secret_hash",
                            field=models.CharField(blank=True, max_length=64, null=True)),
        migrations.AddField(model_name="project", name="gitlab_api_token_enc",
                            field=models.TextField(blank=True, null=True)),
        migrations.AddField(model_name="project", name="mm_outgoing_token_hash",
                            field=models.CharField(blank=True, max_length=64, null=True)),
        migrations.AddField(model_name="project", name="mm_incoming_webhook_url_enc",
                            field=models.TextField(blank=True, null=True)),
        migrations.AddField(model_name="project", name="is_active", field=models.BooleanField(default=True)),
        migrations.AddField(
            model_name="project", name="created_at",
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
        migrations.CreateModel(
            name="ProjectMember",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("member", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                             related_name="project_members", to="members.member")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                              related_name="project_members", to="members.project")),
            ],
            options={
                "db_table": "project_members",
                "ordering": ["id"],
                "constraints": [models.UniqueConstraint(fields=("project", "member"),
                                                        name="uq_project_members_project_member")],
            },
        ),
        migrations.AddField(
            model_name="project", name="members",
            field=models.ManyToManyField(blank=True, related_name="projects", through="members.ProjectMember",
                                         to="members.member"),
        ),
        migrations.RunPython(everyone_joins_existing_projects, migrations.RunPython.noop),
    ]
