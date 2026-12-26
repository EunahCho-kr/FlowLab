"""pytest airflow/tests -q   (Airflow·DB·ES 없이 순수 함수만)"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dags"))

import sotong_tasks as t  # noqa: E402

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def cand(i, sim, kw=(), days=1, state="open"):
    return {"id": i, "sim": sim, "keywords": list(kw), "created_at": NOW - timedelta(days=days), "state": state}


def test_rank_orders_by_score_and_cuts():
    cands = [cand(1, 0.9), cand(2, 0.5), cand(3, 0.2), cand(4, 0.85, state="resolved"), cand(5, 0.6),
             cand(6, 0.55), cand(7, 0.7)]
    recs = t.rank_candidates([], cands, NOW)
    assert [r["rec_doc_id"] for r in recs] == [4, 1, 7, 5, 6]  # 해결된 4가 1보다 앞 (가산점), 0.2는 기준 미달
    assert [r["rank"] for r in recs] == [1, 2, 3, 4, 5]


def test_keywords_and_recency_break_ties():
    kw = ["backend/items/views.py", "응답"]
    a = cand(1, 0.6, kw=["backend/items/views.py", "응답"], days=1)
    b = cand(2, 0.6, kw=["다른"], days=1)
    c = cand(3, 0.6, kw=["다른"], days=60)
    recs = t.rank_candidates(kw, [c, b, a], NOW)
    assert [r["rec_doc_id"] for r in recs] == [1, 2, 3]
    assert recs[0]["reasons"] == ["같은 파일 backend/items/views.py", "같은 키워드 응답"]
    assert recs[1]["reasons"] == ["내용이 비슷해요"]  # 겹치는 키워드가 없으면 유사도 이유


def test_no_candidates_no_recs():
    assert t.rank_candidates(["x"], [], NOW) == []
    assert t.rank_candidates(["x"], [cand(1, None)], NOW) == []


def test_jaccard_and_recency():
    assert t.jaccard(["a", "b"], ["b", "c"]) == 1 / 3
    assert t.jaccard([], ["a"]) == 0.0
    assert t.recency(NOW, NOW) == 1.0
    assert abs(t.recency(NOW - timedelta(days=14), NOW) - 0.3679) < 1e-3


def test_to_es_doc():
    row = {"id": 7, "doc_key": "thread:1:d", "project_id": 1, "kind": "thread", "state": "open", "prefix": "question",
           "mr_iid": 7, "issue_iid": None, "discussion_id": "d", "author_member_id": 2, "title": "제목",
           "body": "본문", "keywords": None, "url": None,
           "created_at": NOW, "updated_at": NOW, "meta": {}}
    d = t.to_es_doc(row)
    assert d["doc_id"] == 7 and d["keywords"] == [] and d["created_at"] == NOW.isoformat()
    assert set(d) == (set(t.DOC_FIELDS) - {"meta"}) | {"doc_id", "suggest"}


def test_to_es_doc_mr_meta_flattened():
    row = {"id": 8, "doc_key": "mr:1:7", "project_id": 1, "kind": "mr", "state": "merged", "prefix": None,
           "mr_iid": 7, "issue_iid": None, "discussion_id": None, "author_member_id": 1, "title": "t", "body": "b",
           "keywords": [], "url": "u", "created_at": NOW, "updated_at": NOW,
           "meta": {"source_branch": "feature/12-x", "target_branch": "develop", "merged_at": "2026-12-16T01:00:00Z",
                    "linked_issue_iid": 12, "files": ["a.py"]}}
    d = t.to_es_doc(row)
    assert d["source_branch"] == "feature/12-x" and d["files"] == ["a.py"] and d["linked_issue_iid"] == 12
    assert "meta" not in d and set(t.MR_PROPS) <= set(t.INDEX_BODY["mappings"]["properties"])


def test_index_mapping_uses_nori():
    a = t.INDEX_BODY["settings"]["analysis"]
    assert a["tokenizer"]["ko_tok"]["type"] == "nori_tokenizer"
    props = t.INDEX_BODY["mappings"]["properties"]
    assert props["title"]["analyzer"] == props["body"]["analyzer"] == "ko"
    assert props["kind"]["type"] == "keyword"  # 필터는 점수에 안 들어가는 keyword


def test_suggest_inputs_strip_prefix_dedupe_cap():
    got = t.suggest_inputs("Draft: feat: 로그인 폼 화면", ["로그인", "폼", "로그인", "LoginForm.vue"])
    assert got == ["Draft: feat: 로그인 폼 화면", "로그인 폼 화면", "로그인", "LoginForm.vue"]  # "폼"은 1글자라 뺀다
    assert t.suggest_inputs(None, []) == []
    assert len(t.suggest_inputs("제목", [f"키워드{i}" for i in range(40)])) == t.SUGGEST_MAX


def test_needs_full_reindex_by_mapping_version():
    assert t.needs_full_reindex({"sotong-docs": {"mappings": {"properties": {}}}})  # 판 없음 = v1
    assert not t.needs_full_reindex({"sotong-docs": {"mappings": {"_meta": {"version": t.INDEX_VERSION}}}})
    assert t.INDEX_BODY["mappings"]["_meta"]["version"] == t.INDEX_VERSION
    assert t.INDEX_BODY["mappings"]["properties"]["suggest"]["type"] == "completion"
    assert t.needs_full_reindex({"sotong-docs": {"mappings": {"_meta": {"version": 2}}}})  # v2 -> 프로젝트 문맥 없음


def test_suggest_has_project_context():
    row = {"id": 1, "project_id": 7, "title": "로그인 폼", "keywords": ["로그인"]}
    assert t.to_es_doc(row)["suggest"]["contexts"] == {"project": ["7"]}
    assert t.INDEX_BODY["mappings"]["properties"]["suggest"]["contexts"] == [{"name": "project", "type": "category"}]


def test_collect_since_watermark():
    now = datetime(2026, 12, 19, 5, 0, tzinfo=timezone.utc)
    assert t.collect_since(None, now) == now - timedelta(minutes=30)                      # 처음
    assert t.collect_since(now - timedelta(minutes=10), now) == now - timedelta(minutes=30)  # 평소 (10분 전 성공)
    # 노트북이 14시간 꺼져 있었다 -> 마지막 성공 20분 전부터 다 읽는다
    assert t.collect_since(now - timedelta(hours=14), now) == now - timedelta(hours=14, minutes=20)
    assert t.collect_since(now - timedelta(days=30), now) == now - timedelta(days=6)       # 최대 6일


# ---------- 주기 수집: 프로젝트 여러 개 (v0.4) ----------

def _fake_collect(monkeypatch, targets, fail_ids=()):
    import pytest
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pipeline" / "backfill"))
    bf = pytest.importorskip("backfill")
    pj = pytest.importorskip("projects")
    runs, planned = [], []
    monkeypatch.setattr(t, "record_run", lambda *a, **k: runs.append((a, k)))
    monkeypatch.setattr(t, "last_ok_collect", lambda pid, env_id: {1234: NOW - timedelta(hours=3)}.get(pid))
    monkeypatch.setattr(t, "_now", lambda: NOW)
    monkeypatch.setattr(pj, "active_projects", lambda: targets)
    monkeypatch.setattr(pj, "env_project", lambda: {"id": 1234, "path": "", "token": ""})

    def plan(api, pid, start, now):
        if pid in fail_ids:
            raise RuntimeError("401 Unauthorized")
        planned.append((pid, start))
        return [{"x": 1}]

    monkeypatch.setattr(bf, "resolve", lambda p, base: ("api", p["id"]))
    monkeypatch.setattr(bf, "plan", plan)
    monkeypatch.setattr(bf, "produce_all", lambda envs, pid, boot: len(envs))
    return runs, planned


def test_collect_each_project_with_its_own_watermark(monkeypatch):
    runs, planned = _fake_collect(monkeypatch, [{"id": 1234, "path": "a/final-pjt", "token": "t1"},
                                                {"id": 5678, "path": "b/second", "token": "t2"}])
    assert t.collect() == 2
    assert planned == [(1234, NOW - timedelta(hours=3, minutes=20)),   # 마지막 성공 3시간 전 - 겹침 20분
                       (5678, NOW - timedelta(minutes=30))]             # 처음 도는 프로젝트
    assert [(a[3], k["project_id"]) for a, k in runs] == [(True, 1234), (True, 5678)]
    assert runs[0][0][4].startswith("final-pjt: ")


def test_collect_one_failure_does_not_stop_others(monkeypatch):
    import pytest
    runs, planned = _fake_collect(monkeypatch, [{"id": 1234, "path": "a/final-pjt", "token": "t1"},
                                                {"id": 5678, "path": "b/second", "token": ""},
                                                {"id": 9000, "path": "c/third", "token": "t3"}], fail_ids={1234})
    with pytest.raises(RuntimeError, match="final-pjt, second"):
        t.collect()
    assert [p for p, _ in planned] == [9000]
    assert [(a[3], k["project_id"]) for a, k in runs] == [(False, 1234), (False, 5678), (True, 9000)]
    assert "토큰" in runs[1][0][4]
