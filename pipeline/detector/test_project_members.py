"""프로젝트 여러 개 (v0.4): 받는 사람은 그 프로젝트 팀원 중에서만, 역할은 그 프로젝트에서의 역할로.
gap_logic은 그대로고 store.members_for가 넘기는 팀원 표만 바뀐다."""

import gap_logic as gl
import store
from test_gap_logic import MEMBERS, RULES, T, W, commit, mr

CFG = {"members": MEMBERS, "project_members": None}


def cfg(pm):
    return {**CFG, "project_members": store.project_members_from_rows(pm)}


def test_no_project_members_table_means_everyone():
    assert store.members_for(CFG, 1234) == MEMBERS  # 마이그레이션 전·JSON 설정은 지금처럼


def test_only_project_members_with_project_roles():
    c = cfg([(1234, 1, ["backend"]), (1234, 2, ["backend"]), (5678, 3, ["data"])])
    m = store.members_for(c, 1234)
    assert [(x["member_id"], x["roles"]) for x in m] == [(1, ["backend"]), (2, ["backend"])]
    assert [(x["member_id"], x["roles"]) for x in store.members_for(c, 5678)] == [(3, ["data"])]
    assert m[0]["name"] == "성현" and MEMBERS[0]["roles"] == ["frontend", "data"]  # 원래 표는 안 바뀜


def test_roles_table_missing_falls_back_to_member_roles():
    c = cfg([(1234, 1, None)])
    assert store.members_for(c, 1234)[0]["roles"] == ["frontend", "data"]


def test_empty_project_makes_no_items():
    c = cfg([(1234, 1, []), (1234, 2, [])])
    s = {}
    e = mr(T(0), "mr_opened", reviewers=[1])
    e = store.project_view({**e, "project_id": 9999}, c)
    gl.on_mr_event(s, e, store.members_for(c, 9999), W)
    assert not gl._items(s)


def test_reviewer_outside_project_gets_no_item():
    """민수(3)는 5678 팀원이라 1234 MR의 리뷰어로 지정돼도 1234에서는 항목이 안 생긴다."""
    c = cfg([(1234, 1, []), (1234, 2, []), (5678, 3, [])])
    s = {}
    e = store.project_view(mr(T(0), "mr_opened", reviewers=[1, 3]), c)
    gl.on_mr_event(s, e, store.members_for(c, 1234), W)
    assert sorted(gl._items(s)) == ["review:1234:7:1"]


def test_change_rule_uses_project_roles():
    """규칙 1(openapi.json -> 프론트 리뷰어 필요)은 공통. 1234에서 성현(1)은 백엔드라 리뷰어로 있어도 모자란다.
    전체 역할(성현 = 프론트·데이터)로 보면 test_change_already_has_reviewer처럼 항목이 안 생긴다."""
    c = cfg([(1234, 1, ["backend"]), (1234, 2, ["backend"]), (1234, 3, ["frontend"])])
    m = store.members_for(c, 1234)
    s = {}
    gl.on_push(s, commit(T(0), ["docs/openapi.json"]), m, RULES, W)
    gl.on_branch_mr(s, mr(T(10), reviewers=[1]), m, RULES, W)
    item = s["change:1234:7:1"]
    assert item["suggest"] == [3]


def test_project_view_clears_outsiders_like_bots():
    c = cfg([(1234, 1, []), (1234, 2, [])])
    e = {"project_id": 1234, "actor": {"member_id": 3}, "data": {
        "author_member_id": 3, "reviewers": [1, 3], "approved_by": [3], "assignees": [2, 3],
        "mr_author_member_id": 2, "issue_assignees": [3]}}
    v = store.project_view(e, c)
    assert v["actor"]["member_id"] is None
    assert v["data"] == {"author_member_id": None, "reviewers": [1], "approved_by": [], "assignees": [2],
                         "mr_author_member_id": 2, "issue_assignees": []}
    assert e["data"]["reviewers"] == [1, 3] and e["actor"]["member_id"] == 3   # 원래 이벤트는 그대로
    assert store.project_view(e, CFG) is e                                      # 테이블 없으면 그대로


def test_mm_mention_of_outsider_is_ignored():
    from test_gap_logic import mm
    c = cfg([(1234, 1, []), (1234, 2, [])])
    s = {}
    e = store.project_view(mm(T(0), actor=1, mentions=("ea", "ms"), mr_iids=(7,)), c)
    gl.on_mm(s, e, store.members_for(c, 1234), W, "mr", 7)
    (item,) = gl._items(s).values()
    assert [r["member_id"] for r in item["recipients"]] == [2]   # 민수(ms)는 이 프로젝트 팀원이 아님
