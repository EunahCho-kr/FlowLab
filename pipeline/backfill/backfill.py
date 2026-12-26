"""백필: 웹훅이 아예 안 들어온 구간을 GitLab API로 메운다.

receiver 버퍼는 "receiver는 살아 있는데 Kafka가 죽은" 경우만 막는다. 노트북이 꺼져 있거나 터널이 끊기면
GitLab이 보낸 웹훅은 우리한테 오지도 않는다 (12/8 터널 주소가 죽어서 6건 놓침). 그 구간을 API로 다시 읽어서
웹훅과 같은 모양의 봉투로 raw.gitlab에 넣는다. 그 뒤로는 정규화 -> 감지 -> 저장을 기존 코드 그대로 탄다.

넣는 것
  0. push: Events API(action=pushed) + compare + 커밋 diff로 웹훅과 같은 Push Hook. dedup_key가 웹훅과 같다
     (push는 after SHA, 커밋은 SHA). 판정 시각은 push 시각(pushed_at)
대상 MR·이슈마다 이 순서로
  1. 코멘트: --since 이후에 달린 사람 코멘트 하나당 Note Hook 하나. note id가 웹훅과 같아서
     dedup_key(gitlab:note:{id})도 같다 -> 이미 받은 코멘트는 감지 단계에서 버려진다 (완전히 멱등)
  2. 지금 모습 한 장: MR은 리뷰어·승인·Draft·상태, 이슈는 담당자·상태. action="sync"인 MR/Issue Hook.
     중간 과정(지정됐다가 빠진 리뷰어)은 되살리지 않는다. 이미 끝난 일이라 알릴 게 없다.
     시각은 마지막으로 모습이 바뀐 때(머지·닫힘 시각, 아니면 updated_at과 시스템 노트 중 늦은 것).
     승인은 updated_at을 안 바꿔서(12/15 확인) 시스템 노트 "approved this merge request" 시각을 같이 본다.
  코멘트를 먼저 넣는 이유: 끊긴 동안 [질문] 코멘트 뒤에 머지됐으면, 웹훅 순서처럼 코멘트 항목이 먼저 열려야
  "코멘트는 머지돼도 안 닫힌다"(v2.1)가 지켜진다.

멱등: 코멘트는 note id, 모습은 (시각, 모습)으로 키를 만든다. 같은 구간을 몇 번 돌려도 결과가 같다.
한계: 끊긴 동안 열린 스레드에, 복구 뒤 웹훅으로 "해결했어요" 답글이 먼저 들어오고 백필을 나중에 돌리면
     그 답글은 이미 처리돼서(항목이 없을 때) 다시 안 들어온다 -> 그 항목은 안 닫힌다. 복구하자마자 돌린다.

프로젝트 여러 개 (v0.4): 활성 프로젝트마다 그 프로젝트의 API 토큰으로 돈다(projects.py). --project로 하나만.

실행: docker compose run --rm backfill --since 12h          (기본 48h, 최대 6일: 감지 dedup TTL 7일 안쪽)
     docker compose run --rm backfill --since 12h --dry-run   (Kafka에 안 넣고 무엇을 넣을지만 출력)
     docker compose run --rm backfill --since 12h --project 1515083   (그 프로젝트만)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

log = logging.getLogger("backfill")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

SCHEMA_VERSION = 1
TOPIC = "raw.gitlab"
MAX_WINDOW = timedelta(days=6)  # 감지 단계 dedup 상태 TTL이 7일. 그보다 오래된 걸 넣으면 중복을 못 거른다
BACKFILL_NS = uuid.UUID("0b8c6f0a-9a43-4b8e-8f2a-7d3e5c1b2a90")


# ---------- 시각 ----------

def parse_ts(s: str) -> datetime:
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_since(value: str, now: datetime) -> datetime:
    """'12h', '2d', '90m' 또는 ISO 시각."""
    m = re.fullmatch(r"(\d+)([mhd])", value.strip())
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return now - {"m": timedelta(minutes=n), "h": timedelta(hours=n), "d": timedelta(days=n)}[unit]
    return parse_ts(value)


# ---------- 봉투 (receiver.envelope와 같은 모양) ----------

def envelope(source_event: str, delivery_id: str, payload: dict, received_at: str) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "source": "gitlab",
        "source_event": source_event,
        "delivery_id": f"backfill:{uuid.uuid5(BACKFILL_NS, delivery_id)}",
        "received_at": received_at,
        "backfill": True,  # 정규화가 data.via="backfill"로 남긴다 (지연 측정에서 뺄 때 씀)
        "payload": payload,
    }


def _user(u: dict | None) -> dict:
    return {"username": (u or {}).get("username"), "id": (u or {}).get("id")}


def human_notes(discussions: list[dict], since: datetime) -> list[tuple[str, dict]]:
    """(discussion_id, note) 중 since 이후의 사람 코멘트, 작성 순."""
    out = [(d["id"], n) for d in discussions for n in d.get("notes") or []
           if not n.get("system") and parse_ts(n["created_at"]) >= since]
    return sorted(out, key=lambda x: (x[1]["created_at"], x[1]["id"]))


def last_system_change(discussions: list[dict]) -> datetime | None:
    """시스템 노트(리뷰 요청·승인·담당자 지정 등) 중 가장 늦은 시각."""
    ts = [parse_ts(n["created_at"]) for d in discussions for n in d.get("notes") or [] if n.get("system")]
    return max(ts) if ts else None


def note_envelope(project_id, noteable_type: str, parent: dict, disc_id: str, n: dict, received_at: str) -> dict:
    attrs = {
        "id": n["id"], "note": n.get("body") or "", "noteable_type": noteable_type,
        "created_at": n["created_at"], "updated_at": n.get("updated_at"),
        "discussion_id": disc_id, "type": n.get("type"), "system": bool(n.get("system")),
        "position": n.get("position"), "project_id": project_id,
    }
    payload = {"object_kind": "note", "event_type": "note", "user": _user(n.get("author")),
               "project": {"id": project_id}, "object_attributes": attrs}
    if noteable_type == "MergeRequest":
        payload["merge_request"] = {
            "iid": parent["iid"], "title": parent.get("title"), "source_branch": parent.get("source_branch"),
            "author_id": (parent.get("author") or {}).get("id"), "url": parent.get("web_url"),
            "state": parent.get("state")}
    else:
        payload["issue"] = {
            "iid": parent["iid"], "title": parent.get("title"), "state": parent.get("state"),
            "author_id": (parent.get("author") or {}).get("id"), "url": parent.get("web_url"),
            "assignee_ids": [a["id"] for a in parent.get("assignees") or []]}
    return envelope("Note Hook", f"note:{n['id']}", payload, received_at)


def mr_snapshot_at(mr: dict, discussions: list[dict]) -> datetime:
    if mr.get("state") == "merged" and mr.get("merged_at"):
        return parse_ts(mr["merged_at"])
    if mr.get("state") == "closed" and mr.get("closed_at"):
        return parse_ts(mr["closed_at"])
    sys_ts = last_system_change(discussions)
    upd = parse_ts(mr["updated_at"])
    return max(upd, sys_ts) if sys_ts else upd


def mr_envelope(project_id, mr: dict, approved_usernames: set[str], at: datetime, received_at: str) -> dict:
    state = mr.get("state")
    actor = (mr.get("merge_user") or mr.get("merged_by")) if state == "merged" else \
        mr.get("closed_by") if state == "closed" else None
    attrs = {
        "iid": mr["iid"], "action": "sync", "state": state, "title": mr.get("title"),
        "description": mr.get("description") or "",
        "url": mr.get("web_url"), "source_branch": mr.get("source_branch"),
        "target_branch": mr.get("target_branch"),
        "draft": bool(mr.get("draft", mr.get("work_in_progress", False))),
        "author_id": (mr.get("author") or {}).get("id"), "target_project_id": project_id,
        "updated_at": iso(at),
    }
    reviewers = [{"username": r["username"], "id": r.get("id"),
                  "state": "approved" if r["username"] in approved_usernames else "unreviewed"}
                 for r in mr.get("reviewers") or []]
    payload = {"object_kind": "merge_request", "event_type": "merge_request", "user": _user(actor),
               "project": {"id": project_id}, "object_attributes": attrs, "reviewers": reviewers}
    return envelope("Merge Request Hook", f"mr:{mr['iid']}:{iso(at)}", payload, received_at)


def issue_snapshot_at(issue: dict, discussions: list[dict]) -> datetime:
    if issue.get("state") == "closed" and issue.get("closed_at"):
        return parse_ts(issue["closed_at"])
    sys_ts = last_system_change(discussions)
    upd = parse_ts(issue["updated_at"])
    return max(upd, sys_ts) if sys_ts else upd


def issue_envelope(project_id, issue: dict, at: datetime, received_at: str) -> dict:
    state = issue.get("state")
    attrs = {
        "iid": issue["iid"], "action": "sync", "state": state, "title": issue.get("title"),
        "description": issue.get("description") or "",
        "url": issue.get("web_url"), "author_id": (issue.get("author") or {}).get("id"),
        "assignee_ids": [a["id"] for a in issue.get("assignees") or []],
        "milestone_id": (issue.get("milestone") or {}).get("id"), "project_id": project_id,
        "updated_at": iso(at),
    }
    payload = {"object_kind": "issue", "event_type": "issue",
               "user": _user(issue.get("closed_by") if state == "closed" else None),
               "project": {"id": project_id}, "object_attributes": attrs,
               "assignees": [{"username": a["username"], "id": a.get("id")} for a in issue.get("assignees") or []]}
    return envelope("Issue Hook", f"issue:{issue['iid']}:{iso(at)}", payload, received_at)


ZERO_SHA = "0" * 40
MAX_PUSH_COMMITS = 20  # 웹훅도 최근 20개 커밋만 싣는다. 같게 맞춘다


def diff_files(diffs: list[dict]) -> dict:
    """커밋 diff API -> 웹훅 commits[].added/modified/removed. 이름 바꾸기는 웹훅처럼 옛 경로 removed + 새 경로 added."""
    added, modified, removed = [], [], []
    for d in diffs:
        if d.get("new_file"):
            added.append(d["new_path"])
        elif d.get("deleted_file"):
            removed.append(d["old_path"])
        elif d.get("renamed_file"):
            removed.append(d["old_path"])
            added.append(d["new_path"])
        else:
            modified.append(d["new_path"])
    return {"added": added, "modified": modified, "removed": removed}


def push_envelope(project_id, ev: dict, commits: list[dict], received_at: str) -> dict:
    """ev = Events API의 pushed 이벤트, commits = [{id, message, created_at, author_name, author_email, files}] 오래된 순."""
    pd = ev["push_data"]
    payload = {
        "object_kind": "push", "event_name": "push",
        "ref": f"refs/heads/{pd['ref']}",
        "before": pd.get("commit_from") or ZERO_SHA, "after": pd["commit_to"],
        "user_username": (ev.get("author") or {}).get("username"),
        "project_id": project_id, "project": {"id": project_id},
        "total_commits_count": pd.get("commit_count", len(commits)),
        "pushed_at": ev["created_at"],  # 백필에만 있는 칸. 정규화가 판정 시각으로 쓴다
        "commits": [{"id": c["id"], "message": c.get("message") or "", "timestamp": c.get("created_at"),
                     "author": {"name": c.get("author_name"), "email": c.get("author_email")}, **c["files"]}
                    for c in commits[-MAX_PUSH_COMMITS:]],
    }
    return envelope("Push Hook", f"push:{pd['ref']}:{pd['commit_to']}", payload, received_at)


def push_envelopes(api, project_id, since: datetime, received_at: str) -> list[dict]:
    """since 이후의 브랜치 push. 브랜치 삭제·태그는 웹훅 정규화처럼 뺀다."""
    out = []
    events = [e for e in api.push_events(after=(since - timedelta(days=1)).strftime("%Y-%m-%d"))
              if parse_ts(e["created_at"]) >= since and (e.get("push_data") or {}).get("ref_type") == "branch"
              and (e["push_data"].get("commit_to") or ZERO_SHA) != ZERO_SHA]
    for ev in sorted(events, key=lambda e: e["created_at"]):
        pd = ev["push_data"]
        if pd.get("commit_from"):
            commits = api.compare(pd["commit_from"], pd["commit_to"])
        else:
            # 새 브랜치: push 때 새로 올라온 커밋 수(commit_count)만큼 commit_to에서 거슬러 올라간다.
            # 지금의 기본 브랜치와 비교하면 이미 머지된 브랜치는 0개가 된다 (12/18 dry-run에서 발견)
            n = min(int(pd.get("commit_count") or 1), MAX_PUSH_COMMITS)
            commits = api.commits(pd["commit_to"], n) if n else []
        commits = sorted(commits, key=lambda c: c.get("created_at") or "")
        full = [{**c, "files": diff_files(api.commit_diff(c["id"]))} for c in commits[-MAX_PUSH_COMMITS:]]
        out.append(push_envelope(project_id, ev, full, received_at))
    return out


# ---------- 계획 (API 응답 -> 넣을 봉투들). 순수 함수라 테스트는 가짜 API로 ----------

def plan(api, project_id, since: datetime, now: datetime) -> list[dict]:
    received_at = iso(now)
    out: list[dict] = push_envelopes(api, project_id, since, received_at)

    # 열린 MR 전부 + since 이후 바뀐 MR (머지·닫힘 포함). 승인은 updated_at을 안 바꿔서 열린 MR은 다 본다
    mrs = {m["iid"]: m for m in api.merge_requests(state="opened")}
    mrs.update({m["iid"]: m for m in api.merge_requests(updated_after=iso(since))})
    for iid in sorted(mrs):
        mr = mrs[iid]
        discussions = api.mr_discussions(iid)
        out += [note_envelope(project_id, "MergeRequest", mr, d, n, received_at)
                for d, n in human_notes(discussions, since)]
        at = mr_snapshot_at(mr, discussions)
        if at >= since:  # 구간 안에서 모습이 안 바뀐 MR은 건드리지 않는다 (오래된 MR에 갑자기 알림이 가지 않게)
            approved = {a["user"]["username"] for a in (api.mr_approvals(iid).get("approved_by") or [])}
            out.append(mr_envelope(project_id, mr, approved, at, received_at))

    issues = {i["iid"]: i for i in api.issues(state="opened")}
    issues.update({i["iid"]: i for i in api.issues(updated_after=iso(since))})
    for iid in sorted(issues):
        issue = issues[iid]
        discussions = api.issue_discussions(iid)
        out += [note_envelope(project_id, "Issue", issue, d, n, received_at)
                for d, n in human_notes(discussions, since)]
        at = issue_snapshot_at(issue, discussions)
        if at >= since:
            out.append(issue_envelope(project_id, issue, at, received_at))
    return out


# ---------- GitLab API ----------

class GitLabAPI:
    def __init__(self, base_url: str, token: str, project: str | int):
        import requests  # 테스트에서는 안 쓰므로 여기서
        self.http = requests.Session()
        self.http.headers["PRIVATE-TOKEN"] = token
        self.base = f"{base_url.rstrip('/')}/api/v4/projects/{quote(str(project), safe='')}"

    def _get(self, path: str, **params) -> list | dict:
        """X-Next-Page를 따라가며 목록을 다 모은다. 목록이 아니면 그대로."""
        params = {"per_page": 100, **params}
        out, page = [], 1
        while True:
            r = self.http.get(self.base + path, params={**params, "page": page}, timeout=20)
            r.raise_for_status()
            body = r.json()
            if not isinstance(body, list):
                return body
            out += body
            nxt = r.headers.get("X-Next-Page")
            if not nxt:
                return out
            page = int(nxt)

    def merge_requests(self, **params):
        return self._get("/merge_requests", **({"state": "all"} | params))

    def mr_discussions(self, iid):
        return self._get(f"/merge_requests/{iid}/discussions")

    def mr_approvals(self, iid):
        return self._get(f"/merge_requests/{iid}/approvals")

    def issues(self, **params):
        return self._get("/issues", **({"state": "all"} | params))

    def issue_discussions(self, iid):
        return self._get(f"/issues/{iid}/discussions")

    def push_events(self, after: str):
        return self._get("/events", action="pushed", after=after, sort="asc")

    def compare(self, frm: str, to: str) -> list[dict]:
        return self._get("/repository/compare", **{"from": frm, "to": to}).get("commits") or []

    def commit_diff(self, sha: str) -> list[dict]:
        return self._get(f"/repository/commits/{sha}/diff")

    def commits(self, ref: str, n: int) -> list[dict]:
        """ref에서 거슬러 올라간 최근 커밋 n개 (한 페이지만)."""
        r = self.http.get(self.base + "/repository/commits", params={"ref_name": ref, "per_page": n}, timeout=20)
        r.raise_for_status()
        return r.json()


# ---------- 실행 ----------

def produce_all(envelopes: list[dict], project_id, bootstrap: str) -> int:
    """넣은 개수를 돌려준다. 하나라도 못 넣으면 예외 (다시 돌려도 멱등이라 그냥 다시 돌리면 된다)."""
    from confluent_kafka import Producer
    producer = Producer({"bootstrap.servers": bootstrap, "acks": "all", "enable.idempotence": True})
    failed = []
    for env in envelopes:
        producer.produce(TOPIC, key=str(project_id).encode(),
                         value=json.dumps(env, ensure_ascii=False).encode(),
                         on_delivery=lambda err, msg: err and failed.append(err))
        producer.poll(0)
    remaining = producer.flush(30)
    if failed or remaining:
        raise RuntimeError(f"Kafka에 못 넣음: 실패 {len(failed)}, 남음 {remaining}")
    return len(envelopes)


def describe(env: dict) -> str:
    p = env["payload"]
    if env["source_event"] == "Push Hook":
        files = sum(len(c["added"]) + len(c["modified"]) + len(c["removed"]) for c in p["commits"])
        return (f"push    {p['ref'][len('refs/heads/'):]}  {p['after'][:8]}  {p['pushed_at']}  "
                f"@{p['user_username']}  커밋 {len(p['commits'])}개 · 파일 {files}개")
    a = p["object_attributes"]
    if env["source_event"] == "Note Hook":
        where = f"MR !{p['merge_request']['iid']}" if "merge_request" in p else f"이슈 #{p['issue']['iid']}"
        body = (a["note"] or "").replace("\n", " ")[:40]
        return (f"코멘트  {where}  note {a['id']}  스레드 {(a['discussion_id'] or '')[:8]}  "
                f"{a['created_at']}  @{p['user']['username']}  {body}")
    if env["source_event"] == "Merge Request Hook":
        rv = ", ".join(f"{r['username']}({r['state']})" for r in p["reviewers"]) or "-"
        return f"MR 모습 !{a['iid']}  {a['updated_at']}  {a['state']}  draft={a['draft']}  리뷰어 {rv}"
    return f"이슈 모습 #{a['iid']}  {a['updated_at']}  {a['state']}  담당자 " + \
        (", ".join(x["username"] for x in p["assignees"]) or "-")


def resolve(project: dict, base_url: str) -> tuple[GitLabAPI, int]:
    """프로젝트 하나의 API 클라이언트와 숫자 id. id가 없으면(.env에 path만) API로 찾는다.
    봉투에는 숫자 id가 들어가야 정규화·감지가 같은 슬롯으로 보낸다."""
    api = GitLabAPI(base_url, project["token"], project["id"] or project["path"])
    return api, project["id"] or api._get("")["id"]


def main(argv=None) -> int:
    import projects as pj

    ap = argparse.ArgumentParser(description="GitLab API로 웹훅을 놓친 구간을 메운다")
    ap.add_argument("--since", default="48h", help="'12h', '2d' 또는 ISO 시각 (기본 48h, 최대 6일)")
    ap.add_argument("--dry-run", action="store_true", help="Kafka에 넣지 않고 무엇을 넣을지만 출력")
    ap.add_argument("--project", type=int, help="이 프로젝트만 (GitLab 프로젝트 ID). 없으면 활성 프로젝트 전부")
    args = ap.parse_args(argv)

    now = datetime.now(timezone.utc)
    since = parse_since(args.since, now)
    if now - since > MAX_WINDOW:
        log.error("--since는 최대 6일 전까지 (감지 단계 중복 제거가 7일만 기억한다)")
        return 2

    targets = pj.active_projects()
    if args.project:
        targets = [p for p in targets if p["id"] == args.project]
    if not targets:
        log.error("돌 프로젝트가 없다 (--project가 활성 프로젝트인지, .env의 GITLAB_PROJECT_ID 확인)")
        return 2
    base_url = os.getenv("GITLAB_BASE_URL", "https://lab.ssafy.com")
    failed = 0
    for project in targets:
        name = project["path"] or project["id"]
        if not project["token"]:
            log.error("[%s] API 토큰이 없다 (관리자 화면에서 넣거나, 처음 프로젝트면 .env의 GITLAB_API_TOKEN)", name)
            failed += 1
            continue
        try:
            api, project_id = resolve(project, base_url)
            envs = plan(api, project_id, since, now)
        except Exception as ex:  # 한 프로젝트가 실패해도(토큰 만료·권한 없음) 나머지는 돈다
            log.error("[%s] GitLab API 실패: %s: %s", name, type(ex).__name__, ex)
            failed += 1
            continue
        counts = {k: sum(e["source_event"] == k for e in envs)
                  for k in ("Push Hook", "Note Hook", "Merge Request Hook", "Issue Hook")}
        log.info("[%s] 구간 %s ~ %s: push %d, 코멘트 %d, MR 모습 %d, 이슈 모습 %d", name, iso(since), iso(now),
                 counts["Push Hook"], counts["Note Hook"], counts["Merge Request Hook"], counts["Issue Hook"])
        for e in envs:
            print("  " + describe(e))
        if args.dry_run:
            log.info("[%s] dry-run: Kafka에 안 넣음", name)
            continue
        n = produce_all(envs, project_id, os.getenv("KAFKA_BOOTSTRAP", "kafka:9092"))
        log.info("[%s] raw.gitlab에 %d개 넣음. 이미 받은 것은 감지 단계에서 버려진다", name, n)
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
