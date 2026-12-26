# 알림 설정을 프로젝트별로 (12/22) 1/3: 칸 추가. 값 복사는 0008, 필수로 바꾸기는 0009.
# 세 단계로 나눈 이유: Django는 FK 제약을 마이그레이션 끝에 붙이는데, 같은 트랜잭션에서 데이터를 바꾸면
# Postgres가 "pending trigger events"로 막는다.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("members", "0006_project_member_roles"),
    ]

    operations = [
        migrations.AddField(
            model_name="notificationsettings",
            name="project",
            field=models.OneToOneField(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="notification_settings",
                to="members.project",
            ),
        ),
        migrations.AddField(
            model_name="notificationsettings",
            name="updated_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="members.member",
            ),
        ),
    ]
