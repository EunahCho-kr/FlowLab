# Flink 2.2 + PyFlink + Kafka 커넥터 이미지. JobManager와 TaskManager가 같이 쓴다.
# 베이스는 Ubuntu 24.04(noble)라서 apt의 python3가 3.12다. PyFlink 2.2는 3.9~3.12만 지원한다.
FROM flink:2.2-scala_2.12-java17

# 공식 이미지는 flink 사용자로 끝나서, 설치하는 동안만 root로 바꾼다
USER root

# build-essential·python3-dev: arm64(Apple Silicon)에는 apache-flink 휠이 없어서 C 확장을 직접 빌드한다 (x86은 휠이라 안 씀)
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pip python3-dev build-essential \
 && ln -sf /usr/bin/python3 /usr/bin/python \
 && rm -rf /var/lib/apt/lists/*

# PyFlink 버전을 이미지 안의 Flink 버전과 정확히 맞춘다 (2.2.0 / 2.2.1 어느 쪽이 와도 맞음)
RUN v=$(ls /opt/flink/lib | sed -n 's/^flink-dist-\(.*\)\.jar$/\1/p') \
 && echo "Flink $v" \
 && pip3 install --no-cache-dir --break-system-packages "apache-flink==$v"

# Postgres 드라이버. 설정 읽기·항목 저장을 파이썬 연산자 안에서 한다 (store.py)
RUN pip3 install --no-cache-dir --break-system-packages "psycopg[binary]==3.3.*"

# Kafka 커넥터. Flink 2.2용은 5.0.0-2.2 (Flink 2.1.x, 2.2.x 호환)
ADD --chmod=644 https://repo1.maven.org/maven2/org/apache/flink/flink-sql-connector-kafka/5.0.0-2.2/flink-sql-connector-kafka-5.0.0-2.2.jar /opt/flink/lib/

USER flink
