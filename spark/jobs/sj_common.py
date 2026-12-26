"""Spark 작업 공통: Spark 세션, PostgreSQL 연결, 단계별 건수 기록 (명세 F1311).

PostgreSQL은 JDBC 드라이버 대신 드라이버 프로세스에서 psycopg로 읽어 DataFrame으로 만든다.
하루치가 수백~수천 건이라 이걸로 충분하고, 이미지에 JDBC jar를 따로 넣지 않아도 된다.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

import psycopg
from pyspark.sql import SparkSession

KST = timezone(timedelta(hours=9))
HDFS = os.environ.get("HDFS_URL", "hdfs://namenode:8020")
RAW_EVENTS = f"{HDFS}/sotong/raw/events"
RAW_ITEMS = f"{HDFS}/sotong/raw/items"
FILE_TRENDS = f"{HDFS}/sotong/analysis/file_trends"


def spark(app: str) -> SparkSession:
    return (SparkSession.builder.appName(app)
            .config("spark.hadoop.fs.defaultFS", HDFS)
            .config("spark.sql.sources.partitionOverwriteMode", "dynamic")  # 그 날짜 파티션만 덮어쓰기
            # dt=2026-12-17 폴더 이름을 날짜 타입으로 바꾸지 않고 문자열 그대로 읽는다 (12/18: 날짜별 추이가 0으로 나온 버그)
            .config("spark.sql.sources.partitionColumnTypeInference.enabled", "false")
            .config("spark.sql.session.timeZone", "Asia/Seoul")             # 날짜 계산은 서울 기준
            .config("spark.sql.shuffle.partitions", "4")                   # 데이터가 작아서 기본 200은 낭비
            .config("spark.ui.enabled", "false")
            .getOrCreate())


def pg() -> psycopg.Connection:
    return psycopg.connect(host=os.environ.get("POSTGRES_HOST", "postgres"),
                           port=int(os.environ.get("POSTGRES_PORT", "5432")),
                           dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
                           password=os.environ.get("POSTGRES_PASSWORD", ""), autocommit=True)


def parse_day(s: str) -> date:
    return date.fromisoformat(s)


def record_run(stage: str, day: date | None, source: int | None, written: int | None, ok: bool,
               message: str, started: datetime, project_id: int | None = None) -> None:
    """pipeline_runs에 한 줄. 파이프라인 상태 화면이 단계별 건수·최신 시각으로 읽는다.
    project_id가 없으면 전체(모든 프로젝트) 줄. 12/20: 프로젝트별 줄도 같이 남겨 화면이 프로젝트마다 따로 보인다."""
    with pg() as conn:
        conn.execute("""INSERT INTO pipeline_runs (stage, target_day, source_count, written_count, ok, message,
                                                   started_at, finished_at, project_id)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, now(), %s)""",
                     (stage, day, source, written, ok, message, started, project_id))


def active_project_ids() -> list[int]:
    """활성 프로젝트 (v0.4). 마이그레이션 전 DB면 .env의 처음 프로젝트."""
    import os
    env = [int(os.environ["GITLAB_PROJECT_ID"])] if os.environ.get("GITLAB_PROJECT_ID", "0") not in ("", "0") else []
    try:
        with pg() as conn:
            ids = [r[0] for r in conn.execute("SELECT id FROM projects WHERE is_active").fetchall()]
    except Exception as ex:  # is_active 칸이 아직 없음 등
        print(f"[sj_common] 프로젝트 목록을 못 읽어 .env 프로젝트로: {type(ex).__name__}")
        return env
    return sorted(set(ids) | set(env))


def now() -> datetime:
    return datetime.now(timezone.utc)


def path_exists(sp: SparkSession, path: str) -> bool:
    jvm = sp.sparkContext._jvm
    p = jvm.org.apache.hadoop.fs.Path(path)
    return p.getFileSystem(sp.sparkContext._jsc.hadoopConfiguration()).exists(p)
