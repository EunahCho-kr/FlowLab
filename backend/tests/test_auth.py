import pytest
from rest_framework.test import APIClient

from members.models import Project
from tests.conftest import PASSWORD


@pytest.mark.django_db
def test_login_returns_member(client, sunghyun):
    Project.objects.create(pk=1515083, path="tjdgus1947/final-pjt", web_url="w")  # 역할은 프로젝트별 (v0.4)
    res = client.post("/api/auth/login", {"username": "tjdgus1947", "password": PASSWORD}, format="json")
    assert res.status_code == 200
    assert res.json() == {
        "member": {
            "member_id": sunghyun.id,
            "name": "성현",
            "roles": ["frontend", "data"],
            "mm_username": "tjdgus1947",
        }
    }
    assert client.get("/api/me").json()["member"]["name"] == "성현"


@pytest.mark.django_db
def test_login_wrong_password_is_validation_error(client, sunghyun):
    res = client.post("/api/auth/login", {"username": "tjdgus1947", "password": "x"}, format="json")
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "validation_error"


@pytest.mark.django_db
def test_inactive_member_cannot_login(client, sunghyun):
    sunghyun.is_active = False
    sunghyun.save()
    res = client.post("/api/auth/login", {"username": "tjdgus1947", "password": PASSWORD}, format="json")
    assert res.status_code == 400


@pytest.mark.django_db
def test_me_without_login_is_401(client):
    res = client.get("/api/me")
    assert res.status_code == 401
    assert res.json() == {
        "error": {"code": "not_authenticated", "message": "로그인이 필요해요.", "details": None}
    }


@pytest.mark.django_db
def test_logout(client, sunghyun):
    client.login(username="tjdgus1947", password=PASSWORD)
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/me").status_code == 401


@pytest.mark.django_db
def test_csrf_flow(sunghyun):
    c = APIClient(enforce_csrf_checks=True)
    assert c.get("/api/auth/csrf").status_code == 204
    token = c.cookies["csrftoken"].value
    body = {"username": "tjdgus1947", "password": PASSWORD}
    no_token = c.post("/api/auth/login", body, format="json")
    assert no_token.status_code == 403
    assert no_token.json()["error"]["code"] == "forbidden"  # HTML 페이지가 아니라 공통 형식
    res = c.post("/api/auth/login", body, format="json", HTTP_X_CSRFTOKEN=token)
    assert res.status_code == 200


@pytest.mark.django_db
def test_unknown_path_is_404_json(auth_client):
    # DRF 밖 경로는 Django 기본 404라 api 경로만 확인
    res = auth_client.get("/api/settings/nothing")
    assert res.status_code == 404
