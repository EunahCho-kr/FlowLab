"""projects 비밀 값 다루기 (ERD v0.4 projects, ADR-002).

- 비교만 하는 값(GitLab 웹훅 secret, MM Outgoing 토큰)은 SHA-256 hex로 둔다. 수신 서비스는 받은 값을
  같은 방법으로 해시해서 비교한다 (pipeline/receiver).
- 꺼내 써야 하는 값(GitLab API 토큰, MM Incoming URL)은 Fernet으로 암호화한다. 키 = SECRETS_ENCRYPTION_KEY.
평문은 저장하지 않는다.

복사본 주의 (ERD 확인 필요 10): pipeline/backfill/projects.py에 hash·decrypt가 같은 방식으로 복사돼 있다
(백필·Airflow 주기 수집이 API 토큰을 푼다). 여기 방식을 바꾸면 그쪽도 같이 고친다.
"""

import hashlib
import hmac
import logging

from django.conf import settings

logger = logging.getLogger(__name__)


class SecretsKeyMissing(Exception):
    """SECRETS_ENCRYPTION_KEY가 없거나 Fernet 키 모양이 아님."""


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def matches(value: str, hashed: str | None) -> bool:
    return bool(hashed) and hmac.compare_digest(hash_secret(value), hashed)


def _fernet():
    from cryptography.fernet import Fernet

    key = settings.SECRETS_ENCRYPTION_KEY
    if not key:
        raise SecretsKeyMissing("SECRETS_ENCRYPTION_KEY가 없어서 토큰·URL을 저장할 수 없어요.")
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError) as e:
        raise SecretsKeyMissing("SECRETS_ENCRYPTION_KEY가 Fernet 키 모양이 아니에요.") from e


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str | None) -> str:
    """못 풀면(키 없음·키 바뀜·값 깨짐) 빈 문자열. 부르는 쪽은 "설정 안 됨"과 같게 다룬다."""
    if not token:
        return ""
    from cryptography.fernet import InvalidToken

    try:
        return _fernet().decrypt(token.encode()).decode()
    except (SecretsKeyMissing, InvalidToken) as e:
        logger.warning("projects 비밀 값을 풀지 못함: %s", e)
        return ""
