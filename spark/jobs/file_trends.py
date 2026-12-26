"""논의가 몰리는 파일 (명세 F1307 기간 분석). 인자: 끝 날짜(YYYY-MM-DD, 서울). 그 날짜까지 7일.

HDFS의 최근 7개 날짜 파티션만 읽는다 (partition pruning).
  커밋: commit 이벤트의 data.files(added·modified·removed). "Merge branch ..." 커밋은 뺀다
        (머지 커밋은 이미 센 커밋들의 파일을 한 번 더 싣는다)
  코드 줄 코멘트: note_created 중 data.position.file이 있는 것 (DiffNote)
파일마다 7일 합계·손댄 사람 수·날짜별 추이(없는 날은 0)를 계산해서
HDFS /sotong/analysis/file_trends/end_day=… 에 저장하고, 화면용 사본을 file_trends 테이블에 넣는다.
"""

import json
import sys
from datetime import timedelta

from pyspark.sql import functions as F
from pyspark.sql.types import ArrayType, StringType

import sj_common as c

DAYS = 7
TOP = 50
STR_ARRAY = ArrayType(StringType())


def days_back(end):
    return [(end - timedelta(days=i)).isoformat() for i in range(DAYS - 1, -1, -1)]


def touches(sp, days):
    """(project_id, path, dt, actor_member_id, commits, code_comments) 한 줄 = 파일 하나를 건드린 행동 하나"""
    paths = [f"{c.RAW_EVENTS}/dt={d}" for d in days if c.path_exists(sp, f"{c.RAW_EVENTS}/dt={d}")]
    if not paths:
        return None, 0
    ev = sp.read.option("basePath", c.RAW_EVENTS).parquet(*paths)
    n = ev.count()
    files = lambda k: F.coalesce(F.from_json(F.get_json_object("data", f"$.files.{k}"), STR_ARRAY),
                                 F.array().cast(STR_ARRAY))
    commits = (ev.where((F.col("event_type") == "commit")
                        & ~F.coalesce(F.get_json_object("data", "$.message"), F.lit("")).startswith("Merge branch"))
               .select("project_id", "dt", "actor_member_id",
                       F.explode(F.array_distinct(F.concat(files("added"), files("modified"), files("removed"))))
                       .alias("path"))
               .withColumn("commits", F.lit(1)).withColumn("code_comments", F.lit(0)))
    notes = (ev.where(F.col("event_type") == "note_created")
             .select("project_id", "dt", "actor_member_id", F.get_json_object("data", "$.position.file").alias("path"))
             .where(F.col("path").isNotNull())
             .withColumn("commits", F.lit(0)).withColumn("code_comments", F.lit(1)))
    return commits.unionByName(notes), n


def compute(sp, end):
    """(파일별 결과 목록, 읽은 이벤트 수)"""
    days = days_back(end)
    t, n = touches(sp, days)
    if t is None:
        return [], 0
    per_day = {(r["project_id"], r["path"], r["dt"]): (r["commits"], r["code_comments"])
               for r in t.groupBy("project_id", "path", "dt").agg(F.sum("commits").alias("commits"),
                                                                  F.sum("code_comments").alias("code_comments")).collect()}
    totals = (t.groupBy("project_id", "path")
              .agg(F.sum("commits").alias("commits"), F.sum("code_comments").alias("code_comments"),
                   F.countDistinct("actor_member_id").alias("authors"))
              .withColumn("score", F.col("commits") + F.col("code_comments"))
              .orderBy(F.desc("score"), F.asc("path")).limit(TOP).collect())
    out = []
    for r in totals:
        daily = [{"day": d, "commits": int(per_day.get((r["project_id"], r["path"], d), (0, 0))[0]),
                  "code_comments": int(per_day.get((r["project_id"], r["path"], d), (0, 0))[1])} for d in days]
        out.append({"project_id": r["project_id"], "path": r["path"], "commits": int(r["commits"]),
                    "code_comments": int(r["code_comments"]), "authors": int(r["authors"]),
                    "score": float(r["score"]), "daily": daily})
    return out, n


def save(sp, end, rows):
    end_s = end.isoformat()
    df = sp.createDataFrame([(r["project_id"], r["path"], r["commits"], r["code_comments"], r["authors"], r["score"],
                              json.dumps(r["daily"]), end_s) for r in rows],
                            "project_id LONG, path STRING, commits INT, code_comments INT, authors INT, score DOUBLE, "
                            "daily STRING, end_day STRING")
    if rows:
        df.write.mode("overwrite").partitionBy("end_day").parquet(c.FILE_TRENDS)  # 분석 결과도 HDFS에 (명세)
    with c.pg() as conn, conn.transaction():
        conn.execute("DELETE FROM file_trends WHERE end_day = %s", (end,))
        for r in rows:
            conn.execute("""INSERT INTO file_trends (end_day, project_id, path, commits, code_comments, authors,
                                                     score, daily, computed_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, now())""",
                         (end, r["project_id"], r["path"], r["commits"], r["code_comments"], r["authors"],
                          r["score"], json.dumps(r["daily"])))


def main(day_s: str):
    started, end = c.now(), c.parse_day(day_s)
    sp = c.spark(f"file_trends {day_s}")
    rows, n = compute(sp, end)
    save(sp, end, rows)
    sp.stop()
    msg = f"{DAYS}일 파티션 이벤트 {n}건 → 파일 {len(rows)}개"
    c.record_run("file_trends", end, n, len(rows), True, msg, started)
    per = {}
    for r in rows:
        per[r["project_id"]] = per.get(r["project_id"], 0) + 1
    for pid in sorted(set(per) | set(c.active_project_ids())):
        c.record_run("file_trends", end, None, per.get(pid, 0), True, f"파일 {per.get(pid, 0)}개", started, project_id=pid)
    print(f"[file_trends] {day_s}: {msg}")


if __name__ == "__main__":
    main(sys.argv[1])
