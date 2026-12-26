# detector (Flink 감지 본체)

`events.collab`을 읽어 "GitLab에서 누가 누구에게 요청했나"를 항목으로 만들고, 정체 생김·닫힘을 `gaps.events`로 보낸다.
판정 기준은 `docs/판정규칙정리.md` v2.5 (12/14 회의 결론 + 12/20 코멘트 수정 + 12/22 Draft MR은 안 염). 컨벤션을 지킨 경우만 감지한다.

## MVP 항목 5가지

| kind | 열림 | 받는 사람 | 닫힘 | 기본 대기 |
|---|---|---|---|---|
| `review` | 리뷰어 지정 (Ready일 때. Draft면 Ready가 되는 순간) | 리뷰어 | 그 리뷰어 Approve · MR 머지 · 리뷰어에서 빠짐 / MR이 머지 없이 닫힘(관련 없음) | 24시간 |
| `comment` | 작성자 아닌 사람의 MR `[필수]`·`[질문]`·`[제안]` 코멘트 (스레드마다, Draft MR에 단 것은 빼고) | MR 작성자 | 같은 스레드에 작성자 또는 코멘트 단 사람이 "해결했어요" 답글만. **머지로는 안 닫힘** / MR이 머지 없이 닫힘 · 머리말을 지움(관련 없음) | 24시간 |
| `merge` | MR이 Ready(Draft 아님) + Approve | Approve한 리뷰어 (작성자는 보낸 것) | 머지 (누가 해도) / 승인 취소·Draft·MR 닫힘(관련 없음) | 24시간 |
| `issue` | 담당자 지정 (작성자 본인 제외) | 담당자 | 이슈 닫힘 | 72시간 |
| `issue_comment` | 이슈 `[필수]`·`[질문]`·`[제안]` 코멘트 (스레드마다) | 작성자가 달면 담당자, 담당자가 달면 작성자, 제3자면 담당자(없으면 작성자) | 같은 스레드에 받는 사람 또는 코멘트 단 사람이 "해결했어요" 답글만. **이슈가 닫혀도 남음** / 머리말을 지움(관련 없음) | 24시간 (`comment` 대기 시간) |

확장 kind `mm`·`unassigned`·`change`는 로직은 그대로 두고 **기본으로 끈다**. 켜려면 detector 환경변수
`DETECT_KINDS=review,comment,merge,issue,issue_comment,mm,unassigned,change`. 테스트는 전부 켜고 돌린다(`conftest.py`).

```
waiting ─ 마감까지 안 닫힘 → gap (받는 사람에게 정체 알림 1번) ─┐
   └────────────── 닫힘 ──────────────────────────────────┴→ resolved / dismissed
```
- 받는 사람이 여럿인 건 머지 대기(Approve한 리뷰어 둘 이상)뿐이다. 누가 머지하든 한 번에 닫힌다.
- Draft인 동안은 리뷰어 지정·머리말 코멘트로 항목을 열지 않는다(v2.5). Ready가 되는 순간 그때의 리뷰어마다 `review`를 열고, Draft 동안 단 코멘트는 소급해서 열지 않는다. 코멘트의 Draft 여부는 `note_created.mr_draft`, 없으면 마지막 MR 이벤트의 `draft`.
- 머지된 MR에 새로 단 머리말 코멘트도 항목을 연다(v2.3). 머지 없이 닫힌 MR에는 안 연다.
- 코멘트를 고치면(`note_updated`) 항목을 연 코멘트일 때만 따라간다(v2.4): 머리말이 바뀌면 `subtype`·제목·인용을 고치고, 지우면 닫고(`prefix_removed`), 다시 붙이면 다시 연다.
- 담당자가 모두 빠져 닫힌 이슈 항목은 다시 지정하면 다시 연다(12/20).
- 대시보드 버튼은 없다(v2.1). 리플레이 데이터에 남은 `item_action`은 무시한다.
- 알림을 보낸 적 있는 항목이 닫히면 `gap_closed`도 보낸다. 마감 전에 닫힌 항목은 아무것도 안 보낸다.
- 해결 신호가 타이머보다 먼저 와도(워터마크가 늦을 때) 신호 시각이 마감 뒤면 `gap_opened` → `gap_closed` 순서로 보낸다.

## 슬롯 (Flink 키)

| 슬롯 | 들어오는 이벤트 | 항목 |
|---|---|---|
| `mr:{project}:{mr_iid}` | MR 이벤트, MR 코멘트, MR 번호가 있는 MM 글 | review · comment · merge · mm |
| `br:{project}:{branch}` | 브랜치 push(커밋), 그 브랜치의 MR 이벤트 | change (push로 바뀐 파일을 모아둔다) |
| `is:{project}:{issue_iid}` | 이슈 이벤트, 이슈 코멘트, 이슈 번호가 있는 MM 글 | issue · issue_comment · unassigned · mm |

MR 웹훅에는 바뀐 파일 목록이 없어서, 확장 `change` 항목은 push 웹훅의 파일을 브랜치 슬롯에 모아뒀다가 MR 상태와 맞춰 본다.
`develop`·`main`·`master` push는 모으지 않는다. 재시작 복구 때는 `item_key`로 슬롯을 찾는다 (change는 MR 번호 → 브랜치).

| 파일 | 역할 |
|---|---|
| `gap_logic.py` | 판정 로직 (MVP 5종 + 확장 3종). 순수 파이썬이라 Flink 없이 테스트한다 |
| `detector.py` | Flink 잡. 중복 제거 → 이벤트 저장 → 슬롯 라우팅 → 슬롯별 상태·타이머 → 항목 저장 → Kafka 출력 |
| `store.py` | Postgres 읽기·쓰기. 설정(팀원·규칙·대기 시간) 읽기, items·item_recipients·events 쓰기, 재시작 복구 |
| `test_gap_logic.py`, `test_store.py` | 판정 로직·DB 행 만들기·복구 테스트 (DB 없이 돈다) |
| `poc_gap_timer.py` | 12/4 PoC (참고용) |

## 설정과 DB

- `POSTGRES_HOST`가 있으면(compose의 taskmanager) 설정을 DB(`members`·`project_members`·`project_member_roles`·`rules`·`rule_roles`·`detection_settings`·`projects`)에서 읽고 **60초마다 다시 읽는다**. 설정 화면에서 바꾼 값은 그 뒤 새로 생기는 항목부터 적용된다.
- 대기 시간은 `detection_settings`의 `{kind}_wait_minutes` 칸(`review_wait_minutes` … `change_wait_minutes`). 칸이 아직 없으면 위 표의 기본값을 쓴다.
- `POSTGRES_HOST`가 없으면 `config/*.json`을 읽고 DB에는 안 쓴다. pytest와 Kafka 없는 로컬 리플레이용.
- DB 초깃값은 백엔드 `load_config`가 같은 JSON에서 넣는다. 팀원·규칙 id가 JSON과 같아야 한다 (item_key와 Kafka 이벤트에 id가 들어 있다).

Flink가 쓰는 테이블 (나머지는 읽기만)

| 테이블 | 언제 | 중복 방지 |
|---|---|---|
| `events` | 중복 제거를 통과한 이벤트마다 (tick 제외) | `dedup_key`, `event_id` unique → 건너뜀 |
| `items` | 항목이 생기거나 상태가 바뀔 때 (대기·정체·해결·관련 없음) | `item_key` unique → 덮어씀 |
| `item_recipients` | 위와 같이 | (item, member) unique → 반응·빠짐 시각만 덮어씀 |

`item_commits`는 12/14부터 안 쓴다 (항목이 커밋이 아니라 MR·이슈 단위).

DB에 먼저 쓰고 받은 `id`로 `gaps.events`의 `item.id`·`dashboard_path`(`/items/{id}`)를 채워서 보낸다.
체크포인트에서 다시 시작하면 같은 이벤트를 또 처리하지만, 쓰기가 전부 위처럼 멱등이라 줄이 늘지 않는다.
(id가 1, 2, 3 이어지지 않고 건너뛰는 건 `ON CONFLICT`가 시퀀스 번호를 소모해서다. 정상)

`projects`·`members`에 없는 프로젝트·사람의 항목은 FK 때문에 저장하지 않고 경고 로그만 남긴다.

## 재시작 복구

`detector-submit`이 잡을 새로 올리면(jobmanager 재시작, 노트북 재부팅) Kafka는 읽던 곳부터 이어 읽지만
Flink 상태(대기 항목·타이머)는 비어서 시작한다. 그대로 두면 대기 중이던 항목은 영영 정체가 안 된다.

그래서 잡이 시작할 때 DB에서 열린 항목을 읽어 슬롯 상태로 되돌린다 (`Route.open` → `restore` 메시지 → `Detector._restore`).
코멘트 항목은 `events`에서 스레드 첫 코멘트의 note id도 같이 채운다(`first_note_ids`). 고친 코멘트가 항목을 연 코멘트인지 알아보려고 쓴다(v2.4).

| DB에 있던 항목 | 되돌린 뒤 |
|---|---|
| 대기 | 타이머를 다시 건다. 마감이 이미 지났으면 다음 워터마크(tick, 1분 안)에 바로 정체 |
| 정체 | 상태만 되돌린다. `gap_opened`는 다시 보내지 않는다 |
| 12/14 전 형식 (`change:{p}:{규칙}:{sha}`, `shared`) | 건너뛴다 |

- 체크포인트에서 복구할 때도 같은 메시지가 가지만, 상태에 이미 있는 항목은 건너뛴다.
- 복구 메시지는 첫 이벤트보다 먼저 같은 경로로 가서(병렬도 1), 같은 슬롯에서 순서가 섞이지 않는다.
- 되돌리지 못하는 것: 브랜치에 모아둔 push 파일 목록(MR 전에 재시작하면 그 전 push 파일은 변경 판정에서 빠짐), 슬롯에서 닫힌 항목 기록, 중복 제거 상태.
- taskmanager 로그에 `restore: DB에서 항목 N개를 슬롯으로 되돌림`이 찍힌다.

### 재시작 확인 (Docker)

대기 시간을 2분으로 줄이고, 지금 시각의 커밋을 넣은 뒤 Flink를 재시작한다. 2분 뒤 정체 알림이 나오면 복구된 것이다.
정규화가 켜져 있어야 한다 (1분마다 tick으로 시간이 흐른다).

```bash
export MSYS_NO_PATHCONV=1
PSQL="docker compose exec -T postgres psql -U sotong sotong"

# 1. 준비: 샘플 프로젝트 정리, 대기 시간 2분 (Flink는 60초 안에 새 값을 읽는다)
$PSQL < scripts/replay_db_reset.sql
$PSQL -c "update detection_settings set issue_wait_minutes = 2"
sleep 70

# 2. 지금 시각의 이슈 넣기 (성현이 만들고 은아 담당 -> issue 항목)
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ); SHA=restart$(date +%s)
echo "1234|{\"schema_version\":1,\"event_id\":\"$SHA\",\"dedup_key\":\"gitlab:issue:$SHA\",\"source\":\"gitlab\",\"event_type\":\"issue_changed\",\"project_id\":1234,\"occurred_at\":\"$NOW\",\"received_at\":\"$NOW\",\"actor\":{\"member_id\":1},\"refs\":{\"issue_iid\":99},\"data\":{\"iid\":99,\"title\":\"$SHA\",\"state\":\"opened\",\"author_member_id\":1,\"assignees\":[2]}}" \
  | docker compose exec -T kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 \
    --topic events.collab --property parse.key=true --property key.separator='|'
sleep 5
$PSQL -c "select id, item_key, status from items where project_id = 1234"      # waiting 1줄

# 3. 2분 안에 Flink 재시작 -> 상태가 날아감 -> detector-submit이 다시 올림
docker compose restart jobmanager taskmanager
sleep 60
docker compose logs taskmanager | grep "restore:"                              # 항목 1개 이상

# 4. 정체 알림 (마감 2분 + 늦은 이벤트 여유 30초 + tick 간격 최대 1분이라, 재시작 뒤 2분 기다림)
sleep 120
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic gaps.events --from-beginning --timeout-ms 10000 | grep "$SHA"
$PSQL -c "select id, item_key, status, gap_at from items where project_id = 1234"   # gap

# 5. 되돌리기
$PSQL -c "update detection_settings set issue_wait_minutes = 4320"
```

## 테스트

```bash
cd pipeline/detector
python -m pytest -q
```

## Kafka로 리플레이

`samples/detector_events.jsonl`(12/15 00:00부터 51시간짜리 상황, 판정규칙 v2.1 때 만듦. Draft MR이 없어서 v2.5에서도 결과가 같다)을 넣으면 `gaps.events`에 10줄이 나와야 한다 (순서는 다를 수 있음).
같은 결과를 Flink 없이 `test_replay_sample.py`가 확인한다.
DB가 붙어 있으면 10줄 모두 `item.id`가 채워져 있고, DB에는 아래가 남는다.

| 테이블 | 줄 수 (project_id 1234) |
|---|---|
| `items` | 8 (관련 없음 1: review !8 MR 닫힘, 나머지 해결) |
| `item_recipients` | 8 |
| `events` | 17 |

| 항목 | 메시지 (시작부터 시간) |
|---|---|
| review !7 성현 | `gap_opened` 24:00, `gap_closed` 25:00 mr_approved |
| issue_comment #16 `[질문]` 은아 | `gap_opened` 25:10, `gap_closed` 27:30 resolved_reply (이슈는 26:00에 닫혔지만 코멘트는 남음) |
| comment !7 `[질문]` 은아 | `gap_opened` 27:00, `gap_closed` 51:00 resolved_reply (50:00 머지로는 안 닫힘) |
| review !8 은아 | `gap_opened` 28:00, `gap_closed` 30:00 mr_closed (dismissed) |
| merge !7 성현 (Approve한 리뷰어) | `gap_opened` 49:00, `gap_closed` 50:00 mr_merged |

출력 없이 닫히는 것: `[필수]` 스레드(해결했어요), 이슈 #16·#12(닫힘). 머리말 없는 코멘트는 아무것도 안 만든다.

판정은 `occurred_at` 기준이라, 토픽에 지금 시각의 이벤트(정규화의 tick)가 먼저 들어 있으면 샘플이 전부 "이미 지난 일"이 돼서 결과가 달라진다. 그래서 개발용 토픽을 비우고 시작한다.

```bash
export MSYS_NO_PATHCONV=1   # Windows Git Bash
K="docker compose exec kafka /opt/kafka/bin"

# 0. DB: 지난 리플레이 결과 지우고 샘플용 프로젝트(1234) 넣기. 실제 프로젝트 데이터는 안 건드린다
docker compose exec -T postgres psql -U sotong sotong < scripts/replay_db_reset.sql

# 1. 정규화 멈추고(tick 중단) 토픽 비우기
docker compose stop normalizer
$K/kafka-topics.sh --bootstrap-server localhost:9092 --delete --topic events.collab
$K/kafka-topics.sh --bootstrap-server localhost:9092 --delete --topic gaps.events
docker compose up -d --force-recreate kafka-init      # 다시 만들기 (gaps.events는 파티션 1개)
docker compose up -d --build jobmanager taskmanager    # 이미지·환경변수 반영. jobmanager가 다시 뜨면 잡도 사라진다

# 2. 잡은 detector-submit이 30초 안에 다시 올린다. Flink UI(localhost:8082)에서 detector RUNNING 확인
docker compose logs --tail 5 detector-submit

# 3. 샘플 넣기
docker compose exec kafka sh -c "grep -v '^#' /samples/detector_events.jsonl | \
  /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic events.collab \
  --property parse.key=true --property key.separator='|'"

# 4. 결과 보기 (10줄 나오면 Ctrl+C)
$K/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic gaps.events --from-beginning

# 5. DB 확인
docker compose exec postgres psql -U sotong sotong -c "
  select (select count(*) from items where project_id=1234) items,
         (select count(*) from item_recipients r join items i on i.id=r.item_id where i.project_id=1234) recipients,
         (select count(*) from events where project_id=1234) events"
#  -> 8 | 8 | 17

# 6. 정규화 다시 켜기
docker compose start normalizer
```

잡 코드만 고쳤을 때는 Flink UI에서 기존 잡을 Cancel하면 detector-submit이 새 코드로 다시 올린다.

DB 없이 로컬에서(Kafka·Docker 없이) 돌릴 때:
```bash
cd pipeline/detector
python detector.py --mode local --input ../../samples/detector_events.jsonl --config ../../config
```
로컬은 입력이 끝나면 남은 타이머가 전부 울린다. 그래서 샘플 끝에서 #12를 닫아둔다 (Kafka에선 안 그럼).
