import pytest

import gap_logic as gl

ALL_KINDS = {"review", "comment", "merge", "issue", "issue_comment", "mm", "unassigned", "change"}


@pytest.fixture(autouse=True)
def all_kinds(monkeypatch):
    """확장 kind(mm·unassigned·change)도 로직은 살아 있으니 테스트에서는 켠다.
    기본값(MVP 5종)은 test_extension_kinds_off_by_default에서 따로 본다."""
    monkeypatch.setattr(gl, "ENABLED_KINDS", set(ALL_KINDS))
