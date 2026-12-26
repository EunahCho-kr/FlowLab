# Airflow 2.10 + Spark(로컬 모드, pyspark) + 파이프라인 작업에 필요한 클라이언트
# Spark 클러스터를 따로 띄우지 않는 이유: 하루치 데이터가 수백~수천 건이라 노트북 한 대의 로컬 모드로 충분하고,
# 마스터·워커 컨테이너 몫의 메모리를 ES·HDFS에 쓴다
FROM apache/airflow:2.10.5-python3.12
USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends openjdk-17-jre-headless \
 && rm -rf /var/lib/apt/lists/*
ENV JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
USER airflow
RUN pip install --no-cache-dir \
      pyspark==3.5.5 \
      "psycopg[binary]==3.2.*" \
      "elasticsearch==8.17.*" \
      confluent-kafka==2.16.2 \
      requests
