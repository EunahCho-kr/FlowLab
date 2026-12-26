"""검색 · 추천 · 집계 · 파이프라인 상태 API (insights). 파이프라인 테이블과 ES는 가짜로 바꿔 끼운다
(테스트 DB는 sqlite라 managed = False 테이블이 없다)."""

from datetime import date, timedelta

import pytest
from django.utils import timezone

from insights import es, mapping, queries, search
from items.models import Item, ItemRecipient
from members.models import Project

PID = 1515083
LAB = "https://lab.ssafy.com/tjdgus1947/final-pjt"
NOW = timezone.now().replace(microsecond=0)


@pytest.fixture
def project(db, settings):
    settings.GITLAB_PROJECT_ID = PID
    return Project.objects.create(pk=PID, path="tjdgus1947/final-pjt", web_url=LAB)


def item(project, actor, key, kind, recipient=None, status="waiting", mr=None):
    i = Item.objects.create(item_key=key, project=project, kind=kind, status=status, title=key, actor_member=actor,
                            target_mr_iid=mr, changed_at=NOW, due_at=NOW + timedelta(days=1))
    if recipient:
        ItemRecipient.objects.create(item=i, member=recipient, reason="author")
    return i


def hit(doc, score=1.0, hl=None):
    return {"_score": score, "_source": doc, **({"highlight": hl} if hl else {})}


THREAD = {"doc_key": f"thread:{PID}:d1", "project_id": PID, "kind": "thread", "mr_iid": 7, "issue_iid": None,
          "discussion_id": "d1", "title": "응답 형식 질문", "body": "응답에 <due_at>이 없어요"}
MR7 = {"doc_key": f"mr:{PID}:7", "project_id": PID, "kind": "mr", "mr_iid": 7, "issue_iid": None,
       "discussion_id": None, "title": "감지 API", "body": "감지 API 응답"}


# ---------- 짝짓기 (순수 함수) ----------

def test_doc_key_of_item():
    assert mapping.doc_key_of_item(f"comment:{PID}:7:abc") == f"thread:{PID}:abc"
    assert mapping.doc_key_of_item(f"issue_comment:{PID}:12:abc") == f"thread:{PID}:abc"
    assert mapping.doc_key_of_item(f"review:{PID}:7:2") == f"mr:{PID}:7"
    assert mapping.doc_key_of_item(f"merge:{PID}:7") == f"mr:{PID}:7"
    assert mapping.doc_key_of_item(f"issue:{PID}:12") == f"issue:{PID}:12"
    assert mapping.doc_key_of_item(f"mm:{PID}:p:mr7") is None


def test_item_keys_of_doc():
    assert mapping.item_keys_of_doc(THREAD) == ([f"comment:{PID}:7:d1"], [])
    assert mapping.item_keys_of_doc(MR7) == ([f"merge:{PID}:7"], [f"review:{PID}:7:"])
    assert mapping.item_keys_of_doc({**THREAD, "mr_iid": None, "issue_iid": 12}) == ([f"issue_comment:{PID}:12:d1"], [])
    assert mapping.item_keys_of_doc({"kind": "mm", "project_id": PID}) == ([], [])


def test_gitlab_url():
    assert mapping.gitlab_url(LAB, THREAD, 3112341) == f"{LAB}/-/merge_requests/7#note_3112341"
    assert mapping.gitlab_url(LAB, {**MR7, "url": "u/7"}) == "u/7"
    assert mapping.gitlab_url(LAB, {"kind": "issue", "issue_iid": 12, "mr_iid": None}) == f"{LAB}/-/issues/12"


def test_snippet_escapes_when_no_highlight():
    assert mapping.snippet_html(None, "body", "a <b> & c") == "a &lt;b&gt; &amp; c"
    assert mapping.snippet_html({"body": ["<mark>응답</mark>"]}, "body", "x") == "<mark>응답</mark>"


def test_fill_days_zero_fills():
    d1, d2 = date(2026, 12, 16), date(2026, 12, 17)
    rows = [{"day": d2, "kind": "all", "opened": 3, "resolved": 1, "dismissed": 0, "gaps": 1,
             "median_resolve_minutes": None, "activity": {"commit": 2}},
            {"day": d2, "kind": "review", "opened": 2, "resolved": 1, "dismissed": 0, "gaps": 0,
             "median_resolve_minutes": 120.0, "activity": {}}]
    out = mapping.fill_days(rows, [d1, d2], ("review", "issue"))
    assert out[0] == {"day": "2026-12-16", "computed": False, "opened": 0, "resolved": 0, "dismissed": 0, "gaps": 0,
                      "activity": {}, "by_kind": {k: {"opened": 0, "resolved": 0, "dismissed": 0, "gaps": 0,
                                                      "median_resolve_minutes": None} for k in ("review", "issue")}}
    assert out[1]["computed"] and out[1]["opened"] == 3 and out[1]["activity"] == {"commit": 2}
    assert out[1]["by_kind"]["review"]["median_resolve_minutes"] == 120.0


# ---------- 검색 ----------

def test_search_maps_docs_to_items(project, sunghyun, eunah, auth_client, monkeypatch):
    c = item(project, sunghyun, f"comment:{PID}:7:d1", "comment", eunah)
    r = item(project, eunah, f"review:{PID}:7:{sunghyun.id}", "review", sunghyun, mr=7)
    item(project, eunah, f"issue:{PID}:3", "issue", sunghyun)  # 안 걸림
    seen = {}

    def fake(body):
        seen.update(body)
        return {"hits": {"total": {"value": 2}, "hits": [
            hit(THREAD, 3.0, {"body": ["<mark>응답</mark>에 &lt;due_at&gt;이 없어요"]}), hit(MR7, 1.0)]}}

    monkeypatch.setattr(es, "search", fake)
    res = auth_client.get("/api/search", {"q": "  응답  "})
    assert res.status_code == 200
    body = res.json()
    assert body["query"] == "응답" and [x["item_id"] for x in body["results"]] == [c.id, r.id]
    assert body["results"][0]["snippet_html"] == "<mark>응답</mark>에 &lt;due_at&gt;이 없어요"
    assert body["results"][1]["title_html"] == "감지 API"
    assert seen["query"]["bool"]["filter"] == [{"term": {"project_id": PID}}]

    res = auth_client.get("/api/search", {"q": "응답", "group": "review"})
    assert [x["item_id"] for x in res.json()["results"]] == [r.id]


def test_search_errors(project, auth_client, monkeypatch):
    assert auth_client.get("/api/search", {"q": "   "}).status_code == 400
    assert auth_client.get("/api/search", {"q": "가" * 101}).status_code == 400
    assert auth_client.get("/api/search", {"q": "a", "group": "x"}).status_code == 400

    def down(body):
        raise es.SearchUnavailable()

    monkeypatch.setattr(es, "search", down)
    res = auth_client.get("/api/search", {"q": "응답"})
    assert res.status_code == 503 and res.json()["error"]["code"] == "search_unavailable"


def test_search_requires_login(client):
    assert client.get("/api/search", {"q": "a"}).status_code == 401


# ---------- 비슷한 이전 논의 ----------

@pytest.fixture
def recs(monkeypatch):
    docs = {1: {"id": 1, **THREAD, "state": "open", "url": None, "note_count": 1, "prefix": "question",
                "keywords": ["응답"], "created_at": NOW, "author_member_id": 2},
            9: {"id": 9, "doc_key": f"thread:{PID}:old", "project_id": PID, "kind": "thread", "mr_iid": 3,
                "issue_iid": None, "discussion_id": "old", "title": "예전 응답 질문", "state": "resolved", "url": None,
                "note_count": 3, "prefix": "question", "keywords": ["응답"], "created_at": NOW - timedelta(days=5),
                "author_member_id": 1}}
    monkeypatch.setattr(queries, "doc_by_key", lambda k: docs[1] if k == THREAD["doc_key"] else None)
    monkeypatch.setattr(queries, "recs_for", lambda i: [{"rank": 1, "rec_doc_id": 9, "score": 0.81234,
                                                        "reasons": ["같은 키워드 응답"]}] if i == 1 else [])
    monkeypatch.setattr(queries, "docs_by_ids", lambda ids: {i: docs[i] for i in ids})
    monkeypatch.setattr(queries, "first_note_id", lambda d: 555 if d == "old" else None)
    monkeypatch.setattr(queries, "doc_text", lambda i: "응답 형식이 어떻게 되나요")

    def no_es(body, timeout=5):
        raise es.SearchUnavailable()

    monkeypatch.setattr(es, "search", no_es)  # 기본: 검색 서버 없음 -> 배치 추천만
    docs[8] = {**docs[9], "id": 8, "doc_key": f"thread:{PID}:kw", "discussion_id": "kw", "mr_iid": 4,
               "title": "응답 형식 문서"}
    return docs


def test_similar_found_by_both_comes_first(project, sunghyun, eunah, recs, auth_client, monkeypatch):
    """키워드·배치가 둘 다 찾은 문서(9)가 먼저, 키워드만 찾은 문서(8)는 뒤에. 같은 MR·이슈와 자기 자신은 ES에서 뺀다."""
    seen = {}

    def es_hits(body, timeout=5):
        seen["body"] = body
        return {"hits": {"hits": [{"_score": 3.2, "_source": {"doc_id": 8}}, {"_score": 2.0, "_source": {"doc_id": 9}}]}}

    monkeypatch.setattr(es, "search", es_hits)
    asked = item(project, eunah, f"comment:{PID}:7:d1", "comment", sunghyun)
    body = auth_client.get(f"/api/items/{asked.id}/similar").json()
    assert [(x["rank"], x["doc"]["title"]) for x in body["similar"]] == [(1, "예전 응답 질문"), (2, "응답 형식 문서")]
    # 9는 키워드·배치 둘 다라 한 줄, 배치 이유가 앞
    assert body["similar"][0]["reasons"] == ["같은 키워드 응답", "같은 단어가 많아요"]
    q = seen["body"]["query"]["bool"]
    assert q["filter"] == [{"term": {"project_id": PID}}] and {"term": {"doc_id": 1}} in q["must_not"]


def test_merge_recs_order():
    """둘 다(배치 순위 순) → 키워드만 → 배치만."""
    from insights.views import merge_recs
    quick = [{"rec_doc_id": d, "score": s, "reasons": ["같은 단어가 많아요"]} for d, s in [(3, 9), (5, 4), (6, 2)]]
    batch = [{"rec_doc_id": 7, "score": 0.9, "reasons": ["내용이 비슷해요"]}, {"rec_doc_id": 6, "score": 0.8, "reasons": ["같은 키워드 a"]},
             {"rec_doc_id": 5, "score": 0.7, "reasons": ["내용이 비슷해요"]}]
    assert [(r["rank"], r["rec_doc_id"]) for r in merge_recs(quick, batch)] == [(1, 6), (2, 5), (3, 3), (4, 7)]
    assert merge_recs(quick, batch)[0]["reasons"] == ["같은 키워드 a", "같은 단어가 많아요"]
    assert [r["rec_doc_id"] for r in merge_recs(quick, [])] == [3, 5, 6]


def test_similar_for_asker_offers_reply(project, sunghyun, eunah, recs, auth_client):
    asked = item(project, eunah, f"comment:{PID}:7:d1", "comment", sunghyun)  # 은아가 질문 -> 성현 차례
    old = item(project, sunghyun, f"comment:{PID}:3:old", "comment", eunah, status="resolved")
    body = auth_client.get(f"/api/items/{asked.id}/similar").json()  # 은아로 로그인
    assert body["computed"] and body["can_self_resolve"]
    s = body["similar"][0]
    assert s["doc"]["url"] == f"{LAB}/-/merge_requests/3#note_555" and s["item_id"] == old.id
    assert s["resolve_reply"] == f"해결했어요 (참고: {LAB}/-/merge_requests/3#note_555)" and s["score"] == 0.812


def test_similar_not_asker_no_reply(project, sunghyun, eunah, recs, auth_client):
    asked = item(project, sunghyun, f"comment:{PID}:7:d1", "comment", eunah)  # 성현이 질문, 은아가 봄
    body = auth_client.get(f"/api/items/{asked.id}/similar").json()
    assert not body["can_self_resolve"] and body["similar"][0]["resolve_reply"] is None


def test_similar_no_doc_and_404(project, sunghyun, eunah, recs, auth_client):
    i = item(project, sunghyun, f"issue:{PID}:99", "issue", eunah)
    assert auth_client.get(f"/api/items/{i.id}/similar").json() == {
        "doc_key": f"issue:{PID}:99", "computed": False, "can_self_resolve": False, "similar": []}
    assert auth_client.get("/api/items/999999/similar").status_code == 404


# ---------- 집계 · 상태 ----------

def test_daily_stats_range_and_validation(project, auth_client, monkeypatch):
    got = {}
    monkeypatch.setattr(queries, "daily_rows", lambda s, e, p: got.update(s=s, e=e, p=p) or [])
    body = auth_client.get("/api/stats/daily", {"days": "3"}).json()
    assert len(body["days"]) == 3 and (got["e"] - got["s"]).days == 2 and got["p"] == PID
    assert all(not d["computed"] for d in body["days"])
    assert auth_client.get("/api/stats/daily", {"days": "0"}).status_code == 400
    assert auth_client.get("/api/stats/daily", {"days": "x"}).status_code == 400


def test_file_trends_empty_and_rows(project, auth_client, monkeypatch):
    monkeypatch.setattr(queries, "file_rows", lambda limit, p: (None, []))
    assert auth_client.get("/api/stats/files").json() == {"end_day": None, "files": []}
    monkeypatch.setattr(queries, "file_rows", lambda limit, p: (date(2026, 12, 17), [{"path": "a.py"}][:limit]))
    assert auth_client.get("/api/stats/files", {"limit": "1"}).json()["end_day"] == "2026-12-17"


def test_pipeline_status(project, auth_client, monkeypatch):
    seen = {}
    monkeypatch.setattr(queries, "status_numbers", lambda pid: seen.setdefault("pid", pid) and {
        "events": 231, "latest_webhook_at": NOW, "latest_backfill_at": None, "docs": 47, "docs_updated_at": NOW,
        "embedding_missing": 0, "keywords_missing": 0, "recommended_docs": 40,
        "runs": {"hdfs_load": {"stage": "hdfs_load", "target_day": date(2026, 12, 17), "source_count": 6,
                               "written_count": 6, "ok": True, "message": "", "finished_at": NOW,
                               "project_id": PID}}})
    monkeypatch.setattr(es, "count", lambda pid=None: seen.setdefault("es_pid", pid) and 47)
    body = auth_client.get("/api/pipeline/status").json()
    assert [s["key"] for s in body["stages"]] == ["events", "docs", "search", "recommend", "hdfs"]
    assert body["search_matches_docs"] is True and body["stages"][4]["count"] == 6
    assert seen == {"pid": PID, "es_pid": PID}  # 12/20: 고른 프로젝트 것만
    monkeypatch.setattr(es, "count", lambda pid=None: None)
    assert auth_client.get("/api/pipeline/status").json()["search_matches_docs"] is None


# ---------- MR 메시지 작성용 검색 함수 ----------

def test_search_mrs_query_and_mapping(settings, monkeypatch):
    settings.GITLAB_PROJECT_ID = PID
    seen = {}

    def fake(body, timeout):
        seen.update(body=body, timeout=timeout)
        return {"hits": {"hits": [{"_score": 4.2, "_source": {
            "mr_iid": 21, "title": "로그인 API", "body": "로그인 API\n\n응답 형식을 정리했어요", "url": "u/21",
            "source_branch": "feature/20-login", "merged_at": "2026-12-15T01:00:00Z", "files": ["a.py", "b.py"],
            "linked_issue_iid": 20}, "highlight": {"body": ["<mark>응답</mark> 형식을 정리"]}}]}}

    monkeypatch.setattr(es, "search", fake)
    got = search.search_mrs("응답 형식", exclude_branch="feature/31-x", files=["b.py", "c.py"])
    q = seen["body"]["query"]["bool"]
    assert seen["timeout"] == 2 and seen["body"]["size"] == 3
    assert {"term": {"state": "merged"}} in q["filter"] and {"term": {"kind": "mr"}} in q["filter"]
    assert q["must_not"] == [{"term": {"source_branch": "feature/31-x"}}]
    assert q["should"] == [{"terms": {"files": ["b.py", "c.py"], "boost": 2.0}}]
    assert got == [{"iid": 21, "title": "로그인 API", "description": "응답 형식을 정리했어요", "url": "u/21", "score": 4.2,
                    "highlight": "<mark>응답</mark> 형식을 정리", "source_branch": "feature/20-login",
                    "merged_at": "2026-12-15T01:00:00Z", "linked_issue_iid": 20, "files": ["a.py", "b.py"],
                    "shared_files": ["b.py"]}]


def test_search_mrs_files_only_and_empty(monkeypatch):
    seen = {}
    monkeypatch.setattr(es, "search", lambda body, timeout: seen.update(body=body) or {"hits": {"hits": []}})
    assert search.search_mrs("", files=["a.py"]) == []
    assert seen["body"]["query"]["bool"]["minimum_should_match"] == 1 and seen["body"]["query"]["bool"]["must"] == []
    assert search.search_mrs("   ") == []  # 검색어도 파일도 없으면 부르지 않는다


def test_search_mrs_raises_when_es_down(monkeypatch):
    def down(body, timeout):
        raise es.SearchUnavailable()

    monkeypatch.setattr(es, "search", down)
    with pytest.raises(es.SearchUnavailable):
        search.search_mrs("응답")


# ---------- 기간별 비교 (F1312) ----------

def stat(day, kind, opened=0, resolved=0, gaps=0, activity=None):
    return {"day": day, "kind": kind, "opened": opened, "resolved": resolved, "dismissed": 0, "gaps": gaps,
            "median_resolve_minutes": None, "activity": activity or {}}


def test_period_helpers():
    days = mapping.fill_days([stat(date(2026, 12, 16), "all", 3, 2, 1, {"push": 4, "note_created": 6})],
                             [date(2026, 12, 15), date(2026, 12, 16)], ("review",))
    t = mapping.period_totals(days)
    assert t == {"opened": 3, "resolved": 2, "dismissed": 0, "gaps": 1, "activity": 10}
    ch = mapping.change_of(t, {"opened": 0, "resolved": 4, "dismissed": 0, "gaps": 1, "activity": 5})
    assert ch["opened"] == {"current": 3, "previous": 0, "diff": 3, "rate": None}  # 0으로 나누지 않는다
    assert ch["resolved"]["rate"] == -50.0 and ch["activity"]["rate"] == 100.0
    # 대조: 16일은 맞고, 15일은 원본 2건이 있는데 집계가 안 됐다 -> 다시 집계할 날짜
    chk = mapping.reconcile(days, {date(2026, 12, 15): 2, date(2026, 12, 16): 10})
    assert chk == {"ok": False, "aggregated": 10, "source": 12,
                   "mismatch_days": [{"day": "2026-12-15", "computed": False, "aggregated": 0, "source": 2}]}
    assert mapping.reconcile(days, {date(2026, 12, 16): 10})["ok"]


def test_compare_two_periods(project, auth_client, monkeypatch):
    end = timezone.localdate(timezone=__import__("zoneinfo").ZoneInfo("Asia/Seoul")) - timedelta(days=1)
    got = {}
    rows = [stat(end, "all", 4, 3, 1, {"push": 5}), stat(end - timedelta(days=3), "all", 2, 2, 0, {"push": 2})]
    monkeypatch.setattr(queries, "daily_rows", lambda s, e, p: got.update(s=s, e=e) or rows)
    monkeypatch.setattr(queries, "events_per_day", lambda s, e, p: {end: 5, end - timedelta(days=3): 2})
    body = auth_client.get("/api/stats/compare", {"days": "3"}).json()
    assert (got["e"] - got["s"]).days == 5  # 지난 3일 + 이번 3일을 한 번에 읽는다
    assert body["current"]["end"] == end.isoformat() and len(body["current"]["daily"]) == 3
    assert body["previous"]["end"] == (end - timedelta(days=3)).isoformat()
    assert body["current"]["totals"]["opened"] == 4 and body["previous"]["totals"]["opened"] == 2
    assert body["change"]["opened"] == {"current": 4, "previous": 2, "diff": 2, "rate": 100.0}
    assert body["current"]["check"]["ok"] and body["previous"]["check"]["ok"]
    assert body["current"]["computed_days"] == 1
    assert auth_client.get("/api/stats/compare", {"days": "16"}).status_code == 400


# ---------- 검색 자동완성 (F1314) ----------

def test_suggest_view(project, auth_client, monkeypatch):
    seen = {}
    monkeypatch.setattr(es, "suggest", lambda q, pid: seen.update(q=q, pid=pid) or ["로그인 폼 화면", "로그인"])
    assert auth_client.get("/api/search/suggest", {"q": " 로그 "}).json() == {
        "query": "로그", "suggestions": ["로그인 폼 화면", "로그인"]}
    assert seen["pid"] == project.id  # 고른 프로젝트 문서에서만
    assert auth_client.get("/api/search/suggest", {"q": "  "}).status_code == 400
    assert auth_client.get("/api/search/suggest", {"q": "가" * 51}).status_code == 400

    def down(q, pid):
        raise es.SearchUnavailable()

    monkeypatch.setattr(es, "suggest", down)
    assert auth_client.get("/api/search/suggest", {"q": "로그"}).status_code == 503


def test_es_suggest_parses_options_and_missing_field(monkeypatch):
    import io
    import urllib.error
    sent = {}
    monkeypatch.setattr(es, "_call", lambda m, p, b, timeout: sent.update(b=b) or {"suggest": {"s": [{"options": [{"text": "정체"}, {"text": "정체 카드"}]}]}})
    assert es.suggest("공", 7) == ["정체", "정체 카드"]
    assert sent["b"]["suggest"]["s"]["completion"]["contexts"] == {"project": ["7"]}

    def bad(m, p, b, timeout):
        raise urllib.error.HTTPError("u", 400, "no field", {}, io.BytesIO(b""))

    monkeypatch.setattr(es, "_call", bad)
    assert es.suggest("공", 7) == []  # 자동완성 칸이 아직 없으면(다음 색인 전) 빈 목록


def test_latest_received_counts_events_without_via_key(project):
    """웹훅 이벤트는 data에 via 키가 없다. 이런 행이 웹훅 시각에서 빠지면 안 된다 (12/19 버그)."""
    import uuid
    from items.models import Event

    def ev(key, data, at):
        Event.objects.create(event_id=uuid.uuid4(), dedup_key=key, schema_version=1, source="gitlab",
                             event_type="note_created", project=project, data=data, occurred_at=at, received_at=at)

    ev("w1", {"body": "웹훅"}, NOW - timedelta(minutes=5))
    ev("b1", {"via": "backfill"}, NOW - timedelta(minutes=1))
    webhook, backfill = queries.latest_received(Event.objects.all())
    assert webhook == NOW - timedelta(minutes=5) and backfill == NOW - timedelta(minutes=1)


def test_search_query_matches_words_across_title_and_body():
    from insights import mapping
    mm = mapping.search_query("로그인 버그", 7)["query"]["bool"]["must"][0]["multi_match"]
    assert mm["type"] == "cross_fields" and mm["operator"] == "and"
