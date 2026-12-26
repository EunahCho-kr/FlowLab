"""검색 색인 (명세 F1306): 5분마다 docs에서 바뀐 문서만 Elasticsearch(nori)에 색인하고 원본과 건수를 대조한다.
12/20: 색인이 끝나면 바로 추천(F1305)도 다시 계산한다. 새 질문의 "비슷한 이전 논의"가 1시간이 아니라 5분 안에 붙는다.
(항목 상세는 열 때 키워드 추천을 바로 찾고, 이 임베딩 추천을 뒤에 붙인다)"""

from datetime import timedelta

import pendulum
from airflow.decorators import dag, task

import sotong_tasks as t


@dag(schedule="*/5 * * * *", start_date=pendulum.datetime(2026, 12, 18, tz="Asia/Seoul"), catchup=False,
     max_active_runs=1, is_paused_upon_creation=False, tags=["sotong", "F1306"],
     default_args={"retries": 2, "retry_delay": timedelta(minutes=1)})
def sotong_search():
    @task
    def index_docs():
        return t.index_docs()

    @task
    def recommend():
        return t.recommend()

    index_docs() >> recommend()


sotong_search()
