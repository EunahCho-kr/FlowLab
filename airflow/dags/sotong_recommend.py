"""추천 (명세 F1305·F1303): 매시 20분에 임베딩이 빈 문서를 다시 만들고, 문서마다 "비슷한 이전 논의"를 미리 계산한다.
12/20부터 추천은 sotong_search(5분)에서도 돈다. 여기는 임베딩을 다시 만든 문서까지 챙기는 한 시간 주기 정리다.
웹은 계산해 둔 doc_recommendations를 순위대로 읽기만 한다."""

from datetime import timedelta

import pendulum
from airflow.decorators import dag, task

import sotong_tasks as t


@dag(schedule="20 * * * *", start_date=pendulum.datetime(2026, 12, 18, tz="Asia/Seoul"), catchup=False,
     max_active_runs=1, is_paused_upon_creation=False, tags=["sotong", "F1305"],
     default_args={"retries": 2, "retry_delay": timedelta(minutes=2)})
def sotong_recommend():
    @task
    def embed_retry():
        return t.embed_retry()

    @task
    def recommend():
        return t.recommend()

    embed_retry() >> recommend()


sotong_recommend()
