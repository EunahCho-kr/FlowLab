"""확장(리뷰어 필요 규칙) 테스트용 URL. v0.3에서 /api/settings/rules 라우트를 뺐지만 뷰는 남겨 둔다."""

from django.urls import path

from config.urls import urlpatterns as base
from members import views as mv

urlpatterns = [*base, path("api/settings/rules", mv.RuleSettingsView.as_view())]
