"""항목 조회 API (API 명세서 v0.4 4.1 나의 현황 · 4.2 팀 현황 · 4.6 항목 상세).

목록은 고른 프로젝트(X-Project-Id) 기준이다. 상세는 항목의 프로젝트로 권한을 본다(그 프로젝트 팀원만).

항목은 읽기만 한다. 닫는 건 GitLab이고 상태는 Flink가 바꾼다.
확장 kind(mm · unassigned · change)는 DB에 있어도 내려주지 않는다.
"""

from datetime import timedelta

from django.db.models import Case, IntegerField, Prefetch, Q, Value, When
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from members.models import ROLES_PREFETCH, Member
from members.projects import PROJECT_HEADER, current_project, my_projects
from notifier.models import SentNotification

from . import presenters, threads
from .models import GROUP, GROUPS, MVP_KINDS, Item, ItemRecipient, Status
from .serializers import (
    ClosedItemSerializer,
    ItemDetailSerializer,
    ItemSerializer,
    MeItemsSerializer,
    TeamItemsSerializer,
)

RECENTLY_CLOSED_HOURS = 24


def item_qs():
    """MVP 항목 + 응답에 필요한 것을 한 번에 가져온다 (N+1 방지)."""
    return (
        Item.objects.filter(kind__in=MVP_KINDS)
        .select_related("project", "actor_member", "resolved_by_member")
        .prefetch_related(
            f"actor_member__{ROLES_PREFETCH}",
            f"resolved_by_member__{ROLES_PREFETCH}",
            Prefetch(
                "recipients",
                queryset=ItemRecipient.objects.select_related("member")
                .prefetch_related(f"member__{ROLES_PREFETCH}")
                .order_by("id"),
            ),
        )
    )


def visible_items(qs, member):
    """내가 팀원인 프로젝트의 항목만. 남의 프로젝트 항목은 없는 것처럼 404."""
    return qs.filter(project__in=my_projects(member))


def gap_first(qs):
    """정체 먼저, 그 안에서 오래된 순."""
    first = Case(When(status=Status.GAP, then=Value(0)), default=Value(1), output_field=IntegerField())
    return qs.annotate(gap_first=first).order_by("gap_first", "changed_at", "id")


def pending_to(member) -> Q:
    # 한 Q 안의 조건은 같은 recipients 행에 걸린다 (빠지지 않은 나)
    return Q(
        recipients__member=member,
        recipients__acknowledged_at__isnull=True,
        recipients__dismissed_at__isnull=True,
    )


def group_counts(items) -> dict:
    counts = {g: 0 for g in GROUPS}
    for i in items:
        counts[GROUP[i.kind]] += 1
    return {"all": sum(counts.values()), **counts}


class MeItemsView(APIView):
    @extend_schema(
        parameters=[OpenApiParameter("group", str, enum=GROUPS, required=False), PROJECT_HEADER],
        responses={200: MeItemsSerializer},
    )
    def get(self, request):
        me = request.user.member
        project = current_project(request)
        grp = request.query_params.get("group")
        if grp is not None and grp not in GROUPS:
            raise serializers.ValidationError({"group": [f"{', '.join(GROUPS)} 중 하나여야 해요."]})

        open_items = gap_first(item_qs().filter(project=project, status__in=presenters.OPEN))
        received_ids = Item.objects.filter(pending_to(me)).values("id")
        received = list(open_items.filter(id__in=received_ids))
        # 자기 자신에게 보낸 요청은 Flink가 안 만들지만, 혹시 있으면 받은 것에만 둔다
        sent = list(open_items.filter(actor_member=me).exclude(id__in=received_ids))
        # group 필터와 상관없이 전체
        counts = {"received": group_counts(received), "sent": group_counts(sent)}
        if grp:
            received = [i for i in received if GROUP[i.kind] == grp]
            sent = [i for i in sent if GROUP[i.kind] == grp]

        since = timezone.now() - timedelta(hours=RECENTLY_CLOSED_HOURS)
        closed = (
            item_qs()
            .filter(project=project, status__in=presenters.CLOSED, resolved_at__gte=since)
            .filter(id__in=Item.objects.filter(Q(recipients__member=me) | Q(actor_member=me)).values("id"))
            .order_by("-resolved_at", "-id")
        )

        ctx = {"viewer": me, "project_id": project.id, "note_ids": threads.first_note_ids(received + sent)}
        return Response(
            {
                "counts": counts,
                "received": ItemSerializer(received, many=True, context=ctx).data,
                "sent": ItemSerializer(sent, many=True, context=ctx).data,
                "recently_closed": ClosedItemSerializer(closed, many=True, context={"viewer": me}).data,
            }
        )


class TeamItemsView(APIView):
    """고른 프로젝트의 팀원마다 지금 그 사람 차례인 것 (받은 것)."""

    @extend_schema(
        parameters=[OpenApiParameter("member_id", int, required=False), PROJECT_HEADER],
        responses={200: TeamItemsSerializer},
    )
    def get(self, request):
        me = request.user.member
        project = current_project(request)
        raw = request.query_params.get("member_id")
        if raw is not None and not raw.isdigit():
            raise serializers.ValidationError({"member_id": ["숫자여야 해요."]})

        members = list(
            Member.objects.filter(is_active=True, project_members__project=project)
            .prefetch_related(ROLES_PREFETCH)
        )
        members.sort(key=lambda m: (m.id != me.id, m.name, m.id))  # 로그인한 사람 먼저, 나머지는 이름순
        if raw is not None and int(raw) not in {m.id for m in members}:
            raise serializers.ValidationError({"member_id": ["활성 팀원이 아니에요."]})

        open_items = list(gap_first(item_qs().filter(project=project, status__in=presenters.OPEN)))
        by_member: dict[int, list] = {m.id: [] for m in members}
        for item in open_items:
            for r in presenters.pending_recipients(item):
                if r.member_id in by_member:
                    by_member[r.member_id].append(item)

        member_counts = {str(m.id): len(by_member[m.id]) for m in members}
        member_counts = {"all": sum(member_counts.values()), **member_counts}  # 필터와 상관없이 전체

        shown = [m for m in members if raw is None or m.id == int(raw)]
        ctx = {
            "viewer": me,
            "project_id": project.id,
            "note_ids": threads.first_note_ids([i for m in shown for i in by_member[m.id]]),
        }
        rows = []
        for m in shown:
            items = by_member[m.id]
            rows.append(
                {
                    "member": m,
                    "counts": {
                        "gap": sum(i.status == Status.GAP for i in items),
                        "waiting": sum(i.status == Status.WAITING for i in items),
                    },
                    "items": items,
                }
            )
        body = TeamItemsSerializer({"members": rows, "member_counts": member_counts}, context=ctx).data
        return Response(body)


class ItemDetailView(APIView):
    """닫힌 항목도 연다 (MM 링크로 들어오는 경우). 헤더가 아니라 항목의 프로젝트로 권한을 본다."""

    @extend_schema(responses={200: ItemDetailSerializer})
    def get(self, request, item_id: int):
        item = get_object_or_404(visible_items(item_qs(), request.user.member), pk=item_id)
        notes = threads.notes_for([item])
        ctx = {
            "viewer": request.user.member,
            "note_ids": threads.first_note_ids([item], notes),
            "thread": threads.thread(item, notes),
            "mr_comments": threads.mr_comments(item),
            "notifications": SentNotification.objects.filter(item_key=item.item_key).order_by("created_at"),
        }
        return Response(ItemDetailSerializer(item, context=ctx).data)
