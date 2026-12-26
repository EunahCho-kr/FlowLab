"""Spark 로컬 모드 → HDFS 쓰기·읽기 점검. 인자: 날짜(YYYY-MM-DD).
같은 날짜를 다시 돌리면 그 날짜 폴더만 덮어쓴다 (명세 F1307의 재적재 규칙을 미리 확인)."""

import os
import sys

from pyspark.sql import SparkSession

day = sys.argv[1]
hdfs = os.environ.get("HDFS_URL", "hdfs://namenode:8020")
spark = (SparkSession.builder.appName("infra_check")
         .config("spark.hadoop.fs.defaultFS", hdfs)
         .config("spark.sql.sources.partitionOverwriteMode", "dynamic")  # 그 날짜 파티션만 덮어쓰기
         .getOrCreate())

rows = [(i, f"점검 {i}", day) for i in range(10)]
df = spark.createDataFrame(rows, "id INT, text STRING, dt STRING")
path = f"{hdfs}/sotong/_check"
df.write.mode("overwrite").partitionBy("dt").parquet(path)
back = spark.read.parquet(path).where(f"dt = '{day}'").count()
print(f"HDFS {path}/dt={day}: 쓴 10건, 읽은 {back}건")
spark.stop()
if back != 10:
    sys.exit(1)
