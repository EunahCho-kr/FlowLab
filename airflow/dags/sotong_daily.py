"""하루 배치 (명세 F1304·F1307): 매일 00:30(서울)에 어제 하루를 처리한다.

  hdfs_load     어제 원본(events·items)을 HDFS 날짜 파티션으로 적재 + 건수 대조
  daily_report  HDFS 그 날짜 파티션을 Spark로 집계 → daily_stats (팀 소통 일지)
  file_trends   HDFS 최근 7개 파티션 → 논의가 몰리는 파일 → HDFS 분석 결과 + file_trends

지난 날짜를 다시 돌리려면 날짜를 넘겨 손으로 실행한다 (같은 날짜를 다시 돌려도 그 날짜만 덮어쓴다):
  docker compose exec airflow airflow dags trigger sotong_daily -c '{"day": "2026-12-17"}'
"""

from datetime import timedelta

import pendulum
from airflow.decorators import dag
from airflow.operators.bash import BashOperator

# 손으로 넘긴 날짜가 있으면 그 날짜, 없으면 이번 실행 구간의 시작 날짜(= 어제, 서울)
DAY = "{{ dag_run.conf.get('day') or data_interval_start.in_timezone('Asia/Seoul').strftime('%Y-%m-%d') }}"


def spark(job: str) -> str:
    # .format()을 쓰면 Jinja의 {{ }}가 { }로 줄어든다 (12/18 버그). 문자열을 그냥 이어 붙인다
    return "spark-submit --master 'local[2]' --driver-memory 1g /opt/spark-jobs/" + job + ".py " + DAY


@dag(schedule="30 0 * * *", start_date=pendulum.datetime(2026, 12, 18, tz="Asia/Seoul"), catchup=True,  # 노트북이 꺼져 있던 날도 켜지면 순서대로 메운다 (12/19)
     max_active_runs=1, is_paused_upon_creation=False, tags=["sotong", "F1304", "F1307"],
     default_args={"retries": 2, "retry_delay": timedelta(minutes=2)})
def sotong_daily():
    load = BashOperator(task_id="hdfs_load", bash_command=spark("hdfs_load"))
    report = BashOperator(task_id="daily_report", bash_command=spark("daily_report"))
    trends = BashOperator(task_id="file_trends", bash_command=spark("file_trends"))
    load >> [report, trends]


sotong_daily()
