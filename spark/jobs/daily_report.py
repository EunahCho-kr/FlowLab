"""팀 소통 일지 (명세 F1304). 인자: 날짜(YYYY-MM-DD, 서울).

HDFS에 적재한 그 날짜 파티션(events·items)만 읽어서 집계하고, daily_stats에 그 날짜 행을 통째로 바꿔 넣는다.
  kind별(review·comment·issue_comment·merge·issue): 열림 · 해결 · 관련 없음 · 정체 · 해결까지 걸린 시간 중앙값
  all: 위 합계 + 그날 이벤트 종류별 건수(activity)
데이터가 없는 종류도 0으로 넣는다 (차트의 칸이 비지 않게). 활동이 없는 활성 프로젝트도 0 줄이 생긴다
(v0.4: 프로젝트 목록은 projects의 활성 행).
대조: activity 합계 == HDFS 이벤트 건수, opened 합계 == HDFS 항목(MVP 5종) 중 그날 열린 것.
"""

import json
import sys

from pyspark.sql import functions as F

import sj_common as c

KINDS = ["review", "comment", "issue_comment", "merge", "issue"]


def on_day(col, day_s):
    return F.to_date(col) == F.lit(day_s)  # 세션 시간대가 서울이라 to_date가 서울 날짜


def aggregate(sp, day_s, project_ids):
    """(행 목록, 이벤트 건수, 그날 열린 항목 건수)"""
    ev_path, it_path = f"{c.RAW_EVENTS}/dt={day_s}", f"{c.RAW_ITEMS}/dt={day_s}"
    events = sp.read.parquet(ev_path) if c.path_exists(sp, ev_path) else None
    items = sp.read.parquet(it_path) if c.path_exists(sp, it_path) else None

    activity, n_events = {}, 0
    if events is not None:
        for r in events.groupBy("project_id", "event_type").count().collect():
            activity.setdefault(r["project_id"], {})[r["event_type"]] = r["count"]
            n_events += r["count"]

    per_kind, n_opened = {}, 0
    if items is not None:
        # 화면에 나오는 MVP 5종만 센다. 예전 판정 규칙(v1·확장)의 change·mm·unassigned 행은 뺀다
        # (12/18: 이걸 같이 세서 "열린 항목 = opened 합계" 대조가 어긋났다)
        items = items.where(F.col("kind").isin(KINDS))
        mins = (F.col("resolved_at").cast("long") - F.col("changed_at").cast("long")) / 60
        agg = (items.groupBy("project_id", "kind").agg(
            F.sum(on_day(F.col("changed_at"), day_s).cast("int")).alias("opened"),
            F.sum((on_day(F.col("resolved_at"), day_s) & (F.col("status") == "resolved")).cast("int")).alias("resolved"),
            F.sum((on_day(F.col("resolved_at"), day_s) & (F.col("status") == "dismissed")).cast("int")).alias("dismissed"),
            F.sum(on_day(F.col("gap_at"), day_s).cast("int")).alias("gaps"),
            F.percentile_approx(F.when(on_day(F.col("resolved_at"), day_s) & (F.col("status") == "resolved"), mins),
                                0.5).alias("median"),
        ))
        for r in agg.collect():
            per_kind[(r["project_id"], r["kind"])] = r
            n_opened += r["opened"] or 0

    rows = []
    for p in sorted(set(project_ids) | set(activity) | {k[0] for k in per_kind}):
        tot = {"opened": 0, "resolved": 0, "dismissed": 0, "gaps": 0}
        for kind in KINDS:
            r = per_kind.get((p, kind))
            vals = {k: int((r[k] if r else 0) or 0) for k in tot}
            for k in tot:
                tot[k] += vals[k]
            med = float(r["median"]) if r and r["median"] is not None else None
            rows.append((day_s, p, kind, vals["opened"], vals["resolved"], vals["dismissed"], vals["gaps"], med, "{}"))
        rows.append((day_s, p, "all", tot["opened"], tot["resolved"], tot["dismissed"], tot["gaps"], None,
                     json.dumps(activity.get(p, {}), ensure_ascii=False)))
    return rows, n_events, n_opened


def save(day, rows):
    with c.pg() as conn, conn.transaction():
        conn.execute("DELETE FROM daily_stats WHERE day = %s", (day,))  # 같은 날짜를 다시 돌려도 겹치지 않게
        for r in rows:
            conn.execute("""INSERT INTO daily_stats (day, project_id, kind, opened, resolved, dismissed, gaps,
                                                     median_resolve_minutes, activity, computed_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, now())""", r)


def active_project_ids() -> list[int]:
    return c.active_project_ids()


def main(day_s: str):
    started, day = c.now(), c.parse_day(day_s)
    project_ids = active_project_ids()
    sp = c.spark(f"daily_report {day_s}")
    rows, n_events, n_opened = aggregate(sp, day_s, project_ids)
    sp.stop()
    save(day, rows)
    act_total = sum(sum(json.loads(r[8]).values()) for r in rows if r[2] == "all")
    opened_total = sum(r[3] for r in rows if r[2] == "all")
    ok = act_total == n_events and opened_total == n_opened
    msg = f"이벤트 {n_events} = activity {act_total}, 열린 항목 {n_opened} = opened {opened_total}, 행 {len(rows)}"
    c.record_run("daily_report", day, n_events, act_total, ok, msg, started)
    for r in rows:  # 프로젝트마다 (all 줄 하나씩)
        if r[2] == "all":
            act_p = sum(json.loads(r[8]).values())
            c.record_run("daily_report", day, act_p, act_p, ok, f"이벤트 {act_p}, 열린 항목 {r[3]}", started,
                         project_id=r[1])
    print(f"[daily_report] {day_s}: {msg} {'OK' if ok else '건수 다름'}")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1])
