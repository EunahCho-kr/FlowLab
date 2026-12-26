from django.contrib import admin
from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from insights import views as nv
from items import views as iv
from members import views as mv
from mrwriter import views as wv
from progress import views as pv
from schedules import views as sv

urlpatterns = [
    path("api/auth/csrf", mv.CsrfView.as_view()),
    path("api/auth/login", mv.LoginView.as_view()),
    path("api/auth/logout", mv.LogoutView.as_view()),
    path("api/me", mv.MeView.as_view()),
    path("api/projects", mv.ProjectsView.as_view()),
    path("api/me/items", iv.MeItemsView.as_view()),
    path("api/team/items", iv.TeamItemsView.as_view()),
    path("api/items/<int:item_id>", iv.ItemDetailView.as_view()),
    path("api/items/<int:item_id>/similar", nv.SimilarView.as_view()),
    path("api/search", nv.SearchView.as_view()),
    path("api/search/suggest", nv.SuggestView.as_view()),
    path("api/stats/daily", nv.DailyStatsView.as_view()),
    path("api/stats/compare", nv.CompareView.as_view()),
    path("api/stats/files", nv.FileTrendsView.as_view()),
    path("api/pipeline/status", nv.PipelineStatusView.as_view()),
    path("api/progress/milestones", pv.MilestonesView.as_view()),
    path("api/mr-writer/branches", wv.BranchListView.as_view()),
    # 브랜치 이름에 /가 들어가서(feature/18-…) path 변환기. %2F는 서버가 /로 풀어서 넘긴다
    path("api/mr-writer/branches/<path:branch>/pushes", wv.BranchPushesView.as_view()),
    path("api/mr-writer/issues", wv.OpenIssuesView.as_view()),
    path("api/mr-writer/drafts", wv.DraftView.as_view()),
    path("api/schedules", sv.ScheduleListView.as_view()),
    path("api/schedules/<int:schedule_id>", sv.ScheduleDetailView.as_view()),
    path("api/settings/members", mv.MemberSettingsView.as_view()),
    # /api/settings/rules(리뷰어 필요 규칙)는 확장 때 다시 연다 (API 명세 v0.3 3장).
    # 뷰는 members/views.py에 남아 있다
    path("api/settings/thresholds", mv.ThresholdSettingsView.as_view()),
    path("api/settings/notifications", mv.NotificationSettingsView.as_view()),
    path("api/settings/connections", mv.ConnectionsView.as_view()),
    path("api/settings/mr-writer", wv.MrWriterSettingsView.as_view()),
    path("admin/", admin.site.urls),  # 프로젝트 등록 (ADR-002)
    path("api/schema", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs", SpectacularSwaggerView.as_view(url_name="schema")),
]
