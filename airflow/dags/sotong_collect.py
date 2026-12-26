"""주기 수집 (명세 F1301): 10분마다 GitLab API로 마지막 성공 이후(20분 겹침, 최소 30분, 최대 6일)를 읽는다.
노트북이 꺼지거나 네트워크가 끊겨도 다음 성공 때 그 구간을 통째로 메운다 (12/19, 전에는 30분 고정이라 빠졌다).

웹훅이 실시간 경로라면 이건 놓친 것을 메우는 주기 경로다. 두 경로가 같은 dedup_key로 합쳐져서
겹쳐 읽어도 한 건만 남는다. 실패하면 2번 다시 시도하고, 그래도 안 되면 다음 주기가 그 구간까지 읽는다.
"""

from datetime import timedelta

import pendulum
from airflow.decorators import dag, task

import sotong_tasks as t


@dag(schedule="*/10 * * * *", start_date=pendulum.datetime(2026, 12, 18, tz="Asia/Seoul"), catchup=False,
     max_active_runs=1, is_paused_upon_creation=False, tags=["sotong", "F1301"],
     default_args={"retries": 2, "retry_delay": timedelta(minutes=1)})
def sotong_collect():
    @task
    def collect():
        return t.collect()  # 마지막 성공 이후를 읽는다 (워터마크)

    collect()


sotong_collect()
