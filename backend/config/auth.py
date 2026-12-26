from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework import authentication, permissions


class SessionAuthentication(authentication.SessionAuthentication):
    """세션 인증. 로그인 안 했으면 403이 아니라 401을 돌려주려고 헤더 값을 준다."""

    def authenticate_header(self, request):
        return "Session"


class IsMember(permissions.BasePermission):
    """로그인했고 팀원(members 행)과 연결된 계정만 통과."""

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and hasattr(user, "member"))


class SessionAuthenticationScheme(OpenApiAuthenticationExtension):
    """openapi.json에 세션 쿠키 인증을 적는다."""

    target_class = "config.auth.SessionAuthentication"
    name = "cookieAuth"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "cookie", "name": "sessionid"}
