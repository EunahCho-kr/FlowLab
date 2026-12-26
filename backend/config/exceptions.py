"""에러 응답을 { "error": { "code", "message", "details" } } 하나로 통일한다 (API 명세서 1장)."""

import logging

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response

logger = logging.getLogger(__name__)


class ApiError(exceptions.APIException):
    """명세서 code를 그대로 쓰는 에러. 하위 클래스에서 status_code·code·message만 바꾼다."""

    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    code = "internal_error"
    default_detail = "서버에서 문제가 생겼어요. 잠시 후 다시 시도해 주세요."

    def __init__(self, message: str | None = None, details=None):
        super().__init__(message or self.default_detail)
        self.details = details


class Forbidden(ApiError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "forbidden"
    default_detail = "권한이 없어요."


class NotFoundError(ApiError):
    """404에 화면에 띄울 문장을 따로 줄 때. 문장이 필요 없으면 DRF NotFound("찾을 수 없어요.")."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"
    default_detail = "찾을 수 없어요."


class MMPostFailed(ApiError):
    status_code = status.HTTP_502_BAD_GATEWAY
    code = "mm_post_failed"
    default_detail = "Mattermost에 메시지를 올리지 못했어요."


class AiTimeout(ApiError):
    """(확장) MR 메시지 작성의 AI 응답이 30초를 넘음."""

    status_code = status.HTTP_504_GATEWAY_TIMEOUT
    code = "ai_timeout"
    default_detail = "AI 응답이 너무 오래 걸려요. 다시 시도해 주세요."


class AiUnavailable(ApiError):
    """(확장) LLM 키(GMS_KEY)가 없음."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "ai_unavailable"
    default_detail = "AI가 연결되지 않았어요. 관리자에게 GMS 키 설정을 부탁해 주세요."


class AiError(ApiError):
    """(확장) LLM이 에러를 돌려주거나 알아볼 수 없는 답을 줌."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "ai_error"
    default_detail = "AI가 초안을 만들지 못했어요. 잠시 후 다시 시도해 주세요."


def _error(code: str, message: str, details, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message, "details": details}}, status=http_status)


def exception_handler(exc, context):
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    if isinstance(exc, ApiError):
        return _error(exc.code, str(exc.detail), exc.details, exc.status_code)
    if isinstance(exc, exceptions.ValidationError):
        return _error(
            "validation_error", "입력값을 다시 확인해 주세요.", exc.detail, status.HTTP_400_BAD_REQUEST
        )
    if isinstance(exc, (exceptions.NotAuthenticated, exceptions.AuthenticationFailed)):
        return _error("not_authenticated", "로그인이 필요해요.", None, status.HTTP_401_UNAUTHORIZED)
    if isinstance(exc, exceptions.PermissionDenied):
        # CSRF 실패도 여기로 온다
        return _error("forbidden", str(exc.detail), None, status.HTTP_403_FORBIDDEN)
    if isinstance(exc, exceptions.NotFound):
        return _error("not_found", "찾을 수 없어요.", None, status.HTTP_404_NOT_FOUND)
    if isinstance(exc, exceptions.APIException):
        # 405, 415, 429 같은 나머지 DRF 에러
        return _error(exc.default_code, str(exc.detail), None, exc.status_code)

    logger.exception("처리하지 못한 에러", exc_info=exc)
    return _error("internal_error", ApiError.default_detail, None, status.HTTP_500_INTERNAL_SERVER_ERROR)
