"""MR 메시지 작성 (API 명세 4.5, 확장). 이슈 템플릿 칸 나누기와 제목 머리말, 브랜치·push 목록."""

import io
import json
import urllib.error
import uuid
from datetime import timedelta
from pathlib import Path
from unittest import mock

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from insights.es import SearchUnavailable
from items.models import Event
from members.models import Project
from mrwriter import collect, gitlab, llm, prompt, similar
from mrwriter.models import MrDraft, MrWriterSettings
from mrwriter.views import is_open

REPO = Path(__file__).resolve().parents[2]

FEATURE_ISSUE = """<!-- 오른쪽 Assignee 칸에서 이 기능을 맡을 담당자를 꼭 지정하세요 -->

## 기능 설명
- 이메일·비밀번호로 로그인하는 폼

## 완료 조건
- [ ] 비밀번호가 8자 미만이면 에러를 보여 준다
- [x] 로그인하면 나의 현황으로 간다
"""

BUG_ISSUE = """<!-- 오른쪽 Assignee 칸에서 이 문제를 고칠 담당자를 꼭 지정하세요 -->

## 문제 상황
- 승인하자마자 머지 대기가 정체된다

## 재현 방법
1. MR을 Approve한다
2. 1분 기다린다

## 기대 동작
- 24시간 뒤에 정체된다
"""


@pytest.mark.parametrize("name", ["Feature.md", "Bug.md"])
def test_repo_issue_templates_are_recognized(name):
    """레포의 템플릿을 그대로(안 채우고) 올려도 종류는 알아본다. 템플릿 칸 이름이 바뀌면 여기서 깨진다."""
    body = (REPO / ".gitlab" / "issue_templates" / name).read_text()
    parsed = prompt.parse_issue(body)
    assert parsed["type"] == {"Feature.md": "feature", "Bug.md": "bug"}[name]
    assert parsed["sections"] == {}  # 빈 자리("-", "1.", "- [ ]")뿐이라 내용 없음


def test_feature_issue_sections():
    parsed = prompt.parse_issue(FEATURE_ISSUE)
    assert parsed["type"] == "feature"
    assert parsed["text"] is None
    assert parsed["sections"] == {
        "기능 설명": "- 이메일·비밀번호로 로그인하는 폼",
        "완료 조건": "- [ ] 비밀번호가 8자 미만이면 에러를 보여 준다\n- [x] 로그인하면 나의 현황으로 간다",
    }


def test_bug_issue_sections():
    parsed = prompt.parse_issue(BUG_ISSUE)
    assert parsed["type"] == "bug"
    assert parsed["sections"]["재현 방법"] == "1. MR을 Approve한다\n2. 1분 기다린다"
    assert set(parsed["sections"]) == {"문제 상황", "재현 방법", "기대 동작"}


def test_issue_without_template_sends_body_head():
    parsed = prompt.parse_issue("<!-- 메모 -->그냥 쓴 이슈 " + "가" * 3000)
    assert parsed["type"] is None and parsed["sections"] == {}
    assert parsed["text"].startswith("그냥 쓴 이슈")
    assert len(parsed["text"]) == prompt.ISSUE_BODY_LIMIT


def test_empty_issue_body():
    assert prompt.parse_issue(None) == {"type": None, "sections": {}, "text": None}


def test_partly_deleted_template_still_counts():
    """사람이 칸 하나를 지워도 남은 칸으로 종류를 알아본다."""
    parsed = prompt.parse_issue("## 기대 동작\n- 알림이 한 번만 간다")
    assert parsed["type"] == "bug"
    assert parsed["sections"] == {"기대 동작": "- 알림이 한 번만 간다"}


@pytest.mark.parametrize(
    "issue_type, messages, expected",
    [
        ("bug", ["feat: a", "feat: b"], "fix"),  # 이슈 종류가 커밋보다 먼저
        ("feature", ["fix: a"], "feat"),
        (None, ["fix: a", "refactor(api): b", "fix!: c"], "fix"),  # 가장 많이 쓴 머리말
        (None, ["chore: a", "docs: b"], "docs"),  # chore는 제목 머리말이 아님
        (None, ["refactor: a", "docs: b"], "refactor"),  # 같으면 먼저 나온 것
        (None, ["로그인 폼", "Merge branch 'develop'"], "feat"),  # 머리말 없음
    ],
)
def test_default_prefix(issue_type, messages, expected):
    assert prompt.default_prefix(issue_type, messages) == expected


@pytest.mark.parametrize(
    "title, expected",
    [
        ("feat: 로그인 폼 추가", "feat: 로그인 폼 추가"),
        ("Fix(login):  빈 비밀번호 막기", "fix: 빈 비밀번호 막기"),
        ("chore: 로그인 폼 추가", "fix: 로그인 폼 추가"),  # 허용 안 되는 머리말은 바꾼다
        ("로그인 폼 추가", "fix: 로그인 폼 추가"),  # 머리말이 없으면 붙인다
    ],
)
def test_fix_title(title, expected):
    assert prompt.fix_title(title, "fix") == expected


# ---------------------------------------------------------------- 브랜치 · push 목록 (events에서 모으기)

PID = 1515083
NOW = timezone.now()


@pytest.fixture
def project(db, settings):
    settings.GITLAB_PROJECT_ID = PID
    return Project.objects.create(pk=PID, path="tjdgus1947/final-pjt", web_url="https://lab/x", default_branch="develop")


def _event(project, actor, event_type, dedup_key, ago, data, **cols):
    at = NOW - timedelta(minutes=ago)
    return Event.objects.create(
        event_id=uuid.uuid4(), dedup_key=dedup_key, schema_version=1, source="gitlab", event_type=event_type,
        project=project, actor_member=actor, data=data, occurred_at=at, **{"received_at": at, **cols},
    )


def push(project, actor, branch, commits, *, ago, after=None, store_commits=True):
    """정규화 from_push 모양: push 1행 + commit N행. commits = [(sha, message, {"added": [...], ...})], 오래된 순.
    store_commits=False면 commit 행은 이미 다른 브랜치로 저장돼 있다고 보고 만들지 않는다(develop 머지)."""
    after = after or commits[-1][0]
    _event(project, actor, "push", f"gitlab:push:{PID}:{branch}:{after}", ago,
           {"branch": branch, "before_sha": "0" * 40, "after_sha": after,
            "commit_shas": [c[0] for c in commits], "total_commits_count": len(commits), "contains_item_ids": []},
           branch=branch, commit_sha=after)
    for sha, message, files in commits if store_commits else []:
        if not Event.objects.filter(dedup_key=f"gitlab:commit:{sha}").exists():
            _event(project, actor, "commit", f"gitlab:commit:{sha}", ago,
                   {"message": message, "files": {"added": [], "modified": [], "removed": [], **files},
                    "spec_diff": None},
                   branch=branch, commit_sha=sha)


def sha(n):
    return f"{n:07x}" + "a" * 33


def issue_event(project, actor, iid, title, ago):
    _event(project, actor, "issue_changed", f"gitlab:issue:{iid}:update:{ago}", ago,
           {"iid": iid, "action": "update", "state": "opened", "title": title}, issue_iid=iid)


def mr_event(project, actor, iid, branch, ago, *, event_type="mr_opened", state="opened", draft=True, target="develop"):
    _event(project, actor, event_type, f"gitlab:mr:{iid}:{event_type}:{ago}", ago,
           {"iid": iid, "title": "t", "source_branch": branch, "target_branch": target, "state": state,
            "draft": draft, "reviewers": [], "approved_by": []},
           mr_iid=iid, branch=branch)


def login(member):
    c = APIClient()
    c.force_authenticate(user=member.user)
    return c


@pytest.mark.parametrize(
    "branch, iid",
    [("feature/18-login-form", 18), ("26-approval-time", 26), ("fix/7_typo", 7), ("feature/29", 29),
     ("feat/fe-polish", None), ("release/v2-3", None), ("develop", None)],
)
def test_issue_iid_from_branch(branch, iid):
    assert collect.issue_iid(branch) == iid


def test_branches_mine_only_latest_first(project, eunah, sunghyun):
    push(project, eunah, "feature/18-login-form", [(sha(1), "feat: 로그인 폼 UI 추가", {"added": ["LoginForm.vue"]})], ago=300)
    push(project, eunah, "feature/9-dashboard-card", [(sha(2), "feat: 카드", {"modified": ["Card.vue"]})], ago=100)
    push(project, eunah, "feature/18-login-form", [(sha(3), "feat: 입력값 검증 추가\n\n본문", {"added": ["validators.js"]}),
                                                   (sha(4), "fix: 오타", {"modified": ["LoginForm.vue"]})], ago=60)
    push(project, eunah, "develop", [(sha(5), "feat: 바로 develop", {})], ago=10)  # 기본 브랜치는 뺀다
    push(project, sunghyun, "feature/30-fe", [(sha(6), "feat: 화면", {})], ago=5)  # 남의 브랜치
    issue_event(project, eunah, 18, "로그인 폼(옛 제목)", ago=500)
    issue_event(project, eunah, 18, "로그인 폼 만들기", ago=400)

    res = login(eunah).get("/api/mr-writer/branches")

    assert res.status_code == 200
    rows = res.json()["branches"]
    assert [r["branch"] for r in rows] == ["feature/18-login-form", "feature/9-dashboard-card"]
    assert rows[0] == {
        "branch": "feature/18-login-form", "push_count": 2, "commit_count": 3,
        "last_pushed_at": (NOW - timedelta(minutes=60)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "issue": {"iid": 18, "title": "로그인 폼 만들기"}, "mr": None,
    }
    assert rows[1]["issue"] == {"iid": 9, "title": None}  # 이슈 이벤트가 없으면 제목 null


def test_branch_with_mr_and_merged_branch_hidden(project, eunah):
    push(project, eunah, "feature/9-dashboard-card", [(sha(1), "feat: 카드", {})], ago=100)
    mr_event(project, eunah, 9, "feature/9-dashboard-card", ago=90)
    mr_event(project, eunah, 9, "feature/9-dashboard-card", ago=80, event_type="mr_updated", draft=False)
    push(project, eunah, "feature/8-done", [(sha(2), "feat: 끝", {})], ago=200)
    mr_event(project, eunah, 8, "feature/8-done", ago=150, event_type="mr_merged", state="merged")

    rows = login(eunah).get("/api/mr-writer/branches").json()["branches"]

    assert [r["branch"] for r in rows] == ["feature/9-dashboard-card"]  # 머지된 브랜치는 안 보여 준다
    assert rows[0]["mr"] == {"iid": 9, "draft": False, "description_empty": None}  # 마지막 MR 이벤트 기준


def test_backfill_sync_events_count_as_latest(project, eunah):
    """백필의 "지금 모습" 이벤트도 가장 최근 한 건으로 쓴다. occurred_at이 같으면 나중에 받은 것."""
    push(project, eunah, "feature/8-done", [(sha(1), "feat: 끝", {})], ago=200)
    push(project, eunah, "feature/12-title", [(sha(2), "feat: 제목", {})], ago=100)
    mr_event(project, eunah, 8, "feature/8-done", ago=150)
    # 웹훅을 놓친 머지. 머지 시각은 웹훅 mr_opened와 같고, 받은 건 나중
    _event(project, eunah, "mr_merged", "gitlab:mr:8:sync:merged", 150,
           {"iid": 8, "title": "t", "source_branch": "feature/8-done", "target_branch": "develop", "state": "merged",
            "draft": False, "reviewers": [], "approved_by": [], "via": "backfill"},
           mr_iid=8, branch="feature/8-done", received_at=NOW)
    issue_event(project, eunah, 12, "옛 제목", ago=90)
    _event(project, eunah, "issue_changed", "gitlab:issue:12:sync:x", 80,
           {"iid": 12, "action": "sync", "state": "opened", "title": "새 제목", "via": "backfill"}, issue_iid=12)

    rows = login(eunah).get("/api/mr-writer/branches").json()["branches"]

    assert [r["branch"] for r in rows] == ["feature/12-title"]  # 백필로 머지가 들어온 브랜치는 숨김
    assert rows[0]["issue"] == {"iid": 12, "title": "새 제목"}


def test_branch_list_without_project_is_no_project(db, eunah, settings):
    """참여 중인 프로젝트가 없으면 404 no_project (API 명세 v0.4 1장). 화면은 배너를 숨긴다."""
    settings.GITLAB_PROJECT_ID = 0
    res = login(eunah).get("/api/mr-writer/branches")
    assert (res.status_code, res.json()["error"]["code"]) == (404, "no_project")


def test_pushes_skip_develop_commits_and_merge_commits(project, eunah, sunghyun):
    """develop을 브랜치로 머지해 오면 develop 커밋이 push에 같이 실린다. 그 커밋은 이미 branch=develop으로
    저장돼 있어서 빠지고, 머지 커밋도 빠진다. 남는 게 없는 push는 숨긴다(seq는 남은 것끼리 1·2)."""
    branch = "feature/18-login-form"
    push(project, eunah, branch, [(sha(1), "feat: 로그인 폼 UI 추가", {"added": ["frontend/LoginForm.vue"]}),
                                  (sha(2), "feat: 입력값 검증 추가", {"added": ["frontend/validators.js"],
                                                                 "modified": ["frontend/LoginForm.vue"]})], ago=300)
    push(project, sunghyun, "develop", [(sha(7), "feat: 성현 화면", {"added": ["frontend/Team.vue"]})], ago=250)
    push(project, eunah, branch, [(sha(7), "feat: 성현 화면", {}),
                                  (sha(8), "Merge branch 'develop' into feature/18-login-form", {"modified": ["x"]})],
         ago=200, store_commits=False)
    _event(project, eunah, "commit", f"gitlab:commit:{sha(8)}", 200,
           {"message": "Merge branch 'develop' into feature/18-login-form", "files": {"modified": ["x"]}},
           branch=branch, commit_sha=sha(8))
    push(project, eunah, branch, [(sha(3), "fix: 빈 비밀번호 막기\n\n- 자세한 설명", {"modified": ["frontend/validators.js"]})],
         ago=100)

    res = login(eunah).get("/api/mr-writer/branches/feature%2F18-login-form/pushes")

    assert res.status_code == 200
    body = res.json()
    assert body["branch"] == branch
    assert body["issue"] == {"iid": 18, "title": None}
    assert body["target_branch"] == "develop"
    assert (body["commit_count"], body["file_count"]) == (3, 2)
    assert body["pushes"] == [
        {"seq": 1, "pushed_at": (NOW - timedelta(minutes=300)).strftime("%Y-%m-%dT%H:%M:%SZ"),
         "commits": [{"sha": sha(1)[:7], "message": "feat: 로그인 폼 UI 추가"},
                     {"sha": sha(2)[:7], "message": "feat: 입력값 검증 추가"}],
         "files": ["frontend/LoginForm.vue", "frontend/validators.js"]},
        {"seq": 2, "pushed_at": (NOW - timedelta(minutes=100)).strftime("%Y-%m-%dT%H:%M:%SZ"),
         "commits": [{"sha": sha(3)[:7], "message": "fix: 빈 비밀번호 막기"}],  # 화면에는 첫 줄만
         "files": ["frontend/validators.js"]},
    ]
    b = collect.branch_detail(project, branch)
    assert b.commits[-1].message == "fix: 빈 비밀번호 막기\n\n- 자세한 설명"  # AI에는 전체


def test_stale_marker_counts_hidden_push(project, eunah):
    """초안 stale 판단은 숨긴 push(develop 머지만 한 push)까지 포함한 마지막 after_sha."""
    branch = "feature/18-login-form"
    push(project, eunah, branch, [(sha(1), "feat: a", {})], ago=100)
    _event(project, eunah, "commit", f"gitlab:commit:{sha(9)}", 50,
           {"message": "Merge branch 'develop' into x", "files": {}}, branch=branch, commit_sha=sha(9))
    push(project, eunah, branch, [(sha(9), "Merge branch 'develop' into x", {})], ago=50, store_commits=False)

    b = collect.branch_detail(project, branch)

    assert len(b.pushes) == 1
    assert b.last_after_sha == sha(9)


def test_repushed_commit_counted_once(project, eunah):
    """같은 커밋이 push 두 번에 실려 와도(force push 뒤 다시 push 등) 처음 push에만 센다."""
    branch = "feature/18-login-form"
    push(project, eunah, branch, [(sha(1), "feat: a", {})], ago=100)
    push(project, eunah, branch, [(sha(1), "feat: a", {}), (sha(2), "feat: b", {})], ago=50, after=sha(2))

    b = collect.branch_detail(project, branch)

    assert [[c.sha for c in p.commits] for p in b.pushes] == [[sha(1)], [sha(2)]]


def test_pushes_target_branch_from_mr(project, eunah):
    push(project, eunah, "hotfix/3-x", [(sha(1), "fix: x", {})], ago=100)
    mr_event(project, eunah, 3, "hotfix/3-x", ago=90, target="main")
    assert login(eunah).get("/api/mr-writer/branches/hotfix%2F3-x/pushes").json()["target_branch"] == "main"


def test_pushes_unknown_branch_404(project, eunah):
    res = login(eunah).get("/api/mr-writer/branches/feature%2Fnope/pushes")
    assert res.status_code == 404
    assert res.json()["error"] == {"code": "not_found", "message": "이 브랜치에 쌓인 push가 없어요.", "details": None}


def test_mr_writer_needs_login(project):
    assert APIClient().get("/api/mr-writer/branches").status_code == 401


# ---------------------------------------------------------------- 초안 만들기 (LLM · GitLab은 가짜)

BRANCH = "feature/18-login-form"
URL_BRANCH = "feature%2F18-login-form"
OPEN_ISSUES = [{"iid": 20, "title": "비밀번호 규칙", "state": "opened"}, {"iid": 18, "title": "로그인 폼 만들기"}]


@pytest.fixture
def ai_on(settings):
    settings.GMS_KEY, settings.GITLAB_API_TOKEN = "k", "t"
    settings.MRWRITER_SEARCH_MRS = ""  # 테스트에선 실제 ES를 안 부른다. 검색 테스트만 켠다
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def login_branch(project, eunah):
    push(project, eunah, BRANCH, [(sha(1), "feat: 로그인 폼 UI 추가", {"added": ["frontend/src/LoginForm.vue"]}),
                                  (sha(2), "feat: 입력값 검증 추가", {"added": ["frontend/src/validators.js"]})], ago=300)
    push(project, eunah, BRANCH, [(sha(3), "fix: 빈 비밀번호 막기", {"modified": ["frontend/src/validators.js"]})], ago=100)
    return BRANCH


def fake_gitlab(issue_description=FEATURE_ISSUE, template=None, fail=False, issue_state="opened"):
    def get(path, params=None, *, raw=False, project=None):
        if fail:
            raise gitlab.GitLabError("down")
        if raw:
            return template if template is not None else gitlab.BUILTIN_TEMPLATE
        if path == "/repository/compare":  # diff 보내기가 기본으로 켜져 있다 (#32). 여기선 바뀐 줄 없음
            return {"diffs": []}
        if path == "/issues":
            return OPEN_ISSUES
        return {"title": "로그인 폼 만들기", "description": issue_description, "state": issue_state}

    return mock.patch.object(gitlab, "_get", side_effect=get)


GOOD_REPLY = {
    "title": "feat: 로그인 폼 화면 추가",
    "summary": "이메일·비밀번호로 로그인하는 폼을 만들고, 잘못된 입력은 보내기 전에 막아요.",
    "work": [
        {"text": "로그인 폼 화면 추가", "details": ["이메일·비밀번호 입력 칸", "입력값 검증을 `validators.js`로 분리"],
         "refs": [sha(1)[:7], sha(2), "frontend/src/LoginForm.vue"]},
        {"text": "빈 비밀번호 막기", "refs": [sha(3)[:7]]},
    ],
    "review": [{"text": "완료 조건 '비밀번호 8자 미만이면 에러'를 확인해 주세요", "refs": ["#18"]}],
}


def fake_llm(reply=GOOD_REPLY):
    return mock.patch.object(llm, "chat_json", return_value=llm.Reply(data=reply, model="gpt-5.4-mini-2026-03-17"))


def test_builtin_template_matches_repo():
    assert (REPO / gitlab.TEMPLATE_PATH).read_text() == gitlab.BUILTIN_TEMPLATE


def test_create_draft(login_branch, eunah, ai_on):
    with fake_gitlab(), fake_llm() as chat:
        res = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")

    assert res.status_code == 200
    d = res.json()
    assert d["branch"] == BRANCH and d["target_branch"] == "develop"
    assert d["title"] == "feat: 로그인 폼 화면 추가"
    assert d["based_on_pushes"] == 2
    assert d["gitlab_new_mr_url"] == (
        "https://lab/x/-/merge_requests/new?merge_request[source_branch]=feature/18-login-form"
    )
    assert d["body"] == (
        "<!-- 오른쪽 Reviewer 칸에서 리뷰어를, Assignee 칸에서 담당자(본인)를 꼭 지정하세요 -->\n\n"
        "## 관련 이슈\nCloses #18\n\n"
        "## 작업 내용\n"
        "이메일·비밀번호로 로그인하는 폼을 만들고, 잘못된 입력은 보내기 전에 막아요.\n\n"
        "- 로그인 폼 화면 추가\n  - 이메일·비밀번호 입력 칸\n  - 입력값 검증을 `validators.js`로 분리\n"
        "- 빈 비밀번호 막기\n\n"
        "## 리뷰 포인트\n- 완료 조건 '비밀번호 8자 미만이면 에러'를 확인해 주세요\n\n"
        "## 체크리스트\n- [ ] 리뷰어를 지정했어요\n- [ ] 로컬에서 실행해 봤어요\n\n"
        "---\nFlowLab AI로 생성됨"
    )
    assert d["sources"] == [
        {"section": "관련 이슈", "text": "Closes #18", "refs": {"branch": [BRANCH]}},
        {"section": "작업 내용", "text": "로그인 폼 화면 추가",  # 40자 sha도 7자리로 맞춘다
         "refs": {"commit": [sha(1)[:7], sha(2)[:7]], "file": ["frontend/src/LoginForm.vue"]}},
        {"section": "작업 내용", "text": "빈 비밀번호 막기", "refs": {"commit": [sha(3)[:7]]}},
        {"section": "리뷰 포인트", "text": "완료 조건 '비밀번호 8자 미만이면 에러'를 확인해 주세요",
         "refs": {"issue": ["#18"]}},
    ]
    row = MrDraft.objects.get()
    assert (row.member, row.issue_iid, row.based_on_after_sha, row.model, row.sent_diff) == (
        eunah, 18, sha(3), "gpt-5.4-mini-2026-03-17", False)  # diff를 물었지만 바뀐 줄이 없어서 안 보냄

    # AI에 보낸 것: 커밋 메시지·파일·이슈 칸. 첫 초안이라 이전 초안은 없다
    sent = json.loads(chat.call_args.args[0][1]["content"])
    assert "previous_draft" not in sent
    assert sent["recommended_prefix"] == "feat"  # 기능 이슈
    assert sent["issue"] == {"iid": 18, "title": "로그인 폼 만들기", "type": "feature", "sections": {
        "기능 설명": "- 이메일·비밀번호로 로그인하는 폼",
        "완료 조건": "- [ ] 비밀번호가 8자 미만이면 에러를 보여 준다\n- [x] 로그인하면 나의 현황으로 간다"}}
    assert [c["sha"] for c in sent["commits"]] == [sha(1)[:7], sha(2)[:7], sha(3)[:7]]
    assert sent["commits"][0]["files"] == ["frontend/src/LoginForm.vue"]


def test_refs_not_in_facts_are_dropped(login_branch, eunah, ai_on):
    """근거가 입력에 없으면 그 근거를 버리고, 근거가 하나도 안 남은 묶음은 세부까지 같이 버린다."""
    reply = {"title": "feat: x", "summary": "요약", "work": [
        {"text": "있는 커밋 + 없는 커밋", "details": ["세부", "", 3], "refs": [sha(1)[:7], "deadbee"]},
        {"text": "지어낸 커밋", "details": ["지어낸 세부"], "refs": ["deadbee"]},
        {"text": "파일 이름만 쓴 근거", "refs": ["`LoginForm.vue`"]},  # 경로로 맞춘다
        {"text": "없는 파일", "refs": ["backend/x.py"]},
        {"text": "다른 이슈", "refs": ["#99"]},
        {"text": "이슈 내용만 근거", "refs": ["#18"]},  # 이번 커밋·파일 근거가 없으면 작업 내용이 못 됨 (#43)
        {"text": "브랜치는 AI 근거가 아님", "refs": [BRANCH]},
        {"text": "", "refs": [sha(1)[:7]]},
        {"text": "근거 없음"},
        "문자열",
    ], "review": "문자열"}
    with fake_gitlab(), fake_llm(reply):
        d = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()

    assert d["sources"][1:] == [
        {"section": "작업 내용", "text": "있는 커밋 + 없는 커밋", "refs": {"commit": [sha(1)[:7]]}},
        {"section": "작업 내용", "text": "파일 이름만 쓴 근거", "refs": {"file": ["frontend/src/LoginForm.vue"]}},
        # AI가 안 넣은 커밋(sha2·sha3)은 서버가 붙인다 (#43)
        {"section": "작업 내용", "text": "그 밖의 변경", "refs": {"commit": [sha(2)[:7], sha(3)[:7]]}},
    ]
    assert "- 있는 커밋 + 없는 커밋\n  - 세부\n  - 3\n- 파일 이름만 쓴 근거\n" in d["body"]
    assert "지어낸" not in d["body"] and "이슈 내용만 근거" not in d["body"]
    assert "## 리뷰 포인트\n- (리뷰어가 특히 봐줬으면 하는 부분)" in d["body"]  # 비면 템플릿 그대로


def test_issue_title_only_is_not_evidence(login_branch, eunah, ai_on):
    """이슈 본문이 없으면(제목만 보냄) 이슈를 근거로 쓴 문장은 버린다. 없는 '완료 조건'을 지어낸 일 (#32)."""
    reply = {**GOOD_REPLY, "review": [
        {"text": "완료 조건 반영 여부 확인", "refs": ["#18"]},
        {"text": "검증 함수의 경계값을 봐 주세요", "refs": ["#18", "frontend/src/validators.js"]},
    ]}
    with fake_gitlab(issue_description=None), fake_llm(reply):
        d = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()
    assert [s for s in d["sources"] if s["section"] == "리뷰 포인트"] == [
        {"section": "리뷰 포인트", "text": "검증 함수의 경계값을 봐 주세요", "refs": {"file": ["frontend/src/validators.js"]}},
    ]


def test_no_grounded_work_falls_back_to_commits(login_branch, eunah, ai_on):
    reply = {"title": "chore: 정리", "summary": "근거 없는 요약이에요.", "work": [{"text": "지어냄", "refs": ["x"]}]}
    with fake_gitlab(), fake_llm(reply):
        d = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()

    assert d["title"] == "feat: 정리"  # chore는 제목 머리말이 아님 -> 권하는 머리말
    # 요약도 버린다 (근거 있는 작업 내용이 없으니)
    assert "## 작업 내용\n- 로그인 폼 UI 추가\n- 입력값 검증 추가\n- 빈 비밀번호 막기\n" in d["body"]
    assert d["sources"][1] == {"section": "작업 내용", "text": "로그인 폼 UI 추가", "refs": {"commit": [sha(1)[:7]]}}


def test_commits_left_out_by_ai_are_added(login_branch, project, eunah, ai_on):
    """#43: AI가 어느 묶음에도 안 넣은 커밋은 "그 밖의 변경"으로 붙어서, 쌓인 커밋이 모두 작업 내용에 들어간다.
    묶음 근거에 sha가 없어도 그 커밋이 바꾼 파일이 모두 근거에 있으면 들어간 것으로 본다."""
    push(project, eunah, BRANCH, [(sha(4), "docs: README 실행 방법", {"modified": ["README.md"]}),
                                  (sha(5), "fix: 에러 문구 수정\n\n본문", {"modified": ["frontend/src/LoginForm.vue"]})],
         ago=50)
    reply = {**GOOD_REPLY, "work": [
        {"text": "로그인 폼 화면 추가", "refs": ["frontend/src/LoginForm.vue"]},  # sha1·sha5 (파일로)
        {"text": "입력값 검증 추가", "refs": [sha(2)[:7]]},
    ]}
    with fake_gitlab(), fake_llm(reply):
        d = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()

    assert d["sources"][3] == {"section": "작업 내용", "text": "그 밖의 변경",
                               "refs": {"commit": [sha(3)[:7], sha(4)[:7]]}}
    assert "- 입력값 검증 추가\n- 그 밖의 변경\n  - 빈 비밀번호 막기\n  - README 실행 방법\n\n" in d["body"]
    assert d["body"].startswith("<!--") and "이메일·비밀번호로 로그인하는 폼" in d["body"]  # 요약은 남는다


def test_other_work_lists_many_commits_briefly():
    commits = [collect.Commit(sha(i), f"feat: 변경 {i}", []) for i in range(1, 12)]
    other = prompt._other_work(commits)
    assert other["details"][-1] == "외 3개 커밋" and len(other["details"]) == prompt.MAX_OTHER_DETAILS + 1
    assert len(other["refs"]["commit"]) == 11 and prompt._other_work([]) is None


def test_prompt_limits_to_pushed_commits():
    """#43: 프롬프트가 이번 커밋만 쓰고, 모든 커밋을 고르게 담으라고 말한다."""
    p = prompt.SYSTEM_PROMPT
    assert "commits에 있는 변경만" in p and "빠짐없이" in p and "고르게" in p
    assert "work와 summary에는 쓰지 마" in p  # 지난 MR


def test_empty_title_uses_issue_title(login_branch, eunah, ai_on):
    with fake_gitlab(), fake_llm({"work": GOOD_REPLY["work"]}):
        d = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()
    assert d["title"] == "feat: 로그인 폼 만들기"


def test_bug_issue_recommends_fix(login_branch, eunah, ai_on):
    with fake_gitlab(issue_description=BUG_ISSUE), fake_llm() as chat:
        login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    sent = json.loads(chat.call_args.args[0][1]["content"])
    assert sent["recommended_prefix"] == "fix"
    assert set(sent["issue"]["sections"]) == {"문제 상황", "재현 방법", "기대 동작"}


def test_gitlab_down_still_makes_draft(login_branch, project, eunah, ai_on):
    """GitLab을 못 읽어도 막지 않는다: 템플릿은 내장, 이슈는 events의 제목만."""
    issue_event(project, eunah, 18, "로그인 폼(이벤트 제목)", ago=500)
    with fake_gitlab(fail=True), fake_llm() as chat:
        res = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    assert res.status_code == 200
    assert res.json()["body"].startswith("<!-- 오른쪽 Reviewer 칸에서")
    sent = json.loads(chat.call_args.args[0][1]["content"])
    assert sent["issue"] == {"iid": 18, "title": "로그인 폼(이벤트 제목)", "type": None}


def test_template_read_from_gitlab_and_cached(login_branch, eunah, ai_on):
    custom = "## 작업 내용\n-\n\n## 테스트 방법\n- 직접 써 주세요\n"
    with fake_gitlab(template=custom) as get, fake_llm():
        c = login(eunah)
        body = c.post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()["body"]
        c.post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    raw_calls = [call for call in get.call_args_list if call.kwargs.get("raw")]
    assert raw_calls[0].args == ("/repository/files/.gitlab%2Fmerge_request_templates%2FMR.md/raw", {"ref": "develop"})
    assert len(raw_calls) == 1  # 5분 캐시
    # 템플릿에 없는 칸(관련 이슈 · 리뷰 포인트)은 맨 아래에 붙이고, 모르는 칸(테스트 방법)은 그대로
    assert body == (
        "## 작업 내용\n이메일·비밀번호로 로그인하는 폼을 만들고, 잘못된 입력은 보내기 전에 막아요.\n\n"
        "- 로그인 폼 화면 추가\n  - 이메일·비밀번호 입력 칸\n  - 입력값 검증을 `validators.js`로 분리\n"
        "- 빈 비밀번호 막기\n\n"
        "## 테스트 방법\n- 직접 써 주세요\n\n## 관련 이슈\nCloses #18\n\n"
        "## 리뷰 포인트\n- 완료 조건 '비밀번호 8자 미만이면 에러'를 확인해 주세요"
        "\n\n---\nFlowLab AI로 생성됨"
    )


def test_branch_without_issue_keeps_closes_placeholder(project, eunah, ai_on):
    push(project, eunah, "feat/fe-polish", [(sha(1), "feat: 화면", {"modified": ["a.vue"]})], ago=10)
    with fake_gitlab() as get, fake_llm({"title": "feat: 화면", "work": [{"text": "화면", "refs": [sha(1)[:7]]}]}):
        d = login(eunah).post("/api/mr-writer/drafts", {"branch": "feat/fe-polish"}, format="json").json()
    assert "## 관련 이슈\nCloses #\n" in d["body"]
    assert d["sources"][0]["section"] == "작업 내용"  # Closes 근거 없음
    assert not [c for c in get.call_args_list if c.args[0].startswith("/issues/")]  # 이슈 안 읽음


def test_create_draft_errors(project, eunah, ai_on):
    c = login(eunah)
    assert c.post("/api/mr-writer/drafts", {}, format="json").json()["error"]["code"] == "validation_error"
    res = c.post("/api/mr-writer/drafts", {"branch": "feature/nope"}, format="json")
    assert (res.status_code, res.json()["error"]["message"]) == (404, "이 브랜치에 쌓인 push가 없어요.")


def _gms(response=None, error=None):
    """urlopen을 가짜로. response = GMS가 주는 JSON 본문."""
    if error is not None:
        return mock.patch.object(llm.urllib.request, "urlopen", side_effect=error)
    res = mock.MagicMock()
    res.__enter__.return_value.read.return_value = json.dumps(response).encode()
    return mock.patch.object(llm.urllib.request, "urlopen", return_value=res)


def _completion(content):
    return {"model": "gpt-5.4-mini-2026-03-17", "choices": [{"message": {"content": content}}]}


@pytest.mark.parametrize(
    "gms, status, code",
    [
        (_gms(error=TimeoutError()), 504, "ai_timeout"),
        (_gms(error=urllib.error.URLError(TimeoutError())), 504, "ai_timeout"),
        (_gms(error=urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b"bad key"))), 502, "ai_error"),
        (_gms(error=urllib.error.URLError("dns")), 502, "ai_error"),
        (_gms(_completion("JSON 아님")), 502, "ai_error"),
        (_gms(_completion("[1, 2]")), 502, "ai_error"),
        (_gms({"error": "x"}), 502, "ai_error"),
    ],
)
def test_llm_failures(login_branch, eunah, ai_on, gms, status, code):
    with fake_gitlab(), gms:
        res = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    assert (res.status_code, res.json()["error"]["code"]) == (status, code)
    assert not MrDraft.objects.exists()


def test_llm_request_shape(login_branch, eunah, ai_on, settings):
    settings.GMS_BASE_URL, settings.LLM_MODEL = "https://gms/v1", "gpt-5.4-mini"
    with fake_gitlab(), _gms(_completion(json.dumps(GOOD_REPLY))) as urlopen:
        res = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    assert res.status_code == 200
    req, timeout = urlopen.call_args.args[0], urlopen.call_args.kwargs["timeout"]
    assert (req.full_url, req.get_header("Authorization"), timeout) == ("https://gms/v1/chat/completions", "Bearer k", 30)
    payload = json.loads(req.data)
    assert payload["model"] == "gpt-5.4-mini" and payload["response_format"] == {"type": "json_object"}


def test_tokens_used_saved_and_shown_in_connections(login_branch, project, eunah, ai_on, settings):
    """GMS usage.total_tokens를 초안에 저장하고, 설정 연결 상태에 지난 7일 합을 보여 준다."""
    settings.GMS_BASE_URL = "https://gms/v1"
    reply = {**_completion(json.dumps(GOOD_REPLY)), "usage": {"total_tokens": 1234}}
    with fake_gitlab(), _gms(reply):
        login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    old = MrDraft.objects.create(project=project, member=eunah, branch="x", based_on_after_sha="a", push_count=1,
                                 title="t", body="b", tokens_used=9999)
    MrDraft.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=8))  # 지난주는 안 셈

    assert MrDraft.objects.get(branch=BRANCH).tokens_used == 1234
    ai = login(eunah).get("/api/settings/connections").json()["ai"]
    assert ai == {"provider": "SSAFY GMS", "model": "gpt-5.4-mini", "ok": True, "tokens_this_week": 1234}
    settings.GMS_KEY = ""
    assert login(eunah).get("/api/settings/connections").json()["ai"] is None


def test_no_key_is_503(login_branch, eunah, ai_on, settings):
    settings.GMS_KEY = ""
    with fake_gitlab():
        res = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    assert (res.status_code, res.json()["error"]["code"]) == (503, "ai_unavailable")


def test_get_last_draft_and_stale(login_branch, project, eunah, sunghyun, ai_on):
    c = login(eunah)
    assert c.get("/api/mr-writer/drafts", {"branch": BRANCH}).json()["error"] == {
        "code": "not_found", "message": "이 브랜치로 만든 초안이 없어요.", "details": None}
    assert c.get("/api/mr-writer/drafts").status_code == 400

    with fake_gitlab(), fake_llm({**GOOD_REPLY, "title": "feat: 첫 초안"}):
        c.post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    with fake_gitlab(), fake_llm():
        made = c.post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()

    with mock.patch.object(llm, "chat_json") as chat:  # 다시 볼 때는 LLM을 안 부른다
        got = c.get("/api/mr-writer/drafts", {"branch": BRANCH}).json()
    chat.assert_not_called()
    assert got == {**made, "stale": False}  # 마지막 초안

    push(project, eunah, BRANCH, [(sha(4), "feat: 더", {})], ago=1)
    assert c.get("/api/mr-writer/drafts", {"branch": BRANCH}).json()["stale"] is True
    assert login(sunghyun).get("/api/mr-writer/drafts", {"branch": BRANCH}).status_code == 404  # 내 초안만


def test_save_edited_draft(login_branch, project, eunah, sunghyun, ai_on):
    """[임시저장]: 마지막 초안의 제목·본문만 바뀌고, 다시 열거나 [다시 만들기]를 하면 고친 내용을 쓴다."""
    c = login(eunah)
    edited = {"branch": BRANCH, "title": "feat: 내가 고친 제목", "body": "  - 들여쓴 줄\n\n직접 쓴 본문\n"}
    assert c.patch("/api/mr-writer/drafts", edited, format="json").status_code == 404  # 초안이 아직 없음

    with fake_gitlab(), fake_llm():
        made = c.post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()
    res = c.patch("/api/mr-writer/drafts", edited, format="json")
    assert res.status_code == 200
    assert res.json() == {**made, "title": edited["title"], "body": edited["body"], "stale": False}
    assert c.get("/api/mr-writer/drafts", {"branch": BRANCH}).json() == res.json()

    assert c.patch("/api/mr-writer/drafts", {**edited, "title": " "}, format="json").status_code == 400
    assert login(sunghyun).patch("/api/mr-writer/drafts", edited, format="json").status_code == 404  # 내 초안만

    with fake_gitlab(), fake_llm() as chat:
        c.post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    assert "내가 고친 제목" in str(chat.call_args) and "직접 쓴 본문" in str(chat.call_args)


def test_draft_links_to_open_mr(login_branch, project, eunah, ai_on):
    """이미 열린 MR이 있으면 새 MR 화면은 GitLab이 막으므로 그 MR 주소를 준다. 닫힌 MR이면 새로 만든다."""
    c = login(eunah)

    def got():
        return c.get("/api/mr-writer/drafts", {"branch": BRANCH}).json()["open_mr"]

    with fake_gitlab(), fake_llm():
        assert c.post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()["open_mr"] is None
    mr_event(project, eunah, 59, BRANCH, ago=50)
    expected = {"iid": 59, "url": "https://lab/x/-/merge_requests/59"}
    assert got() == expected
    with fake_gitlab(), fake_llm():
        assert c.post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()["open_mr"] == expected
    mr_event(project, eunah, 59, BRANCH, ago=40, event_type="mr_closed", state="closed")
    assert got() is None
    mr_event(project, eunah, 60, BRANCH, ago=30)
    assert got()["iid"] == 60
    mr_event(project, eunah, 60, BRANCH, ago=20, event_type="mr_merged", state="merged")
    assert got() is None


def test_remake_sends_previous_draft_and_new_commits(login_branch, project, eunah, sunghyun, ai_on):
    """[다시 만들기]: 같은 브랜치에서 내가 만든 마지막 초안과, 그 뒤에 쌓인 커밋을 AI에 같이 보낸다 (#32)."""
    c = login(eunah)
    with fake_gitlab(), fake_llm({**GOOD_REPLY, "title": "feat: 첫 초안"}):
        c.post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    push(project, eunah, BRANCH, [(sha(4), "fix: 에러 문구", {"modified": ["frontend/src/LoginForm.vue"]})], ago=1)

    with fake_gitlab(), fake_llm() as chat:
        c.post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    prev = json.loads(chat.call_args.args[0][1]["content"])["previous_draft"]
    assert prev["title"] == "feat: 첫 초안"
    assert prev["body"].startswith("<!-- 오른쪽 Reviewer") and "AI로 생성됨" not in prev["body"]  # 꼬리말은 뗀다
    assert prev["new_commits"] == [sha(4)[:7]]

    with fake_gitlab(), fake_llm() as chat:  # 성현은 이 브랜치로 만든 초안이 없다
        login(sunghyun).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    assert "previous_draft" not in json.loads(chat.call_args.args[0][1]["content"])


def test_commits_since_previous_draft(project, eunah):
    """초안의 마지막 push가 보이면 그 뒤 push들, 숨긴 push(develop 머지만)였으면 초안 시각 뒤 push."""
    push(project, eunah, BRANCH, [(sha(1), "feat: a", {})], ago=300)
    push(project, eunah, BRANCH, [(sha(2), "feat: b", {})], ago=200)
    push(project, eunah, BRANCH, [(sha(3), "feat: c", {})], ago=100)
    b = collect.branch_detail(project, BRANCH)
    assert [x.sha for x in collect.commits_since(b, sha(2), NOW)] == [sha(3)]
    assert collect.commits_since(b, sha(3), NOW) == []
    hidden = NOW - timedelta(minutes=150)  # 보이는 push에 없는 after_sha -> 시각으로
    assert [x.sha for x in collect.commits_since(b, "f" * 40, hidden)] == [sha(3)]


def test_old_sources_shape_is_converted_on_read(login_branch, project, eunah):
    """#32 전에 저장한 근거({"type", "refs": [...]})도 지금 모양으로 읽는다."""
    MrDraft.objects.create(project=project, member=eunah, branch=BRANCH, issue_iid=18, based_on_after_sha=sha(3),
                           push_count=2, title="fix: x", body="b", sources=[
                               {"text": "Closes #18", "type": "branch", "refs": [BRANCH]},
                               {"text": "빌드 고침", "type": "commit", "refs": [sha(1)[:7]]}])
    got = login(eunah).get("/api/mr-writer/drafts", {"branch": BRANCH}).json()
    assert got["sources"] == [
        {"section": None, "text": "Closes #18", "refs": {"branch": [BRANCH]}},
        {"section": None, "text": "빌드 고침", "refs": {"commit": [sha(1)[:7]]}},
    ]


# ---------------------------------------------------------------- 비슷한 지난 MR (#32, F1306 검색 → F1308 근거)

PAST_MRS = [
    {"iid": 12, "title": "로그인 API 추가", "url": "https://gitlab/x/-/merge_requests/12", "score": 3.2,
     "merged_at": "2026-12-10T09:00:00+09:00",
     "description": "<!-- 리뷰어 지정 -->\n## 작업 내용\n- 세션 로그인 API\n\n---\nFlowLab AI로 생성됨"},
    {"iid": 12, "title": "중복", "description": ""},  # 같은 MR은 한 번만
    {"title": "iid 없음"},  # 모양이 틀린 결과는 버린다
    {"iid": 7, "title": "회원가입 폼", "description": "폼 검증"},
]


def search_with(hits=None, error=None):
    fn = mock.Mock(return_value=hits, side_effect=error)
    return fn, mock.patch.object(similar, "import_string", return_value=fn)


def test_similar_mrs_sent_and_cited(login_branch, eunah, ai_on, settings):
    """검색 모듈이 있으면 비슷한 지난 MR을 찾아 AI에 보내고, 리뷰 포인트에서 "!12"를 근거로 받는다.
    작업 내용에는 지난 MR을 근거로 안 받고(#43, 이번 MR의 변경이 아니라서), 지난 MR만 근거로 단 문장은 버린다."""
    settings.MRWRITER_SEARCH_MRS = "insights.search.search_mrs"
    reply = {**GOOD_REPLY, "work": [
        {"text": "로그인 폼 화면 추가", "details": ["이메일·비밀번호 입력 칸"], "refs": [sha(1)[:7], "!12", "!99"]},
        {"text": "입력값 검증 추가", "refs": [sha(2)[:7], sha(3)[:7]]},
        {"text": "세션 로그인 API", "refs": ["!12"]},  # 지난 MR 근거만 -> 버림
    ], "review": [
        {"text": "!12 세션 API와 응답 모양이 맞는지 봐 주세요", "refs": ["!12", "frontend/src/LoginForm.vue"]},
        {"text": "지난 MR만 근거", "refs": ["!12"]},  # 버림
    ]}
    fn, patch = search_with(PAST_MRS)
    with patch, fake_gitlab(), fake_llm(reply) as chat:
        res = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")

    assert res.status_code == 200
    query = fn.call_args.args[0]
    assert "로그인 폼 만들기" in query and "로그인 폼 UI 추가" in query and "feat:" not in query
    assert fn.call_args.kwargs == {"exclude_branch": BRANCH, "limit": 3, "project_id": PID,  # 고른 프로젝트 MR만 (v0.4)
                                   "files": ["frontend/src/LoginForm.vue", "frontend/src/validators.js"]}
    past = json.loads(chat.call_args.args[0][1]["content"])["past_mrs"]
    assert [m["id"] for m in past] == ["!12", "!7"]
    assert past[0]["description"] == "## 작업 내용\n- 세션 로그인 API"  # 주석·꼬리말은 뗀다
    assert res.json()["past_mrs"] == [  # 화면 "검색으로 찾은 비슷한 지난 MR"
        {"iid": 12, "title": "로그인 API 추가", "url": "https://gitlab/x/-/merge_requests/12"},
        {"iid": 7, "title": "회원가입 폼", "url": None}]
    stored = login(eunah).get("/api/mr-writer/drafts", {"branch": BRANCH}).json()
    assert stored["past_mrs"] == res.json()["past_mrs"]  # 다시 보기에도 남는다
    assert [s for s in res.json()["sources"] if s["section"] != "관련 이슈"] == [
        {"section": "작업 내용", "text": "로그인 폼 화면 추가", "refs": {"commit": [sha(1)[:7]]}},
        {"section": "작업 내용", "text": "입력값 검증 추가", "refs": {"commit": [sha(2)[:7], sha(3)[:7]]}},
        {"section": "리뷰 포인트", "text": "!12 세션 API와 응답 모양이 맞는지 봐 주세요",
         "refs": {"file": ["frontend/src/LoginForm.vue"], "mr": ["!12"]}},
    ]


@pytest.mark.parametrize("hits, error", [(None, SearchUnavailable()), (None, RuntimeError("x")), ("not a list", None),
                                         ([], None)])
def test_search_failure_or_empty_still_makes_draft(login_branch, eunah, ai_on, settings, hits, error):
    settings.MRWRITER_SEARCH_MRS = "insights.search.search_mrs"
    _, patch = search_with(hits, error)
    with patch, fake_gitlab(), fake_llm() as chat:
        res = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    assert res.status_code == 200
    assert "past_mrs" not in json.loads(chat.call_args.args[0][1]["content"])


def test_no_search_module_configured(login_branch, eunah, ai_on):
    """검색 모듈 경로를 비우면 찾지 않는다."""
    _, patch = search_with(PAST_MRS)
    with patch as imp, fake_gitlab(), fake_llm() as chat:
        login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    imp.assert_not_called()
    assert "past_mrs" not in json.loads(chat.call_args.args[0][1]["content"])


# ---------------------------------------------------------------- 설정: 코드 diff 보내기 (API 명세 4.7)



def test_mr_writer_settings_default_and_toggle(db, eunah):
    c = login(eunah)
    assert c.get("/api/settings/mr-writer").json() == {
        "template_path": ".gitlab/merge_request_templates/MR.md",
        "title_prefixes": ["feat", "fix", "refactor", "docs"],
        "send_commit_messages": True,
        "send_file_names": True,
        "send_issue_text": True,
        "send_previous_draft": True,
        "send_code_diff": True,  # 기본으로 켠다 (#32)
    }
    res = c.put("/api/settings/mr-writer", {"send_code_diff": False, "template_path": "x.md"}, format="json")
    assert res.status_code == 200
    assert res.json()["send_code_diff"] is False
    assert res.json()["template_path"] == ".gitlab/merge_request_templates/MR.md"  # 고정값은 안 바뀐다
    s = MrWriterSettings.load()
    assert (s.send_code_diff, s.updated_by) == (False, eunah)
    assert c.put("/api/settings/mr-writer", {"send_code_diff": "몰라"}, format="json").status_code == 400


DIFFS = [
    {"new_path": "frontend/src/validators.js", "old_path": "frontend/src/validators.js", "deleted_file": False,
     "diff": "@@ -1 +1,2 @@\n+export const minLength = 8\n+const API_KEY = 'sk-live-abcdef'\n"},
    {"new_path": ".env", "old_path": ".env", "deleted_file": False, "diff": "+GMS_KEY=real-key\n"},
    {"new_path": "old.js", "old_path": "old.js", "deleted_file": True, "diff": "-gone\n"},
    # 쌓인 push의 커밋이 안 바꾼 파일 (#43): compare에는 있어도 AI에 안 보낸다
    {"new_path": "backend/not_in_pushes.py", "old_path": "backend/not_in_pushes.py", "deleted_file": False,
     "diff": "+def other_work(): ...\n"},
]


def fake_gitlab_with_diff(fail_compare=False):
    def get(path, params=None, *, raw=False, project=None):
        if raw:
            return gitlab.BUILTIN_TEMPLATE
        if path == "/repository/compare":
            if fail_compare:
                raise gitlab.GitLabError("down")
            return {"diffs": DIFFS}
        if path == "/issues":
            return OPEN_ISSUES
        return {"title": "로그인 폼 만들기", "description": FEATURE_ISSUE}

    return mock.patch.object(gitlab, "_get", side_effect=get)


def test_diff_not_sent_when_off(login_branch, eunah, ai_on):
    MrWriterSettings.objects.create(send_code_diff=False)
    with fake_gitlab_with_diff() as get, fake_llm() as chat:
        d = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()
    assert d["sent_diff"] is False
    assert not [c for c in get.call_args_list if c.args[0] == "/repository/compare"]  # GitLab에 묻지도 않는다
    assert "diffs" not in json.loads(chat.call_args.args[0][1]["content"])
    assert MrDraft.objects.get().sent_diff is False


def test_diff_sent_when_on_filtered_and_masked(login_branch, eunah, ai_on):
    with fake_gitlab_with_diff() as get, fake_llm() as chat:
        d = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()

    assert d["sent_diff"] is True and MrDraft.objects.get().sent_diff is True
    compare = [c for c in get.call_args_list if c.args[0] == "/repository/compare"]
    assert compare[0].args[1] == {"from": "develop", "to": BRANCH, "straight": "false"}  # MR에 들어갈 변경만
    sent = json.loads(chat.call_args.args[0][1]["content"])
    assert sent["diffs"] == [{  # .env·지운 파일·이번 커밋이 안 바꾼 파일은 빠지고, 키 값은 가린다
        "path": "frontend/src/validators.js",
        "diff": "@@ -1 +1,2 @@\n+export const minLength = 8\n+const API_KEY = '***'\n",
    }]
    assert "real-key" not in chat.call_args.args[0][1]["content"]
    assert "other_work" not in chat.call_args.args[0][1]["content"]


def test_own_diffs_only_files_of_pushed_commits():
    """#43: diff는 지금 쌓인 커밋이 바꾼 파일만. 이름을 바꾼 파일은 옛 경로로도 맞춘다."""
    diffs = [{"path": "a.py", "old_path": "a.py"}, {"path": "new.py", "old_path": "old.py"},
             {"path": "other.py", "old_path": "other.py"}]
    assert [d["path"] for d in prompt.own_diffs(diffs, ["a.py", "old.py"])] == ["a.py", "new.py"]


def test_safe_diffs_split_evenly():
    """#43: 큰 파일 하나가 앞에서 몫을 다 써도 뒤 파일이 빠지지 않는다."""
    diffs = [{"path": "huge.py", "diff": "+" + "a" * 50000}] + [{"path": f"s{i}.py", "diff": "+b"} for i in range(5)]
    out = prompt.safe_diffs(diffs)
    assert [d["path"] for d in out] == ["huge.py", "s0.py", "s1.py", "s2.py", "s3.py", "s4.py"]
    assert len(out[0]["diff"]) == prompt.DIFF_FILE_LIMIT + len("\n… (잘림)")  # 파일 6개 몫 5,000 > 파일당 4,000
    many = [{"path": f"f{i}.py", "diff": "+" + "a" * 2000} for i in range(20)]
    out = prompt.safe_diffs(many)
    assert len(out) == 20 and all(len(d["diff"]) == 30000 // 20 for d in out)  # 잘림 표시까지 몫 안에


def test_diff_on_but_gitlab_down_still_makes_draft(login_branch, eunah, ai_on):
    with fake_gitlab_with_diff(fail_compare=True), fake_llm() as chat:
        res = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json")
    assert res.status_code == 200 and res.json()["sent_diff"] is False  # 실제로 보냈을 때만 true
    assert "diffs" not in json.loads(chat.call_args.args[0][1]["content"])


def test_safe_diffs_limits():
    big = [{"path": f"f{i}.py", "diff": "+" + "a" * 5000} for i in range(10)]
    out = prompt.safe_diffs(big)
    assert all(len(d["diff"]) <= prompt.DIFF_FILE_LIMIT + len("\n… (잘림)") for d in out)
    assert out[0]["diff"].endswith("… (잘림)")
    assert sum(len(d["diff"]) for d in out) <= prompt.DIFF_TOTAL_LIMIT
    skipped = ["config/.env.local", "certs/server.pem", "frontend/package-lock.json", "a/client_secret.json",
               "deploy/id_rsa", "dist/app.min.js", "x/credentials.yml"]
    assert prompt.safe_diffs([{"path": p, "diff": "+x"} for p in skipped]) == []
    masked = prompt.safe_diffs([{"path": "a.py", "diff": '+DB_PASSWORD=pw123456\n+monkey = 12345\n+token: "abcd1234"'}])
    assert masked[0]["diff"] == '+DB_PASSWORD=***\n+monkey = 12345\n+token: "***"'


def test_real_search_mrs_shape_fits(settings):
    """성현님 insights.search.search_mrs 결과를 그대로 읽을 수 있나 (ES 응답만 흉내)."""
    from insights import search

    settings.MRWRITER_SEARCH_MRS = "insights.search.search_mrs"
    es_res = {"hits": {"hits": [{"_score": 4.2, "_source": {
        "mr_iid": 20, "title": "승인 이벤트 처리", "body": "승인 이벤트 처리 updated_at으로 시각을 잡음",
        "url": "https://gitlab/x/-/merge_requests/20", "source_branch": "feature/20-approve",
        "merged_at": "2026-12-12T09:00:00+09:00", "files": ["pipeline/normalizer/normalize.py"]}}]}}
    with mock.patch.object(search.es, "search", return_value=es_res) as es_search:
        got = similar.find("승인 시각", exclude_branch="26-approval-time", files=["pipeline/normalizer/normalize.py"])
    assert got == [similar.PastMr(iid=20, title="승인 이벤트 처리", description="updated_at으로 시각을 잡음",
                                  url="https://gitlab/x/-/merge_requests/20", merged_at="2026-12-12T09:00:00+09:00")]
    assert es_search.call_args.kwargs == {"timeout": 2}


# ---------------------------------------------------------------- 관련 이슈: AI는 추천만, 사람이 고른다 (#41)


def test_open_issues(project, eunah, ai_on):
    with fake_gitlab() as get:
        res = login(eunah).get("/api/mr-writer/issues")
    assert res.json() == {"issues": [{"iid": 20, "title": "비밀번호 규칙"}, {"iid": 18, "title": "로그인 폼 만들기"}]}
    assert get.call_args.args[1]["state"] == "opened"
    with fake_gitlab(fail=True):
        assert login(eunah).get("/api/mr-writer/issues").json() == {"issues": []}


@pytest.mark.parametrize(
    "ref, expected", [("#20", {"iid": 20, "title": "비밀번호 규칙"}), ("#99", None), (None, None), (["#20"], None)]
)
def test_ai_only_suggests_issue(login_branch, eunah, ai_on, ref, expected):
    """추천은 따로 실리고 본문은 브랜치 이름의 이슈 그대로다. 열린 이슈가 아닌 번호는 버린다."""
    with fake_gitlab(), fake_llm({**GOOD_REPLY, "suggested_issue": ref}) as chat:
        d = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH}, format="json").json()
    assert d["suggested_issue"] == expected
    assert "Closes #18" in d["body"]
    sent = json.loads(chat.call_args.args[0][1]["content"])
    assert sent["open_issues"][0] == {"id": "#20", "title": "비밀번호 규칙"}
    again = login(eunah).get("/api/mr-writer/drafts", {"branch": BRANCH}).json()
    assert again["suggested_issue"] == expected


def test_remake_keeps_picked_issue(login_branch, eunah, ai_on):
    with fake_gitlab(), fake_llm():
        d = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH, "issue_iid": 20}, format="json").json()
    assert "Closes #20" in d["body"]
    assert d["sources"][0] == {"section": "관련 이슈", "text": "Closes #20", "refs": {}}
    assert MrDraft.objects.get().issue_iid == 20


@pytest.mark.parametrize("payload", [{}, {"issue_iid": 18}])
def test_closed_issue_is_not_used(login_branch, eunah, ai_on, payload):
    """브랜치 이름의 이슈든 고른 이슈든 닫혔으면 Closes를 비우고 AI에도 안 보낸다."""
    with fake_gitlab(issue_state="closed"), fake_llm() as chat:
        res = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH, **payload}, format="json")
    assert "## 관련 이슈\nCloses #\n" in res.json()["body"]
    assert json.loads(chat.call_args.args[0][1]["content"])["issue"] is None
    assert MrDraft.objects.get().issue_iid is None


def test_is_open():
    opened = [{"iid": 20, "title": "a"}]
    assert is_open(41, {"state": "opened"}, opened)  # 100개 목록 밖이어도 이슈 상태가 먼저
    assert not is_open(20, {"state": "closed"}, opened)
    assert is_open(20, None, opened) and not is_open(41, None, opened)
    assert is_open(41, None, None)  # GitLab을 못 읽음


def test_no_issue_picked(login_branch, eunah, ai_on):
    """[선택 안 함](null)이면 브랜치 이름에 번호가 있어도 이슈 없이 만든다."""
    with fake_gitlab(), fake_llm() as chat:
        res = login(eunah).post("/api/mr-writer/drafts", {"branch": BRANCH, "issue_iid": None}, format="json")
    assert "## 관련 이슈\nCloses #\n" in res.json()["body"]
    assert json.loads(chat.call_args.args[0][1]["content"])["issue"] is None
