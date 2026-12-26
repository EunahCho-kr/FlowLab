import pytest

from items.presenters import strip_prefix


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("[질문] 여기 null이면?", "여기 null이면?"),
        ("  [제안]   이름을 바꾸면 어때요", "이름을 바꾸면 어때요"),
        # 정규화(comment_prefix)가 머리말로 인식하는 꾸밈은 여기서도 같이 뗀다
        ("**[질문]** 여기 null이면?", "여기 null이면?"),
        ("> __[필수]__ 꼭 고쳐 주세요", "꼭 고쳐 주세요"),
        # 머리말이 없으면 꾸밈도 그대로 둔다
        ("**굵게** 시작", "**굵게** 시작"),
        ("본문 [질문] 중간", "본문 [질문] 중간"),
        ("", ""),
    ],
)
def test_strip_prefix(text, want):
    assert strip_prefix(text) == want
