"""config/*.json(팀원·규칙·기준값)과 환경변수(처음 프로젝트)를 DB에 넣는다.

v0.4(ADR-002): 처음 프로젝트 행에 .env의 비밀 값(해시·암호화)과 MM 채널을 넣고, members.json 팀원을
그 프로젝트 팀원(project_members)으로 넣는다. 두 번째 프로젝트부터는 /admin에서 등록한다.

Flink가 지금 읽는 config 파일과 id를 맞춘다. 규칙 id는 item_key에 들어가므로 그대로 쓴다.
기본은 비어 있는 것만 채우고, --overwrite면 파일 값으로 덮어쓴다.

    python manage.py load_config                    # 처음 한 번
    python manage.py load_config --password demo1234  # 팀원 로그인 비밀번호도 설정
"""

import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import BaseCommand, CommandError, color
from django.db import connection, transaction

from members.models import DetectionSettings, Member, Project, ProjectMember, Rule, RuleRole
from members.secrets import SecretsKeyMissing


class Command(BaseCommand):
    help = "config/*.json과 환경변수로 팀원·규칙·기준값·프로젝트 초깃값을 넣는다"

    def add_arguments(self, parser):
        parser.add_argument("--config-dir", default=settings.CONFIG_DIR)
        parser.add_argument("--overwrite", action="store_true", help="있는 행도 파일 값으로 덮어쓴다")
        parser.add_argument("--password", help="팀원 로그인 비밀번호 (아이디 = gitlab_username)")

    def handle(self, *args, **opts):
        config_dir = Path(opts["config_dir"])
        if not config_dir.is_dir():
            raise CommandError(f"config 폴더가 없어요: {config_dir}")

        def read(name):
            return json.loads((config_dir / name).read_text(encoding="utf-8"))

        with transaction.atomic():
            project = self._project(opts["overwrite"])
            member_rows = read("members.json")
            members = self._members(member_rows, opts["overwrite"], opts["password"])
            if project:
                roles = {row["member_id"]: row["roles"] for row in member_rows}
                self._project_members(project, members, roles, opts["overwrite"])
            else:
                self.stdout.write("프로젝트가 없어 역할은 건너뜀 (역할은 프로젝트별, ERD 확인 필요 9)")
            self._rules(read("rules.json"), opts["overwrite"])
            self._thresholds(read("thresholds.json"), opts["overwrite"])
            # id를 직접 넣었으니 자동 증가 시퀀스를 맞춘다 (postgres)
            for sql in connection.ops.sequence_reset_sql(color.no_style(), [Member, Rule]):
                with connection.cursor() as cur:
                    cur.execute(sql)

    def _project(self, overwrite) -> Project | None:
        pid = settings.GITLAB_PROJECT_ID
        if not pid:
            self.stdout.write("GITLAB_PROJECT_ID가 없어 프로젝트는 건너뜀")
            return None
        project, created = Project.objects.get_or_create(
            pk=pid,
            defaults={
                "path": settings.GITLAB_PROJECT_PATH,
                "web_url": f"{settings.GITLAB_BASE_URL.rstrip('/')}/{settings.GITLAB_PROJECT_PATH}",
            },
        )
        # 비어 있는 칸만 .env 값으로 채운다 (--overwrite면 덮어씀). 관리자 화면에서 넣은 값은 지키려고
        def want(field):
            return overwrite or not getattr(project, field)

        if want("mm_channel_id") and settings.MM_CHANNEL_ID:
            project.mm_channel_id = settings.MM_CHANNEL_ID
        if want("mm_channel_name") and settings.MM_CHANNEL_NAME:
            project.mm_channel_name = settings.MM_CHANNEL_NAME
        project.set_secrets(
            webhook_secret=settings.GITLAB_WEBHOOK_TOKEN if want("gitlab_webhook_secret_hash") else None,
            outgoing_token=settings.MM_OUTGOING_TOKEN if want("mm_outgoing_token_hash") else None,
        )
        api_token = settings.GITLAB_API_TOKEN if want("gitlab_api_token_enc") else None
        incoming_url = settings.MM_INCOMING_WEBHOOK_URL if want("mm_incoming_webhook_url_enc") else None
        try:
            project.set_secrets(api_token=api_token, incoming_url=incoming_url)
        except SecretsKeyMissing as e:
            # 처음 프로젝트는 칸이 비어도 .env 값으로 대신하니 멈추지 않는다
            self.stdout.write(f"API 토큰·Incoming URL은 건너뜀 ({e})")
        project.save()
        self.stdout.write(f"프로젝트 {pid}: {'추가' if created else '있음'}")
        return project

    def _project_members(self, project, members, roles, overwrite):
        """팀원을 처음 프로젝트에 넣고, 역할은 members.json의 roles로 그 프로젝트에 채운다.
        이미 있던 팀원의 역할은 설정 화면에서 바꿨을 수 있어 --overwrite일 때만 덮어쓴다."""
        added = 0
        for member in members:
            pm, created = ProjectMember.objects.get_or_create(project=project, member=member)
            if created or overwrite:
                pm.set_roles(roles.get(member.id, []))
            added += created
        self.stdout.write(f"프로젝트 {project.name} 팀원: {added}명 추가")

    def _check_member_ids(self, rows):
        """파일의 번호와 DB의 번호가 같은 사람을 가리키는지 본다 (--overwrite여도).

        Kafka 이벤트의 member_id는 members.json 번호다. 같은 번호가 DB에서 다른 사람이면
        항목이 엉뚱한 사람 것으로 들어가므로, 건너뛰거나 덮어쓰지 않고 멈춘다.
        """
        problems = []
        for row in rows:
            mid, username = row["member_id"], row["gitlab_username"]
            by_id = Member.objects.filter(pk=mid).first()
            if by_id and by_id.gitlab_username != username:
                problems.append(f"{mid}번: 파일은 {username}, DB는 {by_id.gitlab_username}")
            by_name = Member.objects.filter(gitlab_username=username).exclude(pk=mid).first()
            if by_name:
                problems.append(f"{username}: 파일은 {mid}번, DB는 {by_name.pk}번")
        if problems:
            raise CommandError(
                "members.json과 DB의 팀원 번호가 달라요. 파일을 DB 번호에 맞춰 고쳐 주세요.\n  "
                + "\n  ".join(problems)
            )

    def _members(self, rows, overwrite, password) -> list[Member]:
        self._check_member_ids(rows)
        User = get_user_model()
        out = []
        for row in rows:
            member = Member.objects.filter(pk=row["member_id"]).first()
            if member and not overwrite:
                self.stdout.write(f"팀원 {row['name']}: 있음")
            else:
                member, _ = Member.objects.update_or_create(
                    pk=row["member_id"],
                    defaults={
                        "name": row["name"],
                        "gitlab_username": row["gitlab_username"],
                        "gitlab_user_id": row.get("gitlab_user_id"),
                        "mm_username": row.get("mm_username"),
                        "emails": row.get("emails", []),
                        "owned_paths": row.get("owned_paths", []),
                        "is_active": row.get("is_active", True),
                    },
                )
                self.stdout.write(f"팀원 {row['name']}: 저장")

            if member.user is None:
                member.user, _ = User.objects.get_or_create(username=member.gitlab_username)
                if not password:
                    member.user.set_unusable_password()
                    member.user.save()
                member.save()
            if password:
                member.user.set_password(password)
                member.user.save()
            if member.is_active:
                out.append(member)
        return out

    def _rules(self, rows, overwrite):
        for order, row in enumerate(rows):
            if Rule.objects.filter(pk=row["id"]).exists() and not overwrite:
                continue
            rule, _ = Rule.objects.update_or_create(
                pk=row["id"],
                defaults={
                    "patterns": row["patterns"],
                    "subtype": row["subtype"],
                    "notify_all": row["notify_all"],
                    "include_recent_worker": row["include_recent_worker"],
                    "notice_text": row.get("notice_text"),
                    "enabled": row.get("enabled", True),
                    "sort_order": order,
                },
            )
            RuleRole.objects.filter(rule=rule).delete()
            for code in row["notify_roles"]:
                RuleRole.objects.create(rule=rule, role_id=code)
        self.stdout.write(f"규칙 {Rule.objects.count()}개")

    def _thresholds(self, values, overwrite):
        obj = DetectionSettings.load()
        if overwrite or obj.updated_by_id is None:
            for k, v in values.items():
                setattr(obj, k, v)
            obj.save()
        self.stdout.write("기준값 저장")
