import pytest
from django.contrib.auth import get_user_model
from django.db.models.signals import post_save
from rest_framework.test import APIClient

from members.models import Member, Project, ProjectMember, Rule, RuleRole

PASSWORD = "pw-1234"


# make_member의 roles. 역할은 프로젝트별(v0.4)이라, 아래 자동 잇기가 프로젝트에 넣을 때 이 역할을 붙인다
TEST_ROLES: dict[int, list[str]] = {}


def make_member(name, gitlab, mm=None, roles=(), password=PASSWORD):
    user = get_user_model().objects.create_user(username=gitlab, password=password)
    m = Member.objects.create(user=user, name=name, gitlab_username=gitlab, mm_username=mm)
    TEST_ROLES[m.id] = list(roles)
    for pm in m.project_members.all():  # 자동 잇기로 이미 들어간 프로젝트
        pm.set_roles(roles)
    return m


@pytest.fixture(autouse=True)
def everyone_joins_every_project(request):
    """v0.4 전 테스트는 "팀원 전원 = 그 프로젝트 팀원"을 전제로 쓰였다. 테스트에서 프로젝트나 팀원이 생기면
    서로 project_members로 잇는다. 프로젝트를 나누는 테스트는 @pytest.mark.separate_projects로 끈다."""
    TEST_ROLES.clear()
    if request.node.get_closest_marker("separate_projects"):
        yield
        return

    def on_project(sender, instance, created, raw=False, **kw):
        if created and not raw:
            ProjectMember.objects.bulk_create(
                [ProjectMember(project=instance, member=m) for m in Member.objects.all()], ignore_conflicts=True
            )
            for pm in ProjectMember.objects.filter(project=instance):
                pm.set_roles(TEST_ROLES.get(pm.member_id, []))

    def on_member(sender, instance, created, raw=False, **kw):
        if created and not raw:
            ProjectMember.objects.bulk_create(
                [ProjectMember(project=p, member=instance) for p in Project.objects.all()], ignore_conflicts=True
            )

    post_save.connect(on_project, sender=Project, dispatch_uid="test-join-project")
    post_save.connect(on_member, sender=Member, dispatch_uid="test-join-member")
    yield
    post_save.disconnect(sender=Project, dispatch_uid="test-join-project")
    post_save.disconnect(sender=Member, dispatch_uid="test-join-member")


@pytest.fixture
def sunghyun(db):
    return make_member("성현", "tjdgus1947", "tjdgus1947", ["frontend", "data"])


@pytest.fixture
def eunah(db):
    return make_member("은아", "dmsdk702", "dmsdk702", ["backend"])


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture
def auth_client(eunah):
    c = APIClient()
    c.force_authenticate(user=eunah.user)
    return c


@pytest.fixture
def rule(db):
    r = Rule.objects.create(
        patterns=["docs/openapi.json"], subtype="api_breaking", include_recent_worker=True
    )
    RuleRole.objects.create(rule=r, role_id="frontend")
    return r
