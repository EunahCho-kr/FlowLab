"""인프라 점검 DAG: 새로 붙인 저장소들이 Airflow 안에서 실제로 닿는지 한 번에 본다 (손으로 실행).

  pgvector  확장을 켜고 벡터 거리 계산
  ES        nori 형태소 분석이 되는지
  Spark     로컬 모드로 HDFS에 날짜 파티션 하나를 쓰고 다시 읽어 건수 대조
"""

import os
from datetime import datetime

import pendulum
from airflow.decorators import dag, task
from airflow.operators.bash import BashOperator


@dag(schedule=None, start_date=pendulum.datetime(2026, 12, 18, tz="Asia/Seoul"), catchup=False,
     is_paused_upon_creation=False, tags=["infra"])
def infra_check():
    @task
    def pgvector():
        import psycopg
        with psycopg.connect(host="postgres", dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
                             password=os.environ["POSTGRES_PASSWORD"], autocommit=True) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            version = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()[0]
            dist = conn.execute("SELECT '[1,2,3]'::vector <-> '[1,2,4]'::vector").fetchone()[0]
        print(f"pgvector {version}, 거리 {dist}")
        assert abs(dist - 1.0) < 1e-6

    @task
    def es_nori():
        import requests
        r = requests.post(f"{os.environ['ES_URL']}/_analyze", timeout=10,
                          json={"tokenizer": "nori_tokenizer", "text": "리뷰 요청을 아직 확인하지 않았어요"})
        r.raise_for_status()
        tokens = [t["token"] for t in r.json()["tokens"]]
        print("nori 토큰:", tokens)
        assert "리뷰" in tokens and "요청" in tokens

    spark_hdfs = BashOperator(
        task_id="spark_hdfs",
        bash_command="spark-submit --master 'local[2]' /opt/spark-jobs/infra_check_job.py {{ ds }}",
    )

    [pgvector(), es_nori()] >> spark_hdfs


infra_check()
