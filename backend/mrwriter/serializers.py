"""MR 메시지 작성 응답 모양 (API 명세 4.5). collect.Branch를 명세의 JSON으로 바꾼다."""

from rest_framework import serializers

from items.presenters import iso

from .collect import Branch, Push
from .models import MrWriterSettings
from .prompt import normalize_sources

SHORT_SHA = 7


class IssueSerializer(serializers.Serializer):
    iid = serializers.IntegerField()
    title = serializers.CharField(allow_null=True)


class OpenIssueListSerializer(serializers.Serializer):
    issues = IssueSerializer(many=True)


class MrSerializer(serializers.Serializer):
    iid = serializers.IntegerField()
    draft = serializers.BooleanField()
    # 정규화가 MR 본문을 안 실어서 아직 모른다 (설계 결정: 칸은 두고 null)
    description_empty = serializers.BooleanField(allow_null=True)


class BranchSerializer(serializers.Serializer):
    branch = serializers.CharField()
    push_count = serializers.IntegerField()
    commit_count = serializers.IntegerField()
    last_pushed_at = serializers.CharField()
    issue = IssueSerializer(allow_null=True)
    mr = MrSerializer(allow_null=True)


class BranchListSerializer(serializers.Serializer):
    branches = BranchSerializer(many=True)


class CommitSerializer(serializers.Serializer):
    sha = serializers.CharField()
    message = serializers.CharField()


class PushSerializer(serializers.Serializer):
    seq = serializers.IntegerField()
    pushed_at = serializers.CharField()
    commits = CommitSerializer(many=True)
    files = serializers.ListField(child=serializers.CharField())


class BranchPushesSerializer(serializers.Serializer):
    branch = serializers.CharField()
    issue = IssueSerializer(allow_null=True)
    target_branch = serializers.CharField()
    commit_count = serializers.IntegerField()
    file_count = serializers.IntegerField()
    pushes = PushSerializer(many=True)


def mr_summary(b: Branch) -> dict | None:
    if not b.mr or b.mr.get("iid") is None:
        return None
    return {"iid": b.mr["iid"], "draft": bool(b.mr.get("draft")), "description_empty": None}


def branch_row(b: Branch) -> dict:
    return {
        "branch": b.branch,
        "push_count": len(b.pushes),
        "commit_count": len(b.commits),
        "last_pushed_at": iso(b.last_pushed_at),
        "issue": b.issue,
        "mr": mr_summary(b),
    }


def push_row(p: Push) -> dict:
    return {
        "seq": p.seq,
        "pushed_at": iso(p.pushed_at),
        "commits": [{"sha": c.sha[:SHORT_SHA], "message": c.subject} for c in p.commits],
        "files": p.files,
    }


def branch_pushes(b: Branch) -> dict:
    return {
        "branch": b.branch,
        "issue": b.issue,
        "target_branch": b.target_branch,
        "commit_count": len(b.commits),
        "file_count": len(b.files),
        "pushes": [push_row(p) for p in b.pushes],
    }


class DraftRequestSerializer(serializers.Serializer):
    branch = serializers.CharField(max_length=200)
    issue_iid = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        help_text="화면에서 고른 관련 이슈. 칸이 없으면 브랜치 이름의 이슈 번호를 쓰고, null이면 이슈 없이 만든다(선택 안 함)",
    )


class DraftSaveSerializer(serializers.Serializer):
    """[임시저장]: 화면에서 고친 제목·본문. 본문은 줄바꿈·들여쓰기까지 그대로 둔다."""

    branch = serializers.CharField(max_length=200)
    title = serializers.CharField(max_length=300)
    body = serializers.CharField(allow_blank=True, trim_whitespace=False)


class SourceSerializer(serializers.Serializer):
    """본문 한 줄(작업 묶음·리뷰 포인트·Closes)이 어디서 나왔나. #32부터 refs가 종류별 묶음이다."""

    section = serializers.CharField(
        allow_null=True, help_text="관련 이슈 · 작업 내용 · 리뷰 포인트. #32 전 초안은 null"
    )
    text = serializers.CharField()
    refs = serializers.DictField(
        child=serializers.ListField(child=serializers.CharField()),
        help_text='{"commit": [sha 7자리], "file": [경로], "issue": ["#18"], "mr": ["!12"], '
        '"branch": [브랜치]} 중 있는 것만. mr은 검색이 찾은 비슷한 지난 MR',
    )


class PastMrSerializer(serializers.Serializer):
    iid = serializers.IntegerField()
    title = serializers.CharField()
    url = serializers.CharField(allow_null=True)


class OpenMrSerializer(serializers.Serializer):
    iid = serializers.IntegerField()
    url = serializers.CharField()


class DraftSerializer(serializers.Serializer):
    branch = serializers.CharField()
    target_branch = serializers.CharField()
    title = serializers.CharField()
    body = serializers.CharField()
    sources = SourceSerializer(many=True)
    based_on_pushes = serializers.IntegerField()
    sent_diff = serializers.BooleanField(help_text="이 초안을 만들 때 코드 diff를 AI에 보냈는지")
    past_mrs = PastMrSerializer(
        many=True,
        help_text="검색이 찾아 AI에 보낸 비슷한 지난 MR (머지된 것). 인용됐으면 sources refs.mr에도 있다",
    )
    suggested_issue = IssueSerializer(
        allow_null=True, help_text="AI가 열린 이슈 중에서 추천한 관련 이슈. 본문에는 안 넣는다"
    )
    created_at = serializers.CharField()
    gitlab_new_mr_url = serializers.CharField()
    open_mr = OpenMrSerializer(
        allow_null=True, help_text="이 브랜치로 이미 열려 있는 MR. 있으면 화면이 새 MR 대신 여기로 보낸다"
    )


class StoredDraftSerializer(DraftSerializer):
    stale = serializers.BooleanField()


def draft_row(d, target_branch: str, new_mr_url: str, open_mr: dict | None) -> dict:
    """mr_drafts 한 줄 -> POST 응답 모양."""
    return {
        "branch": d.branch,
        "target_branch": target_branch,
        "title": d.title,
        "body": d.body,
        "sources": normalize_sources(d.sources),
        "based_on_pushes": d.push_count,
        "sent_diff": d.sent_diff,
        "past_mrs": d.past_mrs,
        "suggested_issue": d.suggested_issue,
        "created_at": iso(d.created_at),
        "gitlab_new_mr_url": new_mr_url,
        "open_mr": open_mr,
    }


class MrWriterSettingsSerializer(serializers.ModelSerializer):
    """send_code_diff만 바꿀 수 있다. 나머지는 코드에 고정된 값을 보여 주기만 한다 (API 명세 4.7)."""

    template_path = serializers.SerializerMethodField()
    title_prefixes = serializers.SerializerMethodField()
    send_commit_messages = serializers.SerializerMethodField()
    send_file_names = serializers.SerializerMethodField()
    send_issue_text = serializers.SerializerMethodField()
    send_previous_draft = serializers.SerializerMethodField()  # 같은 브랜치의 이전 초안 (#32)

    class Meta:
        model = MrWriterSettings
        fields = [
            "template_path",
            "title_prefixes",
            "send_commit_messages",
            "send_file_names",
            "send_issue_text",
            "send_previous_draft",
            "send_code_diff",
        ]

    def get_template_path(self, _) -> str:
        from .gitlab import TEMPLATE_PATH

        return TEMPLATE_PATH

    def get_title_prefixes(self, _) -> list[str]:
        from .prompt import TITLE_PREFIXES

        return list(TITLE_PREFIXES)

    def get_send_commit_messages(self, _) -> bool:
        return True

    def get_send_file_names(self, _) -> bool:
        return True

    def get_send_issue_text(self, _) -> bool:
        return True

    def get_send_previous_draft(self, _) -> bool:
        return True
