"""MR 메시지 작성: events에서 "내 브랜치"와 "Push 1·2·3"을 모은다 (API 명세 4.5, ERD "MR 메시지 작성 데이터").

DB만 읽는다(AI 없음). 정규화가 push 하나를 push 이벤트 1개 + commit 이벤트 N개로 나누고,
Flink가 둘 다 events에 쌓는다.

- push 행 하나 = Push 하나. data.commit_shas(오래된 순)로 commit 행을 찾는다.
- commit 행은 SHA마다 한 번만 저장된다(dedup gitlab:commit:{sha}). 그래서 develop을 브랜치로 머지해 와서
  develop 커밋이 push에 같이 실려도, 그 커밋은 이미 branch=develop으로 저장돼 있다. **이 브랜치로 저장된
  commit 행만** 쓰면 남의 커밋이 빠진다. "Merge ..." 머지 커밋도 뺀다.
- 그렇게 빼고 커밋이 하나도 안 남은 push(develop 머지만 한 push)는 목록에서 숨긴다.
  단, 초안이 오래됐는지(stale)는 숨긴 push까지 포함한 마지막 push의 after_sha로 본다.

브랜치 목록과 push 목록이 같은 함수(collect)를 써서 두 화면의 숫자가 어긋나지 않는다.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime

from items.models import Event
from members.models import Member, Project

# 내 브랜치에서 빼는 브랜치. 프로젝트 기본 브랜치(projects.default_branch)도 뺀다
SKIP_BRANCHES = {"develop", "main", "master"}
# feature/18-login-form, 26-approval-time, fix/7_typo -> 이슈 번호. 마지막 / 뒤가 숫자로 시작해야 한다
ISSUE_IN_BRANCH = re.compile(r"^(\d+)(?:[-_]|$)")
MERGE_COMMIT = re.compile(r"^Merge (branch|remote-tracking branch|pull request|commit) ")
# MR·이슈는 "가장 최근 한 건"만 쓴다. 백필이 넣는 "지금 모습" 이벤트(dedup_key에 :sync:, data.via = backfill,
# 이슈는 action = sync)도 웹훅과 data 모양이 같아서 빼지 않고 같이 쓴다. 놓친 머지가 반영된다.
# occurred_at이 같으면 나중에 받은 것(received_at)이 최근이다 (12/18 백필과 맞춤)
LATEST_FIRST = ("-occurred_at", "-received_at", "-id")


@dataclass
class Commit:
    sha: str
    message: str  # 전체 (AI에 보냄). 화면에는 첫 줄
    files: list[str]  # added + modified + removed, 경로 그대로

    @property
    def subject(self) -> str:
        return self.message.splitlines()[0] if self.message else ""


@dataclass
class Push:
    seq: int
    pushed_at: datetime
    after_sha: str
    commits: list[Commit]

    @property
    def files(self) -> list[str]:
        return _unique(f for c in self.commits for f in c.files)


@dataclass
class Branch:
    branch: str
    pushes: list[Push] = field(default_factory=list)  # 커밋이 남은 push만, 오래된 순
    last_pushed_at: datetime | None = None  # 숨긴 push 포함
    last_after_sha: str | None = None  # 숨긴 push 포함. 초안 stale 판단
    issue: dict | None = None  # {"iid", "title"}
    mr: dict | None = None  # 그 브랜치를 source_branch로 가진 마지막 MR 이벤트의 data
    target_branch: str = "develop"

    @property
    def commits(self) -> list[Commit]:
        return [c for p in self.pushes for c in p.commits]

    @property
    def files(self) -> list[str]:
        return _unique(f for p in self.pushes for f in p.files)


def commits_since(b: Branch, after_sha: str, at: datetime) -> list[Commit]:
    """초안을 만든 뒤에 쌓인 커밋 (#32, [다시 만들기]). 초안의 마지막 push(after_sha)가 보이는 push면 그 뒤
    push들의 커밋, 숨긴 push(develop 머지만 한 push)였으면 초안을 만든 시각(at) 뒤에 push된 커밋."""
    for i, p in enumerate(b.pushes):
        if p.after_sha == after_sha:
            return [c for q in b.pushes[i + 1 :] for c in q.commits]
    return [c for p in b.pushes if p.pushed_at > at for c in p.commits]


def issue_iid(branch: str) -> int | None:
    m = ISSUE_IN_BRANCH.match(branch.rsplit("/", 1)[-1])
    return int(m.group(1)) if m else None


def my_branches(project: Project, member: Member) -> list[Branch]:
    """내가 push한 브랜치(기본 브랜치 빼고), 최근 push 순.
    머지된 MR의 브랜치와 남길 커밋이 없는 브랜치는 뺀다."""
    names = set(
        Event.objects.filter(project=project, event_type="push", actor_member=member)
        .exclude(branch__isnull=True)
        .exclude(branch__in=SKIP_BRANCHES | {project.default_branch})
        .values_list("branch", flat=True)
    )
    branches = collect(project, names)
    alive = [b for b in branches.values() if b.pushes and not (b.mr and b.mr.get("state") == "merged")]
    return sorted(alive, key=lambda b: b.last_pushed_at, reverse=True)


def branch_detail(project: Project, branch: str) -> Branch | None:
    """브랜치 하나의 push 목록. push 행이 없거나 남길 커밋이 없으면 None."""
    b = collect(project, {branch}).get(branch)
    return b if b and b.pushes else None


def collect(project: Project, names: set[str]) -> dict[str, Branch]:
    """브랜치 여러 개를 쿼리 네 번(push · commit · 이슈 · MR)으로 모은다."""
    if not names:
        return {}
    pushes = Event.objects.filter(project=project, event_type="push", branch__in=names)
    push_rows = list(pushes.order_by("occurred_at", "received_at", "id"))
    shas = {s for p in push_rows for s in (p.data.get("commit_shas") or [])}
    commit_rows = {
        (e.branch, e.commit_sha): e
        for e in Event.objects.filter(
            project=project, event_type="commit", branch__in=names, commit_sha__in=shas
        )
    }

    out: dict[str, Branch] = {}
    seen: set[str] = set()  # 같은 커밋이 push 두 번에 실려 와도(다시 push) 한 번만
    for p in push_rows:
        b = out.setdefault(p.branch, Branch(p.branch, target_branch=project.default_branch))
        b.last_pushed_at, b.last_after_sha = p.occurred_at, p.data.get("after_sha")
        commits = []
        for sha in p.data.get("commit_shas") or []:
            row = commit_rows.get((p.branch, sha))
            if row is None or sha in seen:
                continue
            seen.add(sha)
            msg = (row.data.get("message") or "").strip()
            if MERGE_COMMIT.match(msg):
                continue
            files = row.data.get("files") or {}
            paths = _unique([*files.get("added", []), *files.get("modified", []), *files.get("removed", [])])
            commits.append(Commit(sha=sha, message=msg, files=paths))
        if commits:
            b.pushes.append(Push(len(b.pushes) + 1, p.occurred_at, p.data.get("after_sha"), commits))

    _attach_issues(project, out)
    _attach_mrs(project, out)
    return out


def _attach_issues(project: Project, branches: dict[str, Branch]) -> None:
    """브랜치 이름 앞 숫자 -> 이슈. 제목은 그 이슈의 마지막 issue_changed 행.
    이슈 이벤트가 없으면 title None."""
    wanted = {name: iid for name in branches if (iid := issue_iid(name)) is not None}
    if not wanted:
        return
    titles: dict[int, str | None] = {}
    rows = Event.objects.filter(
        project=project, event_type="issue_changed", issue_iid__in=set(wanted.values())
    ).order_by(*LATEST_FIRST)
    for e in rows:
        titles.setdefault(e.issue_iid, e.data.get("title"))
    for name, iid in wanted.items():
        branches[name].issue = {"iid": iid, "title": titles.get(iid)}


def _attach_mrs(project: Project, branches: dict[str, Branch]) -> None:
    """그 브랜치를 source_branch로 가진 마지막 MR 이벤트(mr_opened·mr_updated·…)."""
    rows = Event.objects.filter(
        project=project, event_type__startswith="mr_", data__source_branch__in=list(branches)
    ).order_by(*LATEST_FIRST)
    for e in rows:
        b = branches.get(e.data.get("source_branch"))
        if b is not None and b.mr is None:
            b.mr = e.data
            b.target_branch = e.data.get("target_branch") or b.target_branch


def _unique(items) -> list:
    return list(dict.fromkeys(items))
