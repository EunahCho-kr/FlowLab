# postgres:17-alpine + pgvector (명세: PostgreSQL(pgvector))
# 이미지를 Debian 기반 pgvector/pgvector로 바꾸지 않은 이유: 기존 데이터가 alpine(musl)에서 만든 것이라
# glibc 이미지로 옮기면 문자열 정렬 규칙이 달라져 텍스트 인덱스(dedup_key 유일 인덱스 등)가 깨질 수 있다
FROM postgres:17-alpine
ARG PGVECTOR_VERSION=v0.8.0
RUN apk add --no-cache --virtual .build-deps git build-base \
 && git clone --branch ${PGVECTOR_VERSION} --depth 1 https://github.com/pgvector/pgvector.git /tmp/pgvector \
 && cd /tmp/pgvector \
 && make OPTFLAGS="" with_llvm=no \
 && make install with_llvm=no \
 && cd / && rm -rf /tmp/pgvector \
 && apk del .build-deps
