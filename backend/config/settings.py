"""Django 설정. 값은 전부 환경변수에서 읽는다(.env.example 참고)."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or "dev-only-not-secret"
DEBUG = os.environ.get("DJANGO_DEBUG", "false").lower() == "true"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,backend").split(",")
CSRF_TRUSTED_ORIGINS = [
    o for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "http://localhost:5173").split(",") if o
]

INSTALLED_APPS = [
    "django.contrib.admin",  # 프로젝트 등록 (/admin, ADR-002)
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "members",
    "items",
    "notifier",
    "schedules",
    "progress",
    "mrwriter",
    "insights",  # 검색·추천·집계·파이프라인 상태 (파이프라인 테이블은 읽기만)
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # /static (관리자 화면 CSS)
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
]

ROOT_URLCONF = "config.urls"
CSRF_FAILURE_VIEW = "config.views.csrf_failure"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

# POSTGRES_HOST가 없으면 sqlite (로컬 테스트용). compose에서는 항상 postgres
if os.environ.get("POSTGRES_HOST"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": os.environ["POSTGRES_HOST"],
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
            "NAME": os.environ.get("POSTGRES_DB", "sotong"),
            "USER": os.environ.get("POSTGRES_USER", "sotong"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        }
    }
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "UTC"  # 저장·전송은 UTC. 조용한 시간만 한국 시간(QUIET_HOURS_TZ)
USE_I18N = True
USE_TZ = True
QUIET_HOURS_TZ = "Asia/Seoul"

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"  # Dockerfile이 collectstatic으로 채운다

# GitLab 프로젝트. v0.4(ADR-002)부터 프로젝트는 여러 개이고 비밀 값은 projects 행에 있다.
# 아래 프로젝트 값은 load_config가 "처음 프로젝트 하나"를 만들 때 쓰고, 그 프로젝트 칸이 비었을 때 대신 쓴다.
# 요청 헤더(X-Project-Id)가 없을 때의 기본 프로젝트이기도 하다 (members/projects.py)
GITLAB_BASE_URL = os.environ.get("GITLAB_BASE_URL", "https://lab.ssafy.com")
GITLAB_PROJECT_ID = int(os.environ.get("GITLAB_PROJECT_ID", "0") or 0)
GITLAB_PROJECT_PATH = os.environ.get("GITLAB_PROJECT_PATH", "tjdgus1947/final-pjt")
# GitLab REST API 토큰 (read_api). 팀 현황 MVP 진행 막대가 마일스톤을 조회한다. 비어 있으면 빈 목록
GITLAB_API_TOKEN = os.environ.get("GITLAB_API_TOKEN", "").strip()
# MR 메시지 작성(AI). SSAFY GMS(OpenAI 호환). 키가 비어 있으면 초안 만들기가 503
GMS_KEY = os.environ.get("GMS_KEY", "").strip()
GMS_BASE_URL = os.environ.get("GMS_BASE_URL", "https://gms.ssafy.io/gmsapi/api.openai.com/v1").rstrip("/")
LLM_MODEL = os.environ.get("LLM_MODEL", "gpt-5.4-mini")
# MR 메시지 작성이 근거로 쓸 "비슷한 지난 MR" 검색 함수의 경로 (#32, F1306 → F1308).
# 비우면 찾지 않는다. 함수 모양은 mrwriter/similar.py
MRWRITER_SEARCH_MRS = "insights.search.search_mrs"
CONFIG_DIR = os.environ.get("CONFIG_DIR", str(BASE_DIR.parent / "config"))

# 검색 서버 (현황 검색·파이프라인 상태). Airflow sotong_search가 색인한다
ES_URL = os.environ.get("ES_URL", "http://elasticsearch:9200")

# 처음 프로젝트의 웹훅 값 (load_config가 projects 행에 해시로 넣는다. 수신 서비스도 아직 이 값을 읽는다)
GITLAB_WEBHOOK_TOKEN = os.environ.get("GITLAB_WEBHOOK_TOKEN", "").strip()
MM_OUTGOING_TOKEN = os.environ.get("MM_OUTGOING_TOKEN", "").strip()
MM_CHANNEL_ID = os.environ.get("MM_CHANNEL_ID", "").strip()
MM_CHANNEL_NAME = os.environ.get("MM_CHANNEL_NAME", "").strip()
# projects의 API 토큰·Incoming URL을 암호화하는 Fernet 키. 비어 있으면 그 두 값을 저장할 수 없다
SECRETS_ENCRYPTION_KEY = os.environ.get("SECRETS_ENCRYPTION_KEY", "").strip()

# 알림 서비스(run_notifier)가 gaps.events를 읽는 곳
KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "")
# 처음 프로젝트 MM Incoming 웹훅. v0.4부터 알림은 항목 프로젝트의 projects 행 URL로 가고,
# 처음 프로젝트 칸이 비었으면 이 값
MM_INCOMING_WEBHOOK_URL = os.environ.get("MM_INCOMING_WEBHOOK_URL", "")
# 알림의 [대시보드에서 답하기] 링크 앞부분 (예: http://localhost:5173). 비어 있으면 링크 없이 보낸다
FRONTEND_BASE_URL = os.environ.get("FRONTEND_BASE_URL", "")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["config.auth.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["config.auth.IsMember"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "config.exceptions.exception_handler",
    "UNAUTHENTICATED_USER": None,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "FlowLab API",
    "VERSION": "0.4.0",  # API 명세서 판과 맞춘다
    "SERVE_INCLUDE_SCHEMA": False,
    "ENUM_NAME_OVERRIDES": {
        "RuleSubtypeEnum": "members.models.Subtype",
        "ItemSubtypeEnum": "items.models.ItemSubtype",
    },
}
