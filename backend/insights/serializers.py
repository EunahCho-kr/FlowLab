"""insights API 응답 모양 (API 명세 4.8). 뷰는 dict를 바로 돌려주고, 이 serializer들은 openapi.json 문서용이다."""

from rest_framework import serializers

GROUP_CHOICES = ["review", "comment", "merge", "issue"]


class SearchResultSerializer(serializers.Serializer):
    item_id = serializers.IntegerField()
    kind = serializers.CharField()
    group = serializers.ChoiceField(choices=GROUP_CHOICES)
    status = serializers.CharField()
    doc_kind = serializers.ChoiceField(choices=["thread", "mr", "issue", "mm"])
    score = serializers.FloatField()
    title_html = serializers.CharField(help_text="이스케이프한 제목. 검색어만 <mark>로 감싼다")
    snippet_html = serializers.CharField(allow_null=True, help_text="이스케이프한 본문 조각. 검색어만 <mark>로 감싼다")


class SearchSerializer(serializers.Serializer):
    query = serializers.CharField()
    matched_docs = serializers.IntegerField(help_text="검색어가 들어간 문서 수 (항목으로 바꾸기 전)")
    results = SearchResultSerializer(many=True)


class SimilarDocSerializer(serializers.Serializer):
    kind = serializers.CharField()
    title = serializers.CharField(allow_null=True)
    state = serializers.CharField(allow_null=True)
    prefix = serializers.CharField(allow_null=True)
    mr_iid = serializers.IntegerField(allow_null=True)
    issue_iid = serializers.IntegerField(allow_null=True)
    note_count = serializers.IntegerField()
    created_at = serializers.DateTimeField()
    keywords = serializers.ListField(child=serializers.CharField())
    url = serializers.CharField(allow_null=True)


class SimilarItemSerializer(serializers.Serializer):
    rank = serializers.IntegerField()
    score = serializers.FloatField()
    reasons = serializers.ListField(child=serializers.CharField())
    doc = SimilarDocSerializer()
    item_id = serializers.IntegerField(allow_null=True, help_text="그 문서에 붙은 항목 (없으면 null)")
    resolve_reply = serializers.CharField(allow_null=True, help_text="질문한 사람에게만: GitLab에 붙여 넣을 답글 문구")


class SimilarSerializer(serializers.Serializer):
    doc_key = serializers.CharField(allow_null=True)
    computed = serializers.BooleanField(help_text="추천을 계산한 적이 있는지")
    can_self_resolve = serializers.BooleanField()
    similar = SimilarItemSerializer(many=True)


class DayStatSerializer(serializers.Serializer):
    day = serializers.DateField()
    computed = serializers.BooleanField(help_text="false면 아직 계산 안 된 날 (숫자는 0)")
    opened = serializers.IntegerField()
    resolved = serializers.IntegerField()
    dismissed = serializers.IntegerField()
    gaps = serializers.IntegerField()
    activity = serializers.DictField(child=serializers.IntegerField(), help_text="그날 이벤트 종류별 건수")
    by_kind = serializers.DictField(child=serializers.DictField(),
                                    help_text="종류별 {opened, resolved, dismissed, gaps, median_resolve_minutes}")


class DailyStatsSerializer(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()
    kinds = serializers.ListField(child=serializers.CharField())
    days = DayStatSerializer(many=True)


class SuggestSerializer(serializers.Serializer):
    query = serializers.CharField()
    suggestions = serializers.ListField(child=serializers.CharField(), help_text="이 글자로 시작하는 제목·키워드 (최대 8개)")


class TotalsSerializer(serializers.Serializer):
    opened = serializers.IntegerField()
    resolved = serializers.IntegerField()
    dismissed = serializers.IntegerField()
    gaps = serializers.IntegerField()
    activity = serializers.IntegerField(help_text="기간 이벤트 건수 (activity 합)")


class MismatchSerializer(serializers.Serializer):
    day = serializers.DateField()
    computed = serializers.BooleanField()
    aggregated = serializers.IntegerField()
    source = serializers.IntegerField()


class CheckSerializer(serializers.Serializer):
    ok = serializers.BooleanField(help_text="기간 집계 건수 == 원본 events 건수")
    aggregated = serializers.IntegerField()
    source = serializers.IntegerField()
    mismatch_days = MismatchSerializer(many=True, help_text="다시 집계해야 할 날짜")


class PeriodSerializer(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()
    computed_days = serializers.IntegerField()
    totals = TotalsSerializer()
    daily = DayStatSerializer(many=True)
    check = CheckSerializer()


class ChangeSerializer(serializers.Serializer):
    current = serializers.IntegerField()
    previous = serializers.IntegerField()
    diff = serializers.IntegerField()
    rate = serializers.FloatField(allow_null=True, help_text="증감률 %. 지난 기간이 0이면 null")


class CompareSerializer(serializers.Serializer):
    days = serializers.IntegerField()
    current = PeriodSerializer()
    previous = PeriodSerializer()
    change = serializers.DictField(child=ChangeSerializer(), help_text="opened · resolved · dismissed · gaps · activity")


class FileDaySerializer(serializers.Serializer):
    day = serializers.DateField()
    commits = serializers.IntegerField()
    code_comments = serializers.IntegerField()


class FileTrendSerializer(serializers.Serializer):
    path = serializers.CharField()
    commits = serializers.IntegerField()
    code_comments = serializers.IntegerField()
    authors = serializers.IntegerField()
    score = serializers.FloatField()
    daily = FileDaySerializer(many=True)


class FileTrendsSerializer(serializers.Serializer):
    end_day = serializers.DateField(allow_null=True)
    files = FileTrendSerializer(many=True)


class StageSerializer(serializers.Serializer):
    key = serializers.ChoiceField(choices=["events", "docs", "search", "recommend", "hdfs"])
    label = serializers.CharField()
    count = serializers.IntegerField(allow_null=True)
    latest_at = serializers.DateTimeField(allow_null=True)
    day = serializers.DateField(required=False, allow_null=True)


class RunSerializer(serializers.Serializer):
    stage = serializers.CharField()
    target_day = serializers.DateField(allow_null=True)
    source_count = serializers.IntegerField(allow_null=True)
    written_count = serializers.IntegerField(allow_null=True)
    ok = serializers.BooleanField()
    message = serializers.CharField(allow_null=True)
    finished_at = serializers.DateTimeField()
    project_id = serializers.IntegerField(allow_null=True, help_text="없으면 전체(모든 프로젝트) 줄")


class PipelineStatusSerializer(serializers.Serializer):
    stages = StageSerializer(many=True)
    latest_webhook_at = serializers.DateTimeField(allow_null=True)
    latest_backfill_at = serializers.DateTimeField(allow_null=True)
    embedding_missing = serializers.IntegerField()
    keywords_missing = serializers.IntegerField()
    search_matches_docs = serializers.BooleanField(allow_null=True, help_text="색인 건수 == 문서 건수. 검색 서버가 꺼져 있으면 null")
    runs = RunSerializer(many=True)
