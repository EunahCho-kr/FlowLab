# FlowLab

> GitLab과 Mattermost에서 **답을 기다리는 요청을 놓친 순간**을 찾아 알려주는 팀 협업 비서
> SSAFY 16기 대전 Data 트랙 · 1학기 최종 관통 프로젝트 · 김성현(데이터·프론트엔드) · 조은아(백엔드)

<!-- TODO: 시연 영상 링크 / 대표 스크린샷 3장(나의 현황 · 항목 상세 · MM 알림) -->

<br>

## 1. 무엇을 해결하나

2인 팀 프로젝트에서 일이 멈추는 건 대부분 **누군가 요청했는데 상대가 모르고 있을 때**다.
리뷰를 요청했는데 리뷰어가 못 봤거나, MR에 질문을 남겼는데 작성자가 답을 안 달았거나, 승인은 났는데 아무도 머지를 안 누른 경우다.

FlowLab은 GitLab 이벤트를 실시간으로 받아서 **"누가 누구에게 무엇을 요청했는지"** 를 추적한다.
정해진 시간(기본 24시간) 안에 반응이 없으면 **정체**로 보고, 요청받은 사람에게 MM으로 한 번 알린다.
상대가 GitLab에서 반응하면(승인, "해결했어요" 답글, 머지, 이슈 닫기) 자동으로 닫힌다.

| 항목 (kind) | 열리는 순간 | 요청받는 사람 | 닫히는 순간 | 기본 대기 |
|---|---|---|---|---|
| 리뷰 요청 `review` | Ready MR에 리뷰어 지정 (Draft면 Ready가 되는 순간) | 리뷰어 | 그 리뷰어 Approve · 머지 | 24시간 |
| MR 코멘트 `comment` | `[필수]`·`[질문]`·`[제안]` 코멘트 | MR 작성자 | 그 스레드에 "해결했어요" 답글 (작성자 또는 질문한 사람) | 24시간 |
| 머지 대기 `merge` | Ready + Approve | Approve한 리뷰어 | 머지 | 24시간 |
| 이슈 처리 `issue` | 담당자 지정 | 담당자 | 이슈 닫힘 | 72시간 |
| 이슈 코멘트 `issue_comment` | 이슈의 `[필수]`·`[질문]`·`[제안]` 코멘트 | 작성자 ↔ 담당자 중 상대 | "해결했어요" 답글 (받는 사람 또는 질문한 사람) | 24시간 |

**추측하지 않는다.** 팀이 정한 협업 컨벤션(머리말, "해결했어요" 답글, 브랜치 이름 앞 이슈 번호)을 지킨 경우만 감지한다.
그래서 같은 이벤트를 다시 넣으면 항상 같은 결과가 나온다. 판정 기준은 [`docs/판정규칙정리.md`](docs/판정규칙정리.md), 컨벤션은 [`docs/협업_컨벤션_시나리오.md`](docs/협업_컨벤션_시나리오.md).

<br>

## 2. 아키텍처

```mermaid
flowchart LR
  GL[GitLab<br/>lab.ssafy.com] -- 웹훅 --> NG[ngrok<br/>고정 도메인]
  MM[Mattermost] -- Outgoing 웹훅 --> NG
  NG -- /webhooks/ --> RC[receiver<br/>FastAPI]
  RC -- raw.gitlab<br/>raw.mattermost --> K[(Kafka)]
  GL -. REST API .-> BF[backfill<br/>놓친 구간 메우기]
  BF -- raw.gitlab --> K
  K --> NZ[normalizer<br/>Python]
  NZ -- events.collab --> K
  K --> FL[detector<br/>PyFlink<br/>keyed state + 이벤트 시간 타이머]
  FL -- 이벤트 · 항목 · 받는 사람 --> PG[(PostgreSQL)]
  FL -- gaps.events --> K
  K --> NT[notifier<br/>Django]
  NT -- 정체 · 해결 알림 --> MM
  PG --> BE[backend<br/>Django REST]
  AF[Airflow] -. 10분마다 놓친 구간 .-> BF
  AF -. 5분마다 색인·추천 .-> ES[(Elasticsearch<br/>nori)]
  PG -- 매일 0시 30분 --> HD[(HDFS)]
  HD --> SP[Spark<br/>일일 집계]
  SP -- 팀 소통 일지 · 파일 추이 --> PG
  ES --> BE
  BE --> FE[frontend<br/>Vue 3]
  NG -. 나머지 경로<br/>다른 PC 브라우저 .-> FE
```

| 단계 | 하는 일 | 담당 |
|---|---|---|
| receiver | 웹훅 토큰 검증 → `raw.*` 토픽에 봉투째 넣고 바로 200. Kafka가 죽어 있으면 로컬 파일에 쌓았다가 다시 보냄 | 성현 |
| backfill | 노트북이 꺼져 있거나 터널이 끊겨 웹훅이 아예 안 온 구간을 GitLab API로 다시 읽어 웹훅과 같은 모양으로 `raw.gitlab`에 넣음. 이후 단계는 그대로 탐. Airflow가 10분마다 자동으로 돌리고, 손으로도 돌릴 수 있다 | 성현 |
| normalizer | GitLab·MM의 서로 다른 payload를 공통 이벤트 하나로 바꿈(`events.collab`). GitLab 계정 → 팀원 매핑, 코멘트 머리말·줄 위치 추출, 같은 사건이면 같은 `dedup_key`를 붙임 | 성현 |
| detector | `dedup_key`로 중복을 버리고 이벤트를 `events` 테이블에 쌓음. MR·이슈·브랜치 단위로 키를 나눠(keyed state) 항목을 열고 닫음. 항목마다 **이벤트 시간 타이머**를 걸어 마감 시각에 정체 판정. 재시작하면 DB에서 열린 항목을 복구 | 성현 |
| notifier | `gaps.events`를 읽어 받는 사람 @멘션으로 MM 알림. 조용한 시간에는 모았다가 요약 1건 | 은아 |
| Airflow | 정해진 주기로 도는 작업: 주기 수집(10분) · 검색 색인과 추천(5분) · 빈 임베딩 다시 만들기(매시 20분) · 일일 배치(매일 0시 30분) | 성현 |
| Spark · HDFS | 하루치 이벤트·항목을 날짜 폴더로 보관하고, 팀 소통 일지와 논의가 몰리는 파일을 집계 | 성현 |
| Elasticsearch | 논의 문서 한글 검색 · 자동완성 · 비슷한 이전 논의 | 성현 |
| backend | 나의 현황 · 팀 현황 · 항목 상세 · 일정 · 설정 API (세션 인증), 확장: MR 메시지 작성(AI 초안) | 은아 |
| frontend | 대시보드 (나의 현황 · 팀 현황 · 항목 상세 · 설정), 확장: MR 메시지 작성 | 성현 |

### Kafka 토픽

| 토픽 | 파티션 | 키 | 내용 |
|---|---|---|---|
| `raw.gitlab` | 3 | project id | GitLab 웹훅 원본 + 받은 시각 |
| `raw.mattermost` | 3 | channel id | MM 웹훅 원본 |
| `events.collab` | 3 | project id | 정규화된 공통 이벤트 (`schema_version`, `dedup_key`, `occurred_at`, `actor`, `refs`, `data`) |
| `gaps.events` | 1 | - | 정체 생김 · 닫힘. 같은 항목의 생김 → 닫힘 순서를 지키려고 파티션 1개 |

보관 기간은 모두 7일. 메시지 형식은 [`docs/Kafka메시지명세서.md`](docs/Kafka메시지명세서.md).

<br>

## 3. 실행

### 준비물
- Docker Desktop (Compose v2)
- (화면을 고치면서 볼 때만) Node.js 20 이상

### 한 번에 띄우기

```bash
cp .env.example .env          # 값 채우기 (아래 표)
docker compose up -d --build  # kafka · receiver · normalizer · flink · postgres · backend · notifier · frontend
docker compose ps             # 전부 Up인지
```

- 대시보드: **http://localhost:3000** (꼭 `localhost`로 연다. Django가 다른 호스트 이름은 막는다)
  - 터널을 켰으면 다른 PC의 브라우저에서도 **https://<NGROK_DOMAIN>** 으로 연다 (발표 시연). 처음 한 번 ngrok 경고 페이지가 나오면 Visit Site. 알림 속 링크도 그 주소로 가게 하려면 `.env`의 `FRONTEND_BASE_URL`을 `https://<NGROK_DOMAIN>`으로
- `detector-submit`이 30초마다 Flink 잡을 확인해서 없으면 제출한다. Flink UI(http://localhost:8082)에서 `detector`가 RUNNING이면 된다
- 처음 한 번: 팀원·로그인 계정 만들기 `docker compose exec backend python manage.py load_config --password <비번>` (아이디는 `config/members.json`의 `gitlab_username`)
- Apple Silicon 맥(arm64)에는 PyFlink 휠이 없어서 Flink 이미지가 PyFlink를 직접 컴파일한다. 첫 빌드가 몇 분 더 걸린다 (`pipeline/detector/Dockerfile`의 `build-essential`)

화면을 고치면서 볼 때는 compose 대시보드 대신 vite 개발 서버를 쓴다.

```bash
cd frontend && npm install
cp .env.example .env          # VITE_USE_MOCK=true면 백엔드 없이 예시 데이터, false면 실제 백엔드(8001)
npm run dev                   # http://localhost:5173
```

| 포트 | 서비스 |
|---|---|
| 3000 | frontend (nginx. `/api`는 backend로, `/webhooks/`는 receiver로 넘김. 터널도 여기로 들어온다) |
| 5173 | frontend 개발 서버 (`npm run dev`일 때만) |
| 8000 | receiver (웹훅) |
| 8001 | backend API (`/admin`: 프로젝트 등록) |
| 8082 | Flink UI |
| 8090 | Airflow (`admin` / `AIRFLOW_ADMIN_PASSWORD`) |
| 9200 | Elasticsearch |
| 9870 | HDFS 화면 |
| 29092 | Kafka (노트북에서 붙을 때) |
| 5432 | PostgreSQL (`PG_HOST_PORT`로 바꿀 수 있음) |

### `.env`

| 이름 | 용도 |
|---|---|
| `GITLAB_WEBHOOK_TOKEN` · `MM_OUTGOING_TOKEN` | 웹훅 검증 토큰 |
| `GITLAB_PROJECT_ID` · `GITLAB_PROJECT_PATH` · `GITLAB_BASE_URL` | 처음 프로젝트의 레포. 두 번째부터는 `.env`가 아니라 `/admin`에서 등록한다 |
| `SECRETS_ENCRYPTION_KEY` | 프로젝트별 API 토큰·알림 주소를 암호화하는 키. 팀원끼리 같은 값 (만드는 법은 `.env.example`) |
| `AIRFLOW_ADMIN_PASSWORD` · `AIRFLOW_SECRET_KEY` | Airflow 로그인 |
| `NGROK_AUTHTOKEN` · `NGROK_DOMAIN` | 실제 웹훅을 노트북으로 받는 고정 주소 (`docker compose --profile tunnel up -d tunnel`) |
| `POSTGRES_PASSWORD` · `DJANGO_SECRET_KEY` | DB · Django |
| `MM_INCOMING_WEBHOOK_URL` · `FRONTEND_BASE_URL` | 알림을 올릴 팀 채널, 알림 속 대시보드 링크 (`http://localhost:3000`) |
| `GITLAB_API_TOKEN` | (선택) 처음 프로젝트의 `read_api` 토큰(두 번째부터는 `/admin`에서). 팀 현황의 MVP 진행 막대, MR 메시지 작성의 템플릿·이슈 본문·(켜면) 코드 diff, 백필 |
| `GMS_KEY` · `GMS_BASE_URL` · `LLM_MODEL` | (확장) MR 메시지 작성 AI. SSAFY GMS 키(OpenAI 호환), 주소·모델은 `.env.example` 기본값 그대로. 키가 없으면 초안 만들기가 503 |
| `EMBED_MODEL` | (확장) 비슷한 이전 논의 추천에 쓰는 임베딩 모델(같은 GMS 키). 기본값 그대로 |

실제 웹훅 연결(ngrok · GitLab · MM 등록)은 [`pipeline/receiver/README.md`](pipeline/receiver/README.md).

### 웹훅 없이 돌려보기 (리플레이)

`samples/detector_events.jsonl`은 51시간짜리 상황(5종 전부, MR이 머지 없이 닫히는 경우 포함)이다. 넣으면 `gaps.events`에 10줄이 나와야 한다.
절차와 기대 결과는 [`pipeline/detector/README.md`](pipeline/detector/README.md).

### 웹훅을 놓쳤을 때 (백필)

Airflow `sotong_collect`가 10분마다 마지막 성공 이후를 다시 읽어서 보통은 저절로 메워진다. 기다리지 않고 바로 메우고 싶을 때 아래를 쓴다.

Kafka만 죽은 경우는 receiver가 파일에 쌓았다가 다시 보낸다. 노트북이 꺼져 있었거나 터널이 끊겼으면 웹훅이 아예 안 왔으므로, 켜자마자 GitLab API로 메운다 (`.env`의 `GITLAB_API_TOKEN`, read_api면 된다).

```bash
docker compose run --rm backfill --since 12h --dry-run   # 무엇을 넣을지만 본다
docker compose run --rm backfill --since 12h             # raw.gitlab에 넣는다 (기본 48h, 최대 6일)
```

- 코멘트는 웹훅과 같은 note id라 `dedup_key`가 같다. 이미 받은 건 감지 단계에서 버려지므로 몇 번 돌려도 된다
- push·커밋도 메운다 (Events API + 커밋 diff). push는 after SHA, 커밋은 SHA라 키가 웹훅과 같고, 파일 목록(added/modified/removed)도 웹훅과 같은 모양이다
- MR·이슈는 "지금 모습" 한 장(리뷰어 · 승인 · 담당자 · 상태)으로 맞춘다. 중간 과정은 되살리지 않는다
- 넣은 이벤트는 `events.data->>'via' = 'backfill'`로 구분된다
- 한계: 끊긴 동안 열린 스레드에 복구 뒤 "해결했어요" 답글이 백필보다 먼저 들어오면 그 항목은 안 닫힌다. 그래서 켜자마자 돌린다

### 테스트

```bash
cd pipeline/receiver   && python -m pytest -q
cd pipeline/normalizer && python -m pytest -q
cd pipeline/detector   && python -m pytest -q     # 판정 로직 + 리플레이 샘플을 Flink 없이 흘려 보는 테스트
cd pipeline/backfill   && python -m pytest -q     # 백필로 메운 결과가 웹훅으로 받은 것과 같은지 (정규화 + 판정까지)
MSYS_NO_PATHCONV=1 docker compose run --rm -v ./backend:/app -v ./.gitlab:/.gitlab:ro backend python -m pytest -q
```

백엔드 테스트는 레포 루트의 `.gitlab/` 템플릿(MR·이슈)이 MR 메시지 작성 코드와 같은지도 본다. 그래서 `.gitlab`을 같이 마운트한다.

<br>

## 4. 기술 선택 이유

각 기술은 **"이게 없으면 무엇이 안 되나"** 로 골랐다.

| 기술 | 없으면 안 되는 것 | 다른 선택지를 안 고른 이유 |
|---|---|---|
| **Kafka** | 웹훅 응답이 처리 속도에 묶이고, 처리기가 죽은 동안 온 이벤트가 사라진다. 판정 로직을 고친 뒤 지난 이벤트로 다시 돌려볼 수 없다 | 수신 서버에서 바로 처리하면 재처리가 안 된다. Redis 큐는 오래 보관하고 처음부터 다시 읽는 용도가 아니다 ([ADR-001](docs/ADR.md)) |
| **Flink (keyed state + 이벤트 시간 타이머)** | "24시간 뒤에 아직 안 닫혔으면 정체"을 판정하려면 항목마다 마감 시각에 깨어나는 타이머가 필요하다. "코멘트는 머지돼도 안 닫힌다"처럼 같은 MR의 여러 항목을 함께 보고 판정해야 한다 | Airflow나 cron으로 주기적으로 DB를 훑으면 마감과 확인 사이에 지연이 생기고, 이미 닫힌 항목에 알림이 나갈 수 있다 |
| **정규화 단계 분리** | GitLab · MM payload가 바뀌어도 판정 로직은 그대로 둘 수 있다. 원본을 `events`에 남겨서 버그가 어느 단계에서 생겼는지 SQL로 나눠 볼 수 있다 (5장) | 판정 잡 안에서 원본을 바로 해석하면 payload 변화가 판정 코드까지 번진다 |
| **PostgreSQL** | 화면이 항목 · 받는 사람 · 이력을 조인해서 보여준다. Flink 재시작 때 열린 항목을 복구할 원본이다 | - |
| **ngrok 고정 도메인** | lab.ssafy.com은 외부 서버라 노트북 `localhost`로 웹훅을 못 보낸다. 주소가 안 바뀌어서 웹훅은 한 번만 등록한다. 같은 주소로 다른 PC에서 대시보드도 연다 (12/23, 발표 시연) | Cloudflare 임시 터널은 주소가 죽어서 웹훅 6건을 놓쳤다 (12/8) |

<br>

## 5. 실제 데이터로 잡은 버그

단위 테스트는 손으로 만든 payload로 통과했지만, 실제 GitLab 웹훅을 넣고서야 드러난 문제들이다.
원본 이벤트를 `events` 테이블에 남겨 둔 덕분에 "수신 → 정규화 → 판정" 중 어디서 빠졌는지 SQL 몇 줄로 나눠 볼 수 있었다.

| 증상 | 원인 | 고친 것 |
|---|---|---|
| 승인하자마자 머지 대기가 **바로 정체**가 됨 | GitLab은 Approve할 때 MR의 `updated_at`을 안 바꾼다. 이벤트 시각을 `updated_at`으로 잡아서 승인 시각이 몇 시간 전(MR을 마지막으로 고친 시각)이 됐고, 그 시각부터 잰 타이머가 바로 울렸다 | 승인 · 승인 취소는 받은 시각(`received_at`)을 이벤트 시각으로 쓴다 |
| `[질문]` 코멘트가 **항목을 안 만듦** | GitLab 새 편집기(rich text)는 `[질문]`을 마크다운 이스케이프해서 `\[질문\]`으로 저장한다 | 머리말 판정 전에 `\[`·`\]`를 되돌리고, 앞의 굵게(`**`)·인용(`>`)도 건너뛴다 |
| 코멘트 항목 제목에 **머리말이 두 번** (`[질문] … — [질문] …`) | 화면이 `subtype`으로 머리말을 붙이는데 제목·내용에도 본문 머리말이 남아 있었다. 굵게 쓴 `**[질문]**`은 떼는 규칙이 판정 쪽과 달라 계속 남았다 | 제목(detector)·내용·알림 인용(backend)에서 판정과 같은 규칙으로 머리말을 뗀다 |
| 연결 상태가 항상 **"24시간 넘게 이벤트 없음"** | `projects.last_gitlab_event_at`을 읽기만 하고 채우는 곳이 없었다 (서로 상대 쪽에서 채운다고 생각한 칸) | API가 `events`의 최신 `received_at`을 바로 읽는다 |

<br>

## 6. 측정

> 실제로 잰 숫자만 적는다. 아직 안 잰 것은 적지 않는다.

| 항목 | 값 | 어떻게 쟀나 |
|---|---|---|
| 웹훅 수신 → DB 저장 지연 (receiver → Kafka → normalizer → Kafka → Flink → PostgreSQL) | **p50 2.9초 · p95 4.8초** (n=210) | 실제 lab.ssafy.com 웹훅, 12/10~12/15, 노트북 Docker 한 대. `events.stored_at − events.received_at` |
| 　위 210건 중 60초 넘게 걸린 것 | 6건 (최대 13분 22초) | 12/14 09:42~09:49에 받은 6건이 전부 09:56:03에 한꺼번에 저장됨. 판정 잡을 새 버전으로 바꾸느라 멈춘 동안 Kafka에 남아 있다가, 잡이 다시 뜨자 처리됐다. **잃어버린 이벤트는 없다** |
| Kafka 재시작 중 받은 웹훅 | 1건 · **유실 0** · 4분 40초 뒤 저장 | 12/17 Docker 재시작 때 받은 이슈 #30 생성 웹훅(16:06:04 UTC). Kafka가 응답하지 않아 30초 타임아웃 → receiver 버퍼 파일 → 다시 보내기를 반복했고, Kafka가 살아난 뒤 16:10:44에 `events`에 저장됨. receiver 로그와 `events.received_at`·`stored_at` |
| 리플레이 샘플 처리 결과 | `gaps.events` 10줄, `items` 8, `events` 17 | `test_replay_sample.py`와 Kafka 리플레이 |

<br>

## 7. 폴더

```
pipeline/
  receiver/      웹훅 수신 (FastAPI)
  normalizer/    raw → events.collab 정규화
  backfill/      웹훅을 놓친 구간을 GitLab API로 메움 (Airflow가 10분마다 + 손으로도 실행)
  detector/      PyFlink 판정 잡 (gap_logic.py가 판정 본체, Flink 없이 테스트됨)
airflow/         주기 수집 · 색인 · 추천 · 일일 배치 DAG
spark/           HDFS 적재 · 팀 소통 일지 · 파일 추이 작업
infra/           Postgres · Elasticsearch · Hadoop 이미지와 설정
backend/         Django REST API · MM 알림(notifier) · 일정 · 진행 막대 · MR 메시지 작성(mrwriter)
frontend/        Vue 3 대시보드
config/          팀원 · 규칙 · 대기 시간 기본값
samples/         리플레이용 이벤트 · 실제 GitLab payload 예시
scripts/         DB 정리용 SQL
docs/            기획서 · 판정 규칙 · API · ERD · Kafka 명세 · 화면 목업 · ADR
```

## 8. 문서

| 문서 | 내용 |
|---|---|
| [협업 컨벤션 시나리오](docs/협업_컨벤션_시나리오.md) · [화면 목업 v3](docs/화면목업_v3.html) | **기준 문서.** 팀이 지키는 규칙과 상황별 흐름, 화면. 나머지 문서와 코드는 이 둘에 맞춘다 |
| [기획서](docs/기획서_ver2.md) · [기능정의서](docs/기능정의서.md) | 문제 · 사용자 · 기능 범위 (확장의 구현 상태는 기능정의서 2장) |
| [판정 규칙](docs/판정규칙정리.md) | 항목 5가지가 언제 열리고 닫히는지 |
| [Kafka 메시지 명세](docs/Kafka메시지명세서.md) · [ERD](docs/ERD.md) · [API 명세](docs/API명세서.md) | 두 사람 사이의 계약 |
| [ADR](docs/ADR.md) · [파이프라인 설계: 프로젝트 여러 개](docs/파이프라인_프로젝트여러개_설계.md) | 기술 결정 기록 |
| [개발 컨벤션](docs/개발컨벤션.md) | 브랜치 · 커밋 · MR · 폴더 · 이름 규칙 |
