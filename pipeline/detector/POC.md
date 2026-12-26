# PoC: PyFlink 2.2 + Kafka 판정 확인

확인하는 것: Kafka 읽기·쓰기, `dedup_key` 중복 제거, 이벤트 시간 타이머로 대기 → 정체 → 해결.

## 0. 로컬에서 먼저 (Docker 없이, 1분)

Python 3.12 venv에서:

```bash
pip install "apache-flink==2.2.1"
python pipeline/detector/poc_gap_timer.py --mode local --input samples/poc_events.jsonl
```

`ModuleNotFoundError: pyflink`가 나면 venv의 python이 PATH 맨 앞에 오게 venv를 activate하고 다시 실행한다
(PyFlink가 작업자 프로세스를 `python`으로 띄우기 때문).

## 1. Docker로 (레포 루트에서)

명령은 bash, PowerShell 둘 다 그대로 된다.

```bash
# 1) 띄우기. 첫 빌드는 PyFlink 설치 때문에 몇 분 걸린다
docker compose up -d --build

# 2) 토픽 4개 생겼는지
docker compose logs kafka-init

# 3) 샘플 이벤트 7개 넣기 (키 = project_id)
docker compose exec kafka sh -c "/opt/kafka/bin/kafka-console-producer.sh --bootstrap-server kafka:9092 --topic events.collab --property parse.key=true --property key.separator='|' < /samples/poc_events.jsonl"

# 4) 잡 제출 (웹 UI: http://localhost:8082)
docker compose exec jobmanager flink run -d -py /opt/flink/usrlib/poc_gap_timer.py --mode kafka

# 5) 결과 보기. 30초~1분 안에 3줄이 나오면 성공
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic gaps.events --from-beginning --timeout-ms 120000
```

## 기대 결과 (3줄, 순서는 바뀔 수 있음)

| 메시지 | 이유 |
| --- | --- |
| `gap_opened:bbb2222` (07:10) | B는 아무도 반응 안 함. 10:00 이벤트가 워터마크를 밀어서 타이머가 울림 |
| `gap_opened:ccc3333` (07:20) | C는 마감 07:20 뒤인 08:30에 확인함 → 정체를 먼저 확정 |
| `gap_closed:ccc3333` (08:30) | 정체였던 C가 닫힘 → 닫힘 알림 |

A(`aaa1111`)는 아무것도 안 나와야 한다. 마감 전에 확인해서 대기에서 바로 해결됐고, 중복 커밋은 dedup에서 버려진다.

## 안 될 때

| 증상 | 볼 곳 |
| --- | --- |
| 빌드 중 커넥터 jar 404 | Maven Central에서 `flink-sql-connector-kafka` 5.0.0-2.2 이름 확인 |
| 잡이 바로 FAILED | `docker compose logs taskmanager` 에서 `Caused by` |
| 잡은 RUNNING인데 결과 0줄 | 워터마크가 안 넘어간 것. 웹 UI의 Watermarks 탭 확인 |
| `ClassNotFoundException ...kafka...` | jar가 `/opt/flink/lib`에 있는지: `docker compose exec taskmanager ls /opt/flink/lib` |

다시 처음부터: `docker compose down -v` 후 1)부터.
