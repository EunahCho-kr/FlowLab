"""MR 메시지 작성(AI): LLM 입력 만들기와 응답 검사. 바깥(DB·GitLab·LLM)을 안 부르는 순수 함수만 둔다.

이슈 템플릿(협업 컨벤션 시나리오 3-2·3-3, .gitlab/issue_templates/)으로 쓴 이슈는 본문을 칸별로 나눠
AI에 보낸다. 이슈 종류(기능·버그)는 제목 머리말을 정할 때도 쓴다.

LLM은 커밋 메시지 전체·코드 diff·이슈·같은 브랜치의 이전 초안·검색이 찾은 비슷한 지난 MR을
종합해서(#32) 제목, 요약, 작업 묶음(세부 포함), 리뷰 포인트와 근거만 JSON으로 준다.
본문 마크다운은 서버가 템플릿 순서대로 조립한다. 그래야 템플릿 모양이 안 깨지고,
묶음마다 근거를 검사할 수 있고, 꼬리말이 빠지지 않는다.

#43: 작업 내용은 지금 쌓인 push의 커밋에서만 나온다. 이슈·이전 초안·지난 MR은 이유와 표현을 돕는 데만 쓰고,
작업 묶음은 이번 커밋이나 그 커밋이 바꾼 파일을 근거로 달아야 남는다. diff도 이번 커밋이 바꾼 파일만 보내고,
파일마다 고르게 나눠 잘라 한 파일이 diff를 다 차지하지 않게 한다. AI가 어느 묶음에도 안 넣은 커밋은
서버가 "그 밖의 변경"으로 붙여서, 쌓인 커밋이 모두 작업 내용에 들어가게 한다.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass

from .collect import Branch, Commit, issue_iid
from .similar import PastMr

# 제목 머리말 (시나리오 2장 MR 제목, API 명세 4.5)
TITLE_PREFIXES = ("feat", "fix", "refactor", "docs")
DEFAULT_PREFIX = "feat"

# 이슈 템플릿의 칸 이름. 칸 이름이 바뀌면 .gitlab/issue_templates/와 시나리오 3장도 같이 고친다
ISSUE_TEMPLATES = {
    "feature": ("기능 설명", "완료 조건"),  # Feature.md
    "bug": ("문제 상황", "재현 방법", "기대 동작"),  # Bug.md
}
ISSUE_PREFIX = {"feature": "feat", "bug": "fix"}
ISSUE_BODY_LIMIT = 2000  # 템플릿 없이 쓴 이슈는 본문 앞부분만 보낸다

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_HEADING = re.compile(r"^#{1,3}\s+(.+?)\s*#*\s*$")
# 템플릿에 들어 있는 빈 자리: "-", "1.", "- [ ]". 아무것도 안 쓴 칸은 비어 있는 것으로 본다
_PLACEHOLDER = re.compile(r"^\s*(?:[-*]|\d+\.)?\s*(?:\[[ xX]?\])?\s*$")
_COMMIT_PREFIX = re.compile(r"^\s*([a-zA-Z]+)(?:\([^)]*\))?!?\s*:")


def split_sections(markdown: str) -> dict[str, str]:
    """`## 제목` 기준으로 나눈다. HTML 주석과 템플릿 빈 자리는 지우고, 내용이 없는 칸은 뺀다."""
    sections: dict[str, list[str]] = {}
    current = None
    for line in _COMMENT.sub("", markdown or "").splitlines():
        m = _HEADING.match(line)
        if m:
            current = m.group(1)
            sections.setdefault(current, [])
        elif current is not None and not _PLACEHOLDER.match(line):
            sections[current].append(line.rstrip())
    return {name: "\n".join(lines).strip() for name, lines in sections.items() if any(lines)}


def parse_issue(body: str | None) -> dict:
    """이슈 본문 -> {"type": "feature"|"bug"|None, "sections": {칸: 내용}, "text": 템플릿 없을 때 본문}.

    칸 이름 하나라도 템플릿과 맞으면 그 템플릿으로 본다(사람이 칸을 지우기도 해서). 둘 다 아니면 type None.
    """
    body = (body or "").strip()
    sections = split_sections(body)
    for kind, names in ISSUE_TEMPLATES.items():
        if any(n in sections for n in names) or _has_heading(body, names):
            return {"type": kind, "sections": {n: sections[n] for n in names if n in sections}, "text": None}
    text = _COMMENT.sub("", body).strip()
    return {"type": None, "sections": {}, "text": text[:ISSUE_BODY_LIMIT] or None}


def _has_heading(body: str, names) -> bool:
    """칸 제목은 있는데 내용을 안 채운 템플릿도 그 종류로 본다."""
    heads = {m.group(1) for m in map(_HEADING.match, _COMMENT.sub("", body).splitlines()) if m}
    return any(n in heads for n in names)


def commit_prefix(message: str) -> str | None:
    m = _COMMIT_PREFIX.match(message or "")
    return m.group(1).lower() if m else None


def default_prefix(issue_type: str | None, commit_messages: list[str]) -> str:
    """AI에 권하고, AI가 쓴 머리말이 틀렸을 때 대신 쓸 머리말.

    버그 이슈면 fix, 기능 이슈면 feat. 이슈가 없거나 템플릿이 아니면 커밋에서 가장 많이 쓴 머리말
    (feat·fix·refactor·docs 중에서. 같으면 먼저 나온 것). 그것도 없으면 feat.
    """
    if issue_type in ISSUE_PREFIX:
        return ISSUE_PREFIX[issue_type]
    counts = Counter(p for p in map(commit_prefix, commit_messages) if p in TITLE_PREFIXES)
    return counts.most_common(1)[0][0] if counts else DEFAULT_PREFIX


def fix_title(title: str, fallback_prefix: str) -> str:
    """AI가 쓴 제목의 머리말이 feat·fix·refactor·docs가 아니면 fallback_prefix로 바꾼다."""
    title = (title or "").strip()
    m = _COMMIT_PREFIX.match(title)
    if m and m.group(1).lower() in TITLE_PREFIXES:
        rest = title[m.end() :].strip()
        return f"{m.group(1).lower()}: {rest}"
    rest = title[m.end() :].strip() if m else title
    return f"{fallback_prefix}: {rest}"


# ---------------------------------------------------------------- LLM 입력 · 응답 검사 · 본문 조립

FOOTER = "\n\n---\nFlowLab AI로 생성됨"
OLD_FOOTER = "\n\n---\n소통 비서 AI로 생성됨"  # 12/21에 이름을 바꾸기 전에 만든 초안
SECTION_ISSUE, SECTION_WORK, SECTION_REVIEW = "관련 이슈", "작업 내용", "리뷰 포인트"
REF_TYPES = ("commit", "file", "issue", "mr")  # AI가 다는 근거. branch(Closes #)는 서버만 단다
# 근거 검사 (#43). 작업 묶음은 이번 커밋·파일 근거가 있어야 남는다(이슈 내용이나 지난 MR만으로는 못 씀).
# 지난 MR은 작업 묶음의 근거로 받지 않는다(이번 MR의 변경이 아니라서). 리뷰 포인트는 이슈의 완료 조건 확인도 된다
WORK_REFS = {"allowed": ("commit", "file", "issue"), "required": ("commit", "file")}
REVIEW_REFS = {"allowed": REF_TYPES, "required": ("commit", "file", "issue")}
SHORT_SHA = 7
MAX_COMMITS, MESSAGE_LIMIT, MAX_FILES = 60, 1000, 150  # 입력이 너무 커지지 않게
PREVIOUS_BODY_LIMIT = 4000  # 이전 초안 본문
MAX_WORK, MAX_DETAILS, MAX_REVIEW = 7, 3, 4
OTHER_WORK = "그 밖의 변경"  # AI가 어느 묶음에도 안 넣은 커밋 (#43)
MAX_OTHER_DETAILS = 8  # 넘으면 "외 N개 커밋"
TEXT_LIMIT, SUMMARY_LIMIT, TITLE_LIMIT = 300, 600, 300

# 코드 diff (설정 send_code_diff, 기본 켜짐 #32).
# 비밀이 들 만한 파일은 통째로 빼고, 남은 줄에서도 값처럼 보이는 걸 가린다
DIFF_FILE_LIMIT, DIFF_TOTAL_LIMIT = 4000, 30000  # 글자 수. 넘으면 자른다
DIFF_MIN_SHARE = 800  # 파일이 많아도 한 파일에 이만큼은 준다 (#43, 모두 합쳐 DIFF_TOTAL_LIMIT까지)
DIFF_CUT = "\n… (잘림)"
DIFF_SKIP = re.compile(
    r"(^|/)(\.env[^/]*|.*\.(pem|key|p12|pfx|jks|keystore|crt)|id_rsa[^/]*|.*secret[^/]*|.*credential[^/]*"
    r"|package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|.*\.min\.(js|css))$",
    re.I,
)
_SECRET_VALUE = re.compile(
    r"(?i)(\w*(?:api[_-]?key|_key|token|secret|passw(?:or)?d|private[_-]?key|authorization|bearer)\w*[\"']?\s*[:=]\s*)"
    r"([\"']?)[^\s\"',;]{4,}"
)
_HEX = re.compile(r"^[0-9a-f]+$")

# #32: 커밋을 한 줄씩 옮기지 말고, 커밋 본문·diff·이전 초안을 종합해 리뷰어가 읽을 MR 하나로 쓰게 한다
# #43: 이번 커밋에 없는 내용을 쓰거나 한 변경만 길게 쓰고 나머지를 빠뜨리던 것을 막는다
SYSTEM_PROMPT = """너는 GitLab 머지 요청(MR)의 제목과 본문 초안을 쓰는 도우미야.
리뷰어가 이 MR 하나만 읽고 "무엇을, 왜 바꿨고, 어디를 봐야 하는지" 알 수 있게 써 줘.

가장 중요한 규칙: 이 MR의 변경은 commits(이 브랜치에 지금 쌓인 push의 커밋)가 전부야.
- 작업 내용(summary, work)에는 commits에 있는 변경만 써. 커밋에 없는 변경은 한 줄도 쓰지 마.
- issue, previous_draft, past_mrs는 이유를 설명하거나 표현을 고를 때만 참고해. 거기에만 있고
  커밋에 없는 내용(이슈의 할 일·완료 조건, 이전 초안의 문장, 지난 MR의 변경)을 이번 변경처럼 쓰지 마.
- commits의 커밋은 빠짐없이 work의 어느 묶음에든 들어가야 해. 모든 커밋 sha가 work refs 어딘가에 한 번 이상 있어야 해.
- 모든 변경을 고르게 요약해. 변경량이 큰 것 하나만 길게 설명하지 말고, 작은 변경도 한 줄씩은 담아.
사실에 없는 내용은 추측해서 쓰지 마.

종합하는 법
1. 커밋을 하나씩 옮겨 적지 마. 커밋 메시지 본문과 diff를 읽고, 같은 목적의 변경끼리 묶어서
   "무엇이 어떻게 바뀌었나"로 다시 써. 순서는 커밋 순서가 아니라 핵심 변경 → 따라 바뀐 것 → 문서·테스트.
   목적이 다른 변경을 한 묶음에 억지로 넣지 말고 묶음을 나눠.
2. 이유(왜)는 커밋 메시지 본문, 이슈, diff에 드러난 것만 써.
3. diffs는 커밋이 바꾼 파일의 diff야. 커밋을 이해하는 데 쓰고, 길이 때문에 잘렸을 수 있어.
   함수·설정·API·파일 이름처럼 구체적인 이름을 백틱(`)으로 써도 돼. 코드를 그대로 옮기지는 마.
   diff가 긴 파일이라고 더 자세히 쓰지 마. 비중은 커밋 메시지에 드러난 변경의 중요도로 정해.
4. previous_draft가 있으면 같은 브랜치에서 전에 만든 초안이야. 말투와 표현만 참고해.
   내용은 commits에서 다시 써. 이전 초안의 문장은 지금 commits로 뒷받침될 때만 남겨.
5. past_mrs가 있으면 이 레포에서 전에 머지된 비슷한 MR이야(검색 결과라 관련 없을 수도 있어).
   work와 summary에는 쓰지 마. 이번 변경이 그 MR과 이어져서 리뷰어가 같이 봐야 할 때만 review에서 언급해.

쓰는 칸
- title: "머리말: 요약" 형식, 50자 안쪽. 머리말은 feat · fix · refactor · docs 중 하나이고
  recommended_prefix를 먼저 고려해. 가장 큰 변경 하나가 아니라 이 MR 전체를 나타내게 써.
- summary: 이 MR이 무엇을 왜 바꾸는지 1~3문장. work의 묶음을 모두 아우르게 써. "~해요"로 끝내.
- work: 변경 묶음 1~7개(커밋이 적으면 적게). text는 묶음을 한 줄로(짧은 명사형, 예: "로그인 폼 입력값 검증 추가"),
  details는 그 아래 세부 0~3개(무엇이 어떻게 바뀌었고 왜인지). 한 묶음에만 세부를 몰아 쓰지 마.
  text와 details는 모두 명사형으로 끝내. "~해요", "~했어요", "~돼요", "~합니다" 같은 서술어로 끝내지 마.
  좋은 예: "`sources`를 칸별 묶음 구조로 변경", "빈 비밀번호면 요청 전에 막음"
  나쁜 예: "`sources`를 칸별 묶음 구조로 바꿔요", "빈 비밀번호면 요청 전에 막아요"
- review: 리뷰어가 특히 봐 줬으면 하는 곳 0~3개. 어느 파일의 무엇을, 왜 봐야 하는지 구체적으로 쓰고
  "~봐 주세요"처럼 부탁하는 말로 끝내. 이슈에 "완료 조건"이 있으면 그 조건을 확인해 달라는 걸 먼저 써.
- work와 review마다 refs를 달아. 근거의 id 목록이야: 커밋 sha 7자리, 파일 경로, "#이슈번호",
  지난 MR "!번호". 여러 개 넣어도 돼.
  work의 refs에는 그 묶음에 든 커밋 sha를 모두 넣어. 커밋 sha나 파일이 없는 묶음은 버려져.
  지난 MR만 근거로 단 review도 버려지니, 이번 커밋이나 파일도 같이 달아.
  이슈를 근거로 쓰는 건 issue에 sections나 text(본문)가 있을 때만이야.
  제목만 있으면 커밋이나 파일을 근거로 달아.
- suggested_issue: open_issues(열린 이슈 목록) 중 이번 변경과 가장 관련 있는 이슈 하나의 id("#18").
  사람이 고를 때 참고할 추천이야. 뚜렷하게 관련 있는 게 없으면 null.
  open_issues는 이 칸에만 쓰고, 다른 칸의 내용이나 refs로 쓰지 마.
- Closes(이슈 연결), 체크리스트, 꼬리말은 쓰지 마. 서버가 붙여.

이 JSON 하나로만 답해.
{"title": "feat: ...", "summary": "...",
 "work": [{"text": "...", "details": ["..."], "refs": ["a1c2e3f", "b4d5f60", "frontend/src/LoginForm.vue"]}],
 "review": [{"text": "...", "refs": ["#18"]}],
 "suggested_issue": "#18"}"""


@dataclass
class Previous:
    """같은 브랜치에서 내가 전에 만든 초안 (#32). [다시 만들기]일 때 AI가 이걸 고쳐 쓴다."""

    title: str
    body: str  # 꼬리말을 뗀 본문
    new_commits: list[Commit]  # 그 초안 뒤에 쌓인 커밋


@dataclass
class Facts:
    """AI에 보내는 사실. 응답 검사(근거가 여기 있나)도 이걸로 한다."""

    branch: str
    issue_iid: int | None
    issue_title: str | None
    issue: dict  # parse_issue 결과
    commits: list[Commit]
    files: list[str]
    prefix: str  # 권하는 제목 머리말
    diffs: list[dict] | None = None  # 설정 send_code_diff가 켜졌을 때만. safe_diffs를 거친 것
    previous: Previous | None = None
    similar: list[PastMr] | None = None  # 검색이 찾은 비슷한 지난 MR (검색 모듈이 있을 때만)
    open_issues: list[dict] | None = None  # [{"iid", "title"}]. 관련 이슈 추천 후보

    @classmethod
    def of(
        cls,
        b: Branch,
        gitlab_issue: dict | None = None,
        diffs: list[dict] | None = None,
        previous: Previous | None = None,
        similar: list[PastMr] | None = None,
        open_issues: list[dict] | None = None,
    ) -> "Facts":
        """gitlab_issue = GitLab에서 읽은 {"title", "description"}. 없으면 events의 제목만 쓴다."""
        iid = b.issue["iid"] if b.issue else None
        title = (gitlab_issue or {}).get("title") or (b.issue or {}).get("title")
        parsed = parse_issue((gitlab_issue or {}).get("description"))
        commits = b.commits[-MAX_COMMITS:]
        return cls(
            branch=b.branch,
            issue_iid=iid,
            issue_title=title,
            issue=parsed,
            commits=commits,
            files=b.files[:MAX_FILES],
            prefix=default_prefix(parsed["type"], [c.message for c in commits]),
            diffs=safe_diffs(own_diffs(diffs, b.files)) if diffs is not None else None,
            previous=previous,
            similar=similar or None,
            open_issues=open_issues or None,
        )

    @property
    def issue_has_body(self) -> bool:
        """이슈 본문을 AI에 보냈나. 제목만 보냈으면 이슈는 근거가 될 수 없다
        (#32: 본문이 없는데 '완료 조건'을 지어낸 일)."""
        return self.issue_iid is not None and bool(self.issue["sections"] or self.issue["text"])


def without_footer(body: str) -> str:
    return body.removesuffix(FOOTER).removesuffix(OLD_FOOTER)


def build_messages(f: Facts) -> list[dict]:
    issue = None
    if f.issue_iid is not None:
        issue = {"iid": f.issue_iid, "title": f.issue_title, "type": f.issue["type"]}
        if f.issue["sections"]:
            issue["sections"] = f.issue["sections"]
        elif f.issue["text"]:
            issue["text"] = f.issue["text"]
    facts = {
        "branch": f.branch,
        "recommended_prefix": f.prefix,
        "issue": issue,
        "commits": [
            {"sha": c.sha[:SHORT_SHA], "message": c.message[:MESSAGE_LIMIT], "files": c.files}
            for c in f.commits
        ],
    }
    if f.diffs:
        facts["diffs"] = f.diffs
    if f.previous:
        facts["previous_draft"] = {
            "title": f.previous.title,
            "body": f.previous.body[:PREVIOUS_BODY_LIMIT],
            "new_commits": [c.sha[:SHORT_SHA] for c in f.previous.new_commits],
        }
    if f.similar:
        facts["past_mrs"] = [
            {"id": f"!{m.iid}", "title": m.title, "description": m.description, "merged_at": m.merged_at}
            for m in f.similar
        ]
    if f.open_issues:
        facts["open_issues"] = [{"id": f"#{i['iid']}", "title": i["title"]} for i in f.open_issues]
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
    ]


def own_diffs(diffs: list[dict], files: list[str]) -> list[dict]:
    """compare diff 중 지금 쌓인 커밋이 바꾼 파일만 (#43). 이번 push에 없는 변경이 AI에 들어가지 않게.
    이름을 바꾼 파일은 옛 경로로도 맞춘다."""
    wanted = set(files)
    return [d for d in diffs if d.get("path") in wanted or d.get("old_path") in wanted]


def safe_diffs(diffs: list[dict]) -> list[dict]:
    """AI에 보내기 전에 거른다: 비밀이 들 만한 파일(.env, 키, 인증서)·잠금 파일·지운 파일·빈 diff는 빼고,
    키·토큰·비밀번호처럼 보이는 값은 ***로 가린다.
    길이는 파일마다 고르게 나눠 자른다 (#43): 한 파일 몫 = DIFF_TOTAL_LIMIT / 파일 수
    (DIFF_MIN_SHARE ~ DIFF_FILE_LIMIT). 큰 파일 하나가 앞에서 몫을 다 써서 뒤 파일이 빠지던 것을 막는다.
    그래도 모두 DIFF_TOTAL_LIMIT자를 넘으면 넘는 파일은 건너뛴다."""
    kept = []
    for d in diffs:
        path, text = d.get("path") or "", d.get("diff") or ""
        if text.strip() and not d.get("deleted") and not DIFF_SKIP.search(path):
            kept.append((path, _SECRET_VALUE.sub(r"\1\2***", text)))
    if not kept:
        return []
    share = max(DIFF_MIN_SHARE, min(DIFF_FILE_LIMIT, DIFF_TOTAL_LIMIT // len(kept) - len(DIFF_CUT)))
    out, total = [], 0
    for path, text in kept:
        if len(text) > share:
            text = text[:share] + DIFF_CUT
        if total + len(text) > DIFF_TOTAL_LIMIT:
            continue
        total += len(text)
        out.append({"path": path, "diff": text})
    return out


@dataclass
class Draft:
    title: str
    summary: str  # 작업 내용 맨 위 1~3문장. 근거 있는 작업 내용이 없으면 비운다
    work: list[
        dict
    ]  # [{"text", "details": [...], "refs": {"commit": [...], "file": [...], "issue": [...], "mr": [...]}}]
    review: list[dict]  # [{"text", "refs"}]
    suggested_issue: dict | None = None  # {"iid", "title"}. 열린 이슈 중 AI 추천
    fallback: bool = False  # 근거 있는 작업 내용이 하나도 없어서 커밋 메시지로 채웠는지


def check_reply(data: dict, f: Facts) -> Draft:
    """LLM 답을 검사한다. 입력에 없는 근거는 버리고, 근거가 하나도 안 남은 묶음·리뷰 포인트는
    버린다(명세 4.5).
    세부(details)는 그 묶음의 근거를 같이 쓴다. 작업 묶음은 이번 커밋·파일 근거가 있어야 남는다(#43).
    작업 내용이 다 버려지면 커밋 메시지로 채우고 요약은 비운다
    (시연 중 빈 초안이 나오지 않게, 근거 없는 요약이 남지 않게).
    AI가 어느 묶음에도 안 넣은 커밋은 "그 밖의 변경"으로 붙인다(#43, 쌓인 커밋이 다 들어가게)."""
    work = _clean_items(data.get("work"), f, WORK_REFS, with_details=True)[:MAX_WORK]
    review = _clean_items(data.get("review"), f, REVIEW_REFS)[:MAX_REVIEW]
    fallback = not work
    if fallback:
        work = [
            {"text": _without_prefix(c.subject), "details": [], "refs": {"commit": [c.sha[:SHORT_SHA]]}}
            for c in f.commits
        ]
    else:
        other = _other_work(uncovered(work, f.commits))
        if other:
            work.append(other)
    summary = data.get("summary") if isinstance(data.get("summary"), str) and not fallback else ""
    raw_title = data.get("title") if isinstance(data.get("title"), str) else ""
    title = fix_title(raw_title, f.prefix)
    if title == f"{f.prefix}: ":
        summary_title = f.issue_title or (_without_prefix(f.commits[-1].subject) if f.commits else f.branch)
        title = f"{f.prefix}: {summary_title}"
    return Draft(
        title=title[:TITLE_LIMIT],
        summary=summary.strip()[:SUMMARY_LIMIT],
        work=work,
        review=review,
        suggested_issue=_suggested_issue(data.get("suggested_issue"), f),
        fallback=fallback,
    )


def _suggested_issue(ref, f: Facts) -> dict | None:
    """AI가 추천한 이슈. 열린 이슈 목록에 없는 번호는 버린다."""
    iid = str(ref or "").strip().lstrip("#")
    return next((i for i in f.open_issues or [] if str(i["iid"]) == iid), None)


def _line(value) -> str:
    """한 줄 문장으로. 목록 기호는 떼고, 줄바꿈은 공백으로."""
    return " ".join(str(value or "").split()).lstrip("-*• ").strip()[:TEXT_LIMIT]


def uncovered(work: list[dict], commits: list[Commit]) -> list[Commit]:
    """어느 작업 묶음에도 안 든 커밋. 묶음 근거에 그 커밋 sha가 있거나, 그 커밋이 바꾼 파일이
    모두 묶음 근거에 있으면 든 것으로 본다."""
    shas = {s for w in work for s in w["refs"].get("commit", [])}
    files = {p for w in work for p in w["refs"].get("file", [])}
    return [
        c for c in commits if c.sha[:SHORT_SHA] not in shas and not (c.files and set(c.files) <= files)
    ]


def _other_work(commits: list[Commit]) -> dict | None:
    """빠진 커밋을 묶은 "그 밖의 변경". 세부는 커밋 제목(머리말 뗌), 많으면 "외 N개 커밋"."""
    if not commits:
        return None
    subjects = list(dict.fromkeys(s for s in (_line(_without_prefix(c.subject)) for c in commits) if s))
    details = subjects[:MAX_OTHER_DETAILS]
    if len(subjects) > MAX_OTHER_DETAILS:
        details.append(f"외 {len(subjects) - MAX_OTHER_DETAILS}개 커밋")
    return {"text": OTHER_WORK, "details": details, "refs": {"commit": [c.sha[:SHORT_SHA] for c in commits]}}


def _clean_items(items, f: Facts, rule: dict, *, with_details: bool = False) -> list[dict]:
    """rule = {"allowed": 남기는 근거 종류, "required": 이 중 하나는 있어야 남는 종류}."""
    out, seen = [], set()
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        text = _line(it.get("text"))
        refs = it.get("refs")
        refs = _resolve_all(refs if isinstance(refs, list) else [refs], f)
        refs = {k: v for k, v in refs.items() if k in rule["allowed"]}
        if not text or not any(k in refs for k in rule["required"]) or text in seen:
            continue
        seen.add(text)
        row = {"text": text, "refs": refs}
        if with_details:
            details = it.get("details") if isinstance(it.get("details"), list) else []
            row = {"text": text, "details": [d for d in map(_line, details) if d][:MAX_DETAILS], "refs": refs}
        out.append(row)
    return out


def _resolve_all(refs, f: Facts) -> dict[str, list[str]]:
    """근거 id들을 종류별로 입력에 있는 값으로 맞춘다. 입력에 없는 id는 버린다. 다 버려지면 {}."""
    found: dict[str, list[str]] = {}
    for ref in refs:
        hit = _resolve(ref, f)
        if hit and hit[1] not in found.setdefault(hit[0], []):
            found[hit[0]].append(hit[1])
    return {k: found[k] for k in REF_TYPES if found.get(k)}


def _resolve(ref, f: Facts) -> tuple[str, str] | None:
    """(종류, 값). "#18"은 이슈, "!12"는 지난 MR(검색이 찾은 것만), 7자 이상 16진수는 커밋,
    그 밖은 파일 경로(파일 이름만 써도 하나면 맞춘다)."""
    ref = str(ref or "").strip().strip("`")
    if not ref:
        return None
    if ref.startswith("#"):
        ok = f.issue_has_body and ref.lstrip("#") == str(f.issue_iid)
        return ("issue", f"#{f.issue_iid}") if ok else None
    if ref.startswith("!"):
        ok = any(ref[1:] == str(m.iid) for m in f.similar or [])
        return ("mr", ref) if ok else None
    r = ref.lower()
    if len(r) >= SHORT_SHA and _HEX.match(r):
        hits = [c for c in f.commits if c.sha.lower().startswith(r)]
        if len(hits) == 1:
            return "commit", hits[0].sha[:SHORT_SHA]
    if ref in f.files:
        return "file", ref
    by_name = [p for p in f.files if p.rsplit("/", 1)[-1] == ref]
    return ("file", by_name[0]) if len(by_name) == 1 else None


def _without_prefix(subject: str) -> str:
    m = _COMMIT_PREFIX.match(subject or "")
    return (subject[m.end() :] if m else subject or "").strip()


def assemble(template: str, f: Facts, d: Draft) -> tuple[str, list[dict]]:
    """템플릿에 채워 넣은 본문과 근거 목록. 관련 이슈는 서버가, 체크리스트 등 나머지 칸은 템플릿 그대로.
    작업 내용 = 요약 문단 + 묶음(- ) + 세부(  - ). 템플릿에 그 칸이 없으면(누가 지웠으면) 맨 아래에 붙인다."""
    closes = f"Closes #{f.issue_iid}" if f.issue_iid is not None else None
    work_lines = [d.summary, ""] if d.summary else []
    for w in d.work:
        work_lines += [f"- {w['text']}", *(f"  - {x}" for x in w["details"])]
    fill = {
        SECTION_ISSUE: [closes] if closes else None,  # 이슈가 없으면 템플릿 그대로("Closes #")
        SECTION_WORK: work_lines or None,
        SECTION_REVIEW: [f"- {r['text']}" for r in d.review] or None,
    }
    out, current, filled = [], None, set()
    for line in template.rstrip("\n").splitlines():
        m = _HEADING.match(line)
        if m:
            current = m.group(1)
            out.append(line)
            if fill.get(current) is not None:
                out.extend(fill[current])
                filled.add(current)
            continue
        if current in filled and line.strip():
            continue  # 채운 칸의 템플릿 빈 자리는 지운다 (빈 줄은 칸 사이 간격이라 남긴다)
        out.append(line)
    for name, lines in fill.items():
        if lines is not None and name not in filled:
            out += ["", f"## {name}", *lines]

    from_branch = f.issue_iid is not None and f.issue_iid == issue_iid(f.branch)
    issue_refs = {"branch": [f.branch]} if from_branch else {}  # 화면에서 고른 이슈면 근거가 없다
    sources = [{"section": SECTION_ISSUE, "text": closes, "refs": issue_refs}] if closes else []
    sources += [{"section": SECTION_WORK, "text": w["text"], "refs": w["refs"]} for w in d.work]
    sources += [{"section": SECTION_REVIEW, "text": r["text"], "refs": r["refs"]} for r in d.review]
    return "\n".join(out).rstrip() + FOOTER, sources


def normalize_sources(sources: list) -> list[dict]:
    """#32 전에 저장한 근거 {"text", "type", "refs": [...]}를
    지금 모양 {"section", "text", "refs": {종류: [...]}}으로."""
    out = []
    for s in sources or []:
        if isinstance(s, dict) and "type" in s:
            refs = {s["type"]: list(s.get("refs") or [])}
            out.append({"section": None, "text": s.get("text"), "refs": refs})
        else:
            out.append(s)
    return out
