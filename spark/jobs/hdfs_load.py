"""하루치 원본을 HDFS 날짜 파티션으로 적재 (명세 F1307). 인자: 날짜(YYYY-MM-DD, 서울).

  /sotong/raw/events/dt=YYYY-MM-DD   그날(서울) 일어난 이벤트 (events)
  /sotong/raw/items/dt=YYYY-MM-DD    그날 열렸거나·정체됐거나·닫힌 항목 (items)

같은 날짜를 다시 적재하면 그 날짜 폴더만 덮어쓴다 (dynamic partition overwrite).
적재 뒤 HDFS에서 다시 읽어 PostgreSQL 건수와 대조하고, 다르면 실패로 끝낸다 (Airflow가 다시 시도).
"""

import json
import sys

from pyspark.sql.types import (IntegerType, LongType, StringType, StructField, StructType, TimestampType)

import sj_common as c

EVENT_SCHEMA = StructType([
    StructField("event_id", StringType()), StructField("dedup_key", StringType()),
    StructField("event_type", StringType()), StructField("project_id", LongType()),
    StructField("actor_member_id", IntegerType()), StructField("mr_iid", IntegerType()),
    StructField("issue_iid", IntegerType()), StructField("occurred_at", TimestampType()),
    StructField("received_at", TimestampType()), StructField("data", StringType()),  # JSON 문자열
    StructField("dt", StringType()),
])
ITEM_SCHEMA = StructType([
    StructField("item_key", StringType()), StructField("project_id", LongType()),
    StructField("kind", StringType()), StructField("subtype", StringType()), StructField("status", StringType()),
    StructField("actor_member_id", IntegerType()), StructField("target_mr_iid", IntegerType()),
    StructField("changed_at", TimestampType()), StructField("due_at", TimestampType()),
    StructField("gap_at", TimestampType()), StructField("resolved_at", TimestampType()),
    StructField("resolution_signal", StringType()), StructField("dt", StringType()),
])

EVENTS_SQL = """
    SELECT event_id::text, dedup_key, event_type, project_id, actor_member_id, mr_iid, issue_iid,
           occurred_at, received_at, data
    FROM events WHERE (occurred_at AT TIME ZONE 'Asia/Seoul')::date = %s ORDER BY occurred_at, id"""
ITEMS_SQL = """
    SELECT item_key, project_id, kind, subtype, status, actor_member_id, target_mr_iid,
           changed_at, due_at, gap_at, resolved_at, resolution_signal
    FROM items
    WHERE (changed_at AT TIME ZONE 'Asia/Seoul')::date = %(d)s
       OR (gap_at AT TIME ZONE 'Asia/Seoul')::date = %(d)s
       OR (resolved_at AT TIME ZONE 'Asia/Seoul')::date = %(d)s
    ORDER BY id"""


def load(day):
    with c.pg() as conn:
        events = conn.execute(EVENTS_SQL, (day,)).fetchall()
        items = conn.execute(ITEMS_SQL, {"d": day}).fetchall()
    ds = day.isoformat()
    events = [(*r[:9], json.dumps(r[9], ensure_ascii=False), ds) for r in events]
    items = [(*r, ds) for r in items]
    return events, items


def write_and_count(sp, rows, schema, path, ds) -> int:
    df = sp.createDataFrame(rows, schema)
    if rows:
        df.write.mode("overwrite").partitionBy("dt").parquet(path)
    elif c.path_exists(sp, f"{path}/dt={ds}"):  # 그날 데이터가 없어졌으면 예전 폴더를 지운다
        jvm = sp.sparkContext._jvm
        p = jvm.org.apache.hadoop.fs.Path(f"{path}/dt={ds}")
        p.getFileSystem(sp.sparkContext._jsc.hadoopConfiguration()).delete(p, True)
    if not c.path_exists(sp, f"{path}/dt={ds}"):
        return 0
    return sp.read.parquet(f"{path}/dt={ds}").count()


def main(day_s: str):
    started, day = c.now(), c.parse_day(day_s)
    events, items = load(day)
    sp = c.spark(f"hdfs_load {day_s}")
    got_e = write_and_count(sp, events, EVENT_SCHEMA, c.RAW_EVENTS, day_s)
    got_i = write_and_count(sp, items, ITEM_SCHEMA, c.RAW_ITEMS, day_s)
    # 12/20: 프로젝트마다 원본 건수 -> 적재 건수 (활성 프로젝트는 0건이어도 한 줄)
    per_src = {}
    for r in events:
        per_src[r[3]] = per_src.get(r[3], 0) + 1
    per_got = {}
    if got_e and c.path_exists(sp, f"{c.RAW_EVENTS}/dt={day_s}"):
        for r in sp.read.parquet(f"{c.RAW_EVENTS}/dt={day_s}").groupBy("project_id").count().collect():
            per_got[r["project_id"]] = r["count"]
    sp.stop()
    ok = got_e == len(events) and got_i == len(items)
    msg = f"events {len(events)}→{got_e}, items {len(items)}→{got_i}"
    c.record_run("hdfs_load", day, len(events), got_e, ok, msg, started)
    for pid in sorted(set(per_src) | set(c.active_project_ids())):
        src, got = per_src.get(pid, 0), per_got.get(pid, 0)
        c.record_run("hdfs_load", day, src, got, src == got, f"events {src}→{got}", started, project_id=pid)
    print(f"[hdfs_load] {day_s}: {msg} {'OK' if ok else '건수 다름'}")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1])
