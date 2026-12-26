from django.http import JsonResponse


def csrf_failure(request, reason=""):
    """CSRF 검증 실패도 공통 에러 형식으로 돌려준다 (Django 기본은 HTML 페이지)."""
    return JsonResponse(
        {
            "error": {
                "code": "forbidden",
                "message": "보안 토큰이 없거나 만료됐어요. 새로고침 후 다시 시도해 주세요.",
                "details": None,
            }
        },
        status=403,
        json_dumps_params={"ensure_ascii": False},
    )
