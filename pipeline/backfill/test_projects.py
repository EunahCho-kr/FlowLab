"""백필이 도는 프로젝트 목록과 토큰 복호화 (DB 없이)."""

import pytest
from cryptography.fernet import Fernet

import backfill as bf
import projects as pj

KEY = Fernet.generate_key().decode()
ENV = {"id": 1234, "path": "team/first", "token": "env-token"}


def enc(v, key=KEY):
    return Fernet(key.encode()).encrypt(v.encode()).decode()


def test_decrypt_same_as_backend_fernet():
    assert pj.decrypt(enc("glpat-abc"), KEY) == "glpat-abc"
    assert pj.decrypt(None, KEY) == ""
    assert pj.decrypt(enc("x"), Fernet.generate_key().decode()) == ""   # 키가 바뀜
    assert pj.decrypt(enc("x"), "") == ""                                # 키 없음
    assert pj.decrypt(enc("x"), "not-a-fernet-key") == ""               # 키 모양이 아님


def test_rows_to_projects_with_env_fallback():
    rows = [(1234, "team/first", None), (5678, "team/second", enc("tok-b"))]
    assert pj.from_rows(rows, ENV, KEY) == [
        {"id": 1234, "path": "team/first", "token": "env-token"},     # 처음 프로젝트: 칸이 비어 .env 값
        {"id": 5678, "path": "team/second", "token": "tok-b"},
    ]


def test_other_project_never_gets_env_token():
    (p,) = pj.from_rows([(5678, "team/second", None)], {**ENV, "id": 0}, KEY)
    assert p["token"] == ""


def test_env_project_added_before_load_config():
    out = pj.from_rows([(5678, "team/second", enc("tok-b"))], ENV, KEY)
    assert [p["id"] for p in out] == [1234, 5678]


@pytest.fixture
def fake_projects(monkeypatch):
    targets = [{"id": 1234, "path": "team/first", "token": ""}, {"id": 5678, "path": "team/second", "token": "t"}]
    monkeypatch.setattr(pj, "active_projects", lambda: [dict(t) for t in targets])
    planned = []
    monkeypatch.setattr(bf, "GitLabAPI", lambda base, token, project: ("api", token, project))
    monkeypatch.setattr(bf, "plan", lambda api, pid, since, now: planned.append((pid, api[1])) or [])
    return planned


def test_main_runs_each_project_and_reports_missing_token(fake_projects):
    assert bf.main(["--since", "1h", "--dry-run"]) == 2          # 1234는 토큰이 없어서 실패로 끝남
    assert fake_projects == [(5678, "t")]                         # 그래도 5678은 돈다


def test_main_one_project(fake_projects):
    assert bf.main(["--since", "1h", "--dry-run", "--project", "5678"]) == 0
    assert bf.main(["--since", "1h", "--dry-run", "--project", "9999"]) == 2
