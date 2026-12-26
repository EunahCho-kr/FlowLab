#!/usr/bin/env bash
# 처음 한 번: 우리 postgres 안에 airflow 전용 DB를 만들고, 메타 테이블과 관리자 계정을 만든다. 다시 돌려도 된다
set -euo pipefail
python - <<'PY'
import os, psycopg
conn = psycopg.connect(host="postgres", dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
                       password=os.environ["POSTGRES_PASSWORD"], autocommit=True)
if not conn.execute("SELECT 1 FROM pg_database WHERE datname = 'airflow'").fetchone():
    conn.execute("CREATE DATABASE airflow")
    print("airflow DB 만듦")
PY
airflow db migrate
airflow users create --username admin --password "${AIRFLOW_ADMIN_PASSWORD:?AIRFLOW_ADMIN_PASSWORD를 .env에 넣어 주세요}" \
  --firstname admin --lastname sotong --role Admin --email admin@example.com || true
