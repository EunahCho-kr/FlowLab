"""MR 메시지 작성 API (API 명세 4.5, 확장). 판정과는 따로다: events를 읽기만 하고 items는 안 건드린다."""

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from config.exceptions import NotFoundError
from members.models import Project
from members.projects import PROJECT_HEADER, current_project
from members.views import SingletonSettingsView

from . import collect, gitlab, llm, prompt, similar
from .models import MrDraft, MrWriterSettings
from .serializers import (
    BranchListSerializer,
    BranchPushesSerializer,
    DraftRequestSerializer,
    DraftSaveSerializer,
    DraftSerializer,
    MrWriterSettingsSerializer,
    OpenIssueListSerializer,
    StoredDraftSerializer,
    branch_pushes,
    branch_row,
    draft_row,
)

NO_PUSHES = "이 브랜치에 쌓인 push가 없어요."
NO_DRAFT = "이 브랜치로 만든 초안이 없어요."


class BranchListView(APIView):
    """push가 감지된 내 브랜치 (최근 push 순). 나의 현황 배너도 이 값을 쓴다."""

    @extend_schema(parameters=[PROJECT_HEADER], responses={200: BranchListSerializer})
    def get(self, request):
        project = current_project(request)
        branches = collect.my_branches(project, request.user.member)
        return Response({"branches": [branch_row(b) for b in branches]})


class BranchPushesView(APIView):
    """브랜치 하나에 쌓인 push 목록 (1단계 화면). {branch}는 URL 인코딩해서 온다(feature%2F18-login-form)."""

    @extend_schema(parameters=[PROJECT_HEADER], responses={200: BranchPushesSerializer})
    def get(self, request, branch: str):
        project = current_project(request)
        b = collect.branch_detail(project, branch)
        if b is None:
            raise NotFoundError(NO_PUSHES)
        return Response(branch_pushes(b))


class OpenIssuesView(APIView):
    """관련 이슈 드롭다운에 쓰는 열린 이슈. GitLab을 못 읽으면 빈 목록."""

    @extend_schema(parameters=[PROJECT_HEADER], responses={200: OpenIssueListSerializer})
    def get(self, request):
        return Response({"issues": gitlab.open_issues(current_project(request)) or []})


def new_mr_url(project: Project, branch: str) -> str:
    """GitLab 새 MR 화면 (소스 브랜치를 골라 둔 채로). 명세 4.5 예시처럼 /는 그대로 둔다."""
    return f"{project.web_url.rstrip('/')}/-/merge_requests/new?merge_request[source_branch]={branch}"


def open_mr(project: Project, b: collect.Branch | None) -> dict | None:
    """그 브랜치로 이미 열려 있는 MR. 닫혔거나 머지됐으면 None (GitLab에서 새로 만들 수 있다)."""
    if b is None or not b.mr or b.mr.get("iid") is None or b.mr.get("state") != "opened":
        return None
    iid = b.mr["iid"]
    return {"iid": iid, "url": f"{project.web_url.rstrip('/')}/-/merge_requests/{iid}"}


def is_open(iid: int, issue: dict | None, opened: list[dict] | None) -> bool:
    """관련 이슈로 써도 되나. 열린 이슈만 된다. GitLab을 아예 못 읽어 알 수 없을 때는 막지 않는다."""
    if issue and issue.get("state"):
        return issue["state"] == "opened"
    return opened is None or any(i["iid"] == iid for i in opened)


def previous_draft(project: Project, member, b: collect.Branch) -> prompt.Previous | None:
    """그 브랜치에서 내가 만든 마지막 초안. [다시 만들기]면 AI가 이걸 고쳐 쓴다 (#32)."""
    row = last_draft(project, member, b.branch)
    if row is None:
        return None
    new = collect.commits_since(b, row.based_on_after_sha, row.created_at)
    return prompt.Previous(title=row.title, body=prompt.without_footer(row.body), new_commits=new)


def last_draft(project: Project, member, branch: str) -> MrDraft | None:
    rows = MrDraft.objects.filter(project=project, member=member, branch=branch)
    return rows.order_by("-created_at", "-id").first()


def stored_draft(project: Project, row: MrDraft) -> dict:
    """저장된 초안 한 줄 -> GET·PATCH 응답 (stale 포함)."""
    b = collect.collect(project, {row.branch}).get(row.branch)
    target = b.target_branch if b else project.default_branch
    data = draft_row(row, target, new_mr_url(project, row.branch), open_mr(project, b))
    # 초안을 만든 뒤 push가 더 쌓였나 (숨긴 push 포함, 마지막 push의 after_sha로 본다)
    data["stale"] = bool(b and b.last_after_sha and b.last_after_sha != row.based_on_after_sha)
    return data


class DraftView(APIView):
    """POST: [MR 메시지 만들기]·[다시 만들기] (LLM을 부름). GET: 마지막 초안 다시 보기.
    PATCH: [임시저장]. GET·PATCH는 LLM을 안 부른다."""

    @extend_schema(
        parameters=[PROJECT_HEADER], request=DraftRequestSerializer, responses={200: DraftSerializer}
    )
    def post(self, request):
        req = DraftRequestSerializer(data=request.data)
        req.is_valid(raise_exception=True)
        project = current_project(request)
        b = collect.branch_detail(project, req.validated_data["branch"])
        if b is None:
            raise NotFoundError(NO_PUSHES)

        picked = req.validated_data.get("issue_iid")  # 화면에서 고른 이슈가 브랜치 이름보다 먼저
        if "issue_iid" in req.validated_data and picked is None:
            b.issue = None  # 화면에서 [선택 안 함]. 브랜치 이름의 번호도 안 쓴다
        elif picked and picked != (b.issue or {}).get("iid"):
            b.issue = {"iid": picked, "title": None}

        # ① 사실 모으기 ② 템플릿·이슈 본문·(설정이 켜졌으면, 기본 켜짐) 코드 diff (GitLab, 실패해도 계속)
        # ③ 같은 브랜치에서 내가 만든 이전 초안과 그 뒤 커밋 (#32)
        # ④ 검색이 찾은 비슷한 지난 MR (#32, 검색 모듈이 있을 때만. 실패해도 계속)
        # ⑤ LLM ⑥ 근거 검사 ⑦ 조립 ⑧ 저장
        issue = gitlab.issue(b.issue["iid"], project) if b.issue else None
        opened = gitlab.open_issues(project)
        if b.issue and not is_open(b.issue["iid"], issue, opened):
            b.issue = issue = None  # 닫힌 이슈는 Closes에 안 쓰고 AI에도 안 보낸다. 사람이 열린 이슈에서 고른다
        send_diff = MrWriterSettings.load().send_code_diff
        diffs = gitlab.compare_diff(b.target_branch, b.branch, project) if send_diff else None
        issue_title = (issue or {}).get("title") or (b.issue or {}).get("title")
        past = similar.find(
            similar.query_for(b, issue_title), exclude_branch=b.branch, files=b.files, project_id=project.id
        )
        facts = prompt.Facts.of(
            b,
            issue,
            diffs,
            previous_draft(project, request.user.member, b),
            past,
            open_issues=opened,
        )
        template = gitlab.mr_template(project.default_branch, project)
        reply = llm.chat_json(prompt.build_messages(facts))
        draft = prompt.check_reply(reply.data, facts)
        body, sources = prompt.assemble(template, facts, draft)
        row = MrDraft.objects.create(
            project=project,
            member=request.user.member,
            branch=b.branch,
            issue_iid=facts.issue_iid,
            based_on_after_sha=b.last_after_sha or "",
            push_count=len(b.pushes),
            title=draft.title,
            body=body,
            sources=sources,
            sent_diff=bool(facts.diffs),  # 실제로 보냈을 때만 (못 읽었거나 다 걸러졌으면 false)
            past_mrs=[{"iid": m.iid, "title": m.title, "url": m.url} for m in past],
            suggested_issue=draft.suggested_issue,
            model=reply.model,
            tokens_used=reply.tokens,
        )
        return Response(draft_row(row, b.target_branch, new_mr_url(project, b.branch), open_mr(project, b)))

    @extend_schema(
        parameters=[
            OpenApiParameter("branch", str, required=True, description="소스 브랜치"),
            PROJECT_HEADER,
        ],
        responses={200: StoredDraftSerializer},
    )
    def get(self, request):
        branch = request.query_params.get("branch")
        if not branch:
            raise serializers.ValidationError({"branch": ["브랜치를 골라 주세요."]})
        project = current_project(request)
        row = last_draft(project, request.user.member, branch)
        if row is None:
            raise NotFoundError(NO_DRAFT)
        return Response(stored_draft(project, row))

    @extend_schema(
        parameters=[PROJECT_HEADER], request=DraftSaveSerializer, responses={200: StoredDraftSerializer}
    )
    def patch(self, request):
        """[임시저장]: 내 마지막 초안의 제목·본문을 화면에서 고친 내용으로 바꾼다. [다시 만들기]도 이걸 고쳐 쓴다."""
        req = DraftSaveSerializer(data=request.data)
        req.is_valid(raise_exception=True)
        project = current_project(request)
        row = last_draft(project, request.user.member, req.validated_data["branch"])
        if row is None:
            raise NotFoundError(NO_DRAFT)
        row.title, row.body = req.validated_data["title"], req.validated_data["body"]
        row.save(update_fields=["title", "body"])
        return Response(stored_draft(project, row))


@extend_schema(request=MrWriterSettingsSerializer, responses={200: MrWriterSettingsSerializer})
class MrWriterSettingsView(SingletonSettingsView):
    """MR 메시지 작성 설정. 지금은 코드 diff 보내기만 켜고 끌 수 있다. 모든 프로젝트에 같이 적용된다."""

    model = MrWriterSettings
    serializer_class = MrWriterSettingsSerializer

    def extra_save_fields(self, request) -> dict:
        return {"updated_by": request.user.member}
