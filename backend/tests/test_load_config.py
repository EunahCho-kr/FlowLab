import json
import shutil
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.core.management import CommandError, call_command

from members.models import DetectionSettings, Member, Project, Rule


def repo_members() -> list[dict]:
    return json.loads((Path(django_settings.CONFIG_DIR) / "members.json").read_text(encoding="utf-8"))


def assert_ids_match_file(rows):
    """파일의 모든 팀원이 DB에서 같은 번호인지 (Kafka 이벤트의 member_id = DB members.id)."""
    in_db = dict(Member.objects.values_list("gitlab_username", "id"))
    assert {r["gitlab_username"]: r["member_id"] for r in rows}.items() <= in_db.items()


@pytest.mark.django_db
@pytest.mark.separate_projects  # load_config가 직접 팀원을 프로젝트에 넣는 걸 본다
def test_load_config_from_repo_config(settings):
    settings.GITLAB_PROJECT_ID = 1515083
    call_command("load_config", password="demo")  # 레포 config/ 그대로

    assert Project.objects.get(pk=1515083).web_url == "https://lab.ssafy.com/tjdgus1947/final-pjt"
    sh = Member.objects.get(gitlab_username="tjdgus1947")
    assert sh.role_codes(1515083) == ["frontend", "data"]  # 역할은 처음 프로젝트에 (v0.4)
    assert sh.emails == ["sunghyun@example.com"]  # 커밋 작성자 이메일로 팀원 찾기
    assert_ids_match_file(repo_members())
    assert sh.user.check_password("demo")
    assert list(Rule.objects.values_list("id", flat=True)) == [1, 2, 3, 4, 5]  # Flink와 같은 id
    assert Rule.objects.get(pk=1).rule_roles.get().role_id == "frontend"

    # 두 번 돌려도 그대로, 화면에서 바꾼 값은 덮어쓰지 않음
    Rule.objects.filter(pk=1).update(enabled=False)
    call_command("load_config")
    assert Rule.objects.get(pk=1).enabled is False
    assert Member.objects.count() == len(repo_members())
    assert DetectionSettings.load().change_wait_minutes == 120

    call_command("load_config", overwrite=True)
    assert Rule.objects.get(pk=1).enabled is True


@pytest.fixture
def config_dir(tmp_path):
    """레포 config/ 복사본. members.json만 바꿔 쓴다."""
    shutil.copytree(django_settings.CONFIG_DIR, tmp_path, dirs_exist_ok=True)

    def write_members(rows):
        (tmp_path / "members.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    return tmp_path, write_members


def new_member(member_id, username):
    return {"member_id": member_id, "name": username, "roles": ["backend"], "gitlab_username": username}


@pytest.mark.django_db
def test_load_config_adds_new_member_with_file_id(config_dir):
    path, write_members = config_dir
    call_command("load_config", config_dir=path)

    rows = [*repo_members(), new_member(3, "chulsoo")]
    write_members(rows)
    call_command("load_config", config_dir=path)
    assert_ids_match_file(rows)

    # 파일 다음 번호부터 자동 번호가 이어진다 (화면에서 추가한 사람이 3번과 겹치지 않음)
    assert Member.objects.create(name="영희", gitlab_username="younghee").id > 3


@pytest.mark.django_db
@pytest.mark.parametrize("overwrite", [False, True])
def test_load_config_stops_when_id_points_to_someone_else(config_dir, overwrite):
    """화면에서 철수를 3번으로 추가 → 파일에 영희를 3번으로 적음 → 건너뛰지도 덮어쓰지도 않고 멈춘다."""
    path, write_members = config_dir
    call_command("load_config", config_dir=path)
    Member.objects.create(pk=3, name="철수", gitlab_username="chulsoo")

    write_members([*repo_members(), new_member(3, "younghee")])
    with pytest.raises(CommandError, match="3번: 파일은 younghee, DB는 chulsoo"):
        call_command("load_config", config_dir=path, overwrite=overwrite)
    assert Member.objects.get(pk=3).gitlab_username == "chulsoo"


@pytest.mark.django_db
def test_load_config_stops_when_same_person_has_other_id(config_dir):
    """화면에서 철수가 3번으로 들어갔는데 파일엔 4번으로 적음 → 멈춘다."""
    path, write_members = config_dir
    call_command("load_config", config_dir=path)
    Member.objects.create(pk=3, name="철수", gitlab_username="chulsoo")

    write_members([*repo_members(), new_member(4, "chulsoo")])
    with pytest.raises(CommandError, match="chulsoo: 파일은 4번, DB는 3번"):
        call_command("load_config", config_dir=path)
    assert not Member.objects.filter(pk=4).exists()
