# 역할도 프로젝트별 (ERD v0.4 확인 필요 9). 사람마다 하나였던 역할(member_roles)을 처음 프로젝트
# (GITLAB_PROJECT_ID, 없으면 가장 먼저 만든 프로젝트)의 팀원 행으로 복사한다. member_roles는 지우지 않는다.
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def copy_roles(apps, schema_editor):
    Project = apps.get_model("members", "Project")
    ProjectMember = apps.get_model("members", "ProjectMember")
    ProjectMemberRole = apps.get_model("members", "ProjectMemberRole")
    MemberRole = apps.get_model("members", "MemberRole")
    project = (
        Project.objects.filter(pk=settings.GITLAB_PROJECT_ID).first() or Project.objects.order_by("id").first()
    )
    if project is None:
        return
    pm_by_member = {pm.member_id: pm.id for pm in ProjectMember.objects.filter(project=project)}
    ProjectMemberRole.objects.bulk_create(
        [
            ProjectMemberRole(project_member_id=pm_by_member[mr.member_id], role_id=mr.role_id)
            for mr in MemberRole.objects.order_by("id")
            if mr.member_id in pm_by_member
        ]
    )


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0005_multi_project"),
    ]

    operations = [
        migrations.CreateModel(
            name="ProjectMemberRole",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "project_member",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="project_member_roles",
                        to="members.projectmember",
                    ),
                ),
                (
                    "role",
                    models.ForeignKey(
                        db_column="role_code", on_delete=django.db.models.deletion.PROTECT, to="members.role"
                    ),
                ),
            ],
            options={
                "db_table": "project_member_roles",
                "ordering": ["id"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("project_member", "role"), name="uq_project_member_roles_pm_role"
                    )
                ],
            },
        ),
        migrations.RunPython(copy_roles, migrations.RunPython.noop),
    ]
