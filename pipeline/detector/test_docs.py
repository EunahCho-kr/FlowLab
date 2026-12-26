"""pytest pipeline/detector -q   (DB·ES·GMS 없이 순수 함수만)"""

from datetime import datetime, timedelta, timezone

import docs

P = 1515083
T0 = datetime(2026, 12, 18, 1, 0, tzinfo=timezone.utc)
DISC = "e3a2de8c" + "0" * 32


def row(et, minutes, data, actor=None, **cols):
    return {"event_type": et, "project_id": P, "occurred_at": T0 + timedelta(minutes=minutes),
            "received_at": T0 + timedelta(minutes=minutes, seconds=3), "actor_member_id": actor,
            "data": data, "post_id": cols.get("post_id"), "mr_iid": cols.get("mr_iid"), "issue_iid": None}


def note(minutes, body, actor, **kw):
    return row("note_created", minutes, {"noteable_type": "MergeRequest", "noteable_iid": 7, "discussion_id": DISC,
                                          "system": False, "body": body, "prefix": kw.get("prefix"),
                                          "resolved_mark": "해결했어요" in body}, actor)


THREAD = [
    note(0, "\\[질문\\] `due_at`은 /api/items 응답에 왜 없어요?\n두 번째 줄", 2, prefix="question"),
    note(30, "응답 필드 정리 중이에요", 1),
]


# ---------- 문서 키 ----------

def test_doc_key_of():
    assert docs.doc_key_of({"event_type": "note_created", "project_id": P,
                            "data": {"noteable_type": "MergeRequest", "discussion_id": DISC}}) == f"thread:{P}:{DISC}"
    assert docs.doc_key_of({"event_type": "note_created", "project_id": P,
                            "data": {"noteable_type": "MergeRequest", "discussion_id": DISC, "system": True}}) is None
    assert docs.doc_key_of({"event_type": "note_created", "project_id": P,
                            "data": {"noteable_type": "Commit", "discussion_id": DISC}}) is None
    assert docs.doc_key_of({"event_type": "mr_approved", "project_id": P, "data": {"iid": 7}}) == f"mr:{P}:7"
    assert docs.doc_key_of({"event_type": "issue_changed", "project_id": P, "data": {"iid": 12}}) == f"issue:{P}:12"
    assert docs.doc_key_of({"event_type": "mm_message", "project_id": P, "refs": {"post_id": "abc"}}) == "mm:abc"
    assert docs.doc_key_of({"event_type": "mm_message", "project_id": P, "post_id": "abc", "data": {}}) == "mm:abc"
    for et in ("push", "commit", "tick"):
        assert docs.doc_key_of({"event_type": et, "project_id": P, "data": {}}) is None


# ---------- 문서 만들기 ----------

def test_thread_doc():
    d = docs.build_doc(f"thread:{P}:{DISC}", THREAD)
    assert d["kind"] == "thread" and d["mr_iid"] == 7 and d["issue_iid"] is None
    assert d["title"] == "`due_at`은 /api/items 응답에 왜 없어요?"  # 머리말(이스케이프 포함)은 제목에서 뺀다
    assert d["note_count"] == 2 and d["state"] == "open" and d["prefix"] == "question"
    assert d["author_member_id"] == 2 and d["created_at"] == T0
    assert "응답 필드 정리 중이에요" in d["body"]


def test_thread_resolved_by_reply_changes_hash():
    before = docs.build_doc(f"thread:{P}:{DISC}", THREAD)
    after = docs.build_doc(f"thread:{P}:{DISC}", THREAD + [note(60, "고쳤어요. 해결했어요", 1)])
    assert after["state"] == "resolved" and after["note_count"] == 3
    assert after["content_hash"] != before["content_hash"] and after["text_hash"] != before["text_hash"]


def test_same_rows_same_hash_any_order():
    """같은 이벤트가 다시 와도(순서가 섞여도) 결과가 같다 -> 갱신 안 함"""
    a = docs.build_doc(f"thread:{P}:{DISC}", THREAD)
    b = docs.build_doc(f"thread:{P}:{DISC}", list(reversed(THREAD)))
    assert a == b


def test_state_only_change_keeps_text_hash():
    """MR 상태만 바뀌면 content_hash는 바뀌고 text_hash는 그대로 -> 임베딩을 다시 안 만든다"""
    mr = {"iid": 7, "title": "감지 API", "description": "판정 규칙 v2.1 반영", "author_member_id": 1, "url": "u/7"}
    opened = docs.build_doc(f"mr:{P}:7", [row("mr_opened", 0, {**mr, "state": "opened"}, 1)])
    merged = docs.build_doc(f"mr:{P}:7", [row("mr_opened", 0, {**mr, "state": "opened"}, 1),
                                          row("mr_merged", 90, {**mr, "state": "merged"}, 2)])
    assert merged["state"] == "merged" and merged["created_at"] == T0
    assert merged["body"] == "감지 API\n\n판정 규칙 v2.1 반영"
    assert merged["text_hash"] == opened["text_hash"] and merged["content_hash"] != opened["content_hash"]


def test_issue_and_mm_docs():
    i = docs.build_doc(f"issue:{P}:12", [row("issue_changed", 0, {"iid": 12, "title": "로그인", "state": "opened",
                                                                 "author_member_id": 1, "url": "u/12"}, 1)])
    assert i["issue_iid"] == 12 and i["body"] == "로그인" and i["state"] == "opened"
    m = docs.build_doc("mm:abc", [row("mm_message", 0, {"text": "\n!7 반영했어요\n다음 줄"}, 2, post_id="abc")])
    assert m["kind"] == "mm" and m["post_id"] == "abc" and m["title"] == "!7 반영했어요"


def test_no_rows_no_doc():
    assert docs.build_doc(f"mr:{P}:9", []) is None


def test_long_title_cut():
    d = docs.build_doc("mm:x", [row("mm_message", 0, {"text": "가" * 200}, 1, post_id="x")])
    assert len(d["title"]) == docs.TITLE_MAX and d["title"].endswith("…")


# ---------- 키워드 ----------

def test_code_keywords():
    text = "`due_at`은 /api/items/{id} 응답에 없어요. backend/items/views.py 와 docs/openapi.json 확인"
    assert docs.code_keywords(text) == ["/api/items/{id}", "backend/items/views.py", "docs/openapi.json", "due_at"]


def test_nouns_from_analyze():
    resp = {"detail": {"tokenizer": {"name": "nori_tokenizer", "tokens": [
        {"token": "응답", "leftPOS": "NNG(General Noun)"},
        {"token": "에", "leftPOS": "J(Ending Particle)"},
        {"token": "응답", "leftPOS": "NNG(General Noun)"},
        {"token": "필드", "leftPOS": "NNG(General Noun)"},
        {"token": "왜", "leftPOS": "MAG(General Adverb)"},
        {"token": "수", "leftPOS": "NNB(Dependent Noun)"},
        {"token": "은아", "leftPOS": "NNP(Proper Noun)"},
    ]}}}
    assert docs.nouns_from_analyze(resp) == ["응답", "필드", "은아"]  # 많이 나온 순, 조사·부사·한 글자 제외


def test_merge_keywords_dedup_and_cap():
    assert docs.merge_keywords(["a", "b"], ["b", "c"]) == ["a", "b", "c"]
    assert len(docs.merge_keywords([str(i) for i in range(20)], [])) == docs.KEYWORDS_MAX


def test_enricher_without_services():
    """ES·GMS가 없으면 코드 키워드만, 임베딩은 None (문서는 그래도 저장된다)"""
    e = docs.Enricher(es_url="", gms_key="")
    assert e.keywords("settings.py 확인") == ["settings.py"]
    assert e.embedding("본문") is None


def test_vector_literal():
    assert docs.vector_literal([0.5, -1.0]) == "[0.5000000,-1.0000000]"
    assert docs.vector_literal(None) is None


def test_mr_title_falls_back_to_older_event():
    """12/14 전 이벤트에는 제목이 없다. 최근 이벤트에 없으면 제목이 있는 가장 최근 이벤트를 쓴다"""
    rows = [row("mr_opened", 0, {"iid": 7, "title": "감지 API", "description": "설명", "state": "opened"}, 1),
            row("mr_merged", 90, {"iid": 7, "state": "merged"}, 2)]
    d = docs.build_doc(f"mr:{P}:7", rows)
    assert d["title"] == "감지 API" and d["body"] == "감지 API\n\n설명" and d["state"] == "merged"


def test_meaningful():
    assert not docs.meaningful("", "")
    assert not docs.meaningful("오", "")
    assert docs.meaningful("MR !7 감지 API", "")


def test_mr_meta_branch_merge_issue_files():
    mr = {"iid": 7, "title": "감지 API", "source_branch": "feature/12-gap-api", "target_branch": "develop"}
    rows = [row("mr_opened", 0, {**mr, "state": "opened"}, 1),
            row("mr_merged", 90, {**mr, "state": "merged"}, 2)]
    d = docs.build_doc(f"mr:{P}:7", rows, files=["b.py", "a.py"])
    assert d["meta"] == {"source_branch": "feature/12-gap-api", "target_branch": "develop",
                         "merged_at": (T0 + timedelta(minutes=90)).isoformat(), "linked_issue_iid": 12,
                         "files": ["a.py", "b.py"]}
    # 파일이 늘면 내용 해시가 바뀐다 (검색 색인이 다시 읽는다), 본문은 그대로라 임베딩은 다시 안 만든다
    d2 = docs.build_doc(f"mr:{P}:7", rows, files=["a.py", "b.py", "c.py"])
    assert d2["content_hash"] != d["content_hash"] and d2["text_hash"] == d["text_hash"]


def test_non_mr_meta_empty():
    assert docs.build_doc(f"thread:{P}:{DISC}", THREAD)["meta"] == {}


def test_apply_edit_uses_latest_body():
    import docs as dm
    row = {"id": 1, "data": {"body": "처음"}, "edited_data": {"body": "고침"}}
    assert dm.apply_edit(row)["data"] == {"body": "고침"} and "edited_data" not in dm.apply_edit(row)
    assert dm.apply_edit({"id": 2, "data": {"body": "그대로"}, "edited_data": None})["data"] == {"body": "그대로"}
