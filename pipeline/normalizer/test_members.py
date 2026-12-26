"""팀원 표: DB 행 변환과 60초 다시 읽기 (DB 없이). 실제 DB 읽기는 README의 확인 절차로 본다."""

from members import Members, MembersSource

ROWS = [(1, "성현", "tjdgus1947", 32643, "tjdgus1947", ["sh@example.com"], True),
        (2, "은아", "dmsdk702", 32665, "dmsdk702", ["ea@example.com"], True)]


def test_from_db_rows_same_lookups_as_json():
    m = Members.from_db_rows(ROWS)
    assert m.by_gitlab("dmsdk702")["member_id"] == 2
    assert m.by_gitlab_id(32643) == 1
    assert m.by_mm("tjdgus1947")["member_id"] == 1
    assert m.by_email("EA@example.com")["member_id"] == 2  # 이메일은 대소문자 무시
    assert m.by_mm("bot")["member_id"] is None


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def test_refresh_picks_up_changed_mm_username():
    clock, rows = Clock(), [list(r) for r in ROWS]
    src = MembersSource(lambda: Members.from_db_rows(rows), refresh_seconds=60, clock=clock)
    rows[1][4] = "eunah_new"                     # 설정 화면에서 MM 아이디를 바꿈
    clock.t = 30
    assert src.get().by_mm("eunah_new")["member_id"] is None   # 60초 전에는 아직 옛 표
    clock.t = 61
    assert src.get().by_mm("eunah_new")["member_id"] == 2      # 다시 읽은 뒤 반영


def test_refresh_failure_keeps_last_table():
    clock, state = Clock(), {"fail": False}

    def loader():
        if state["fail"]:
            raise ConnectionError("db down")
        return Members.from_db_rows(ROWS)

    src = MembersSource(loader, refresh_seconds=60, clock=clock)
    state["fail"], clock.t = True, 61
    assert src.get().by_gitlab_id(32665) == 2    # DB가 죽어도 직전 표로 계속
