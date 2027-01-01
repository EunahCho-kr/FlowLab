# FlowLab — 놓친 협업 요청을 찾아주는 팀 소통 비서

**SSAFY 16기 1학기 최종 프로젝트** (2026.12.03 ~ 12.24, 2인 팀)

![Django](https://img.shields.io/badge/Django%20REST-092E20?logo=django&logoColor=white)
![Kafka](https://img.shields.io/badge/Kafka%203.9-231F20?logo=apachekafka&logoColor=white)
![Flink](https://img.shields.io/badge/PyFlink%202.2-E6526F?logo=apacheflink&logoColor=white)
![Airflow](https://img.shields.io/badge/Airflow%202.10-017CEE?logo=apacheairflow&logoColor=white)
![Spark](https://img.shields.io/badge/Spark-E25A1C?logo=apachespark&logoColor=white)
![Elasticsearch](https://img.shields.io/badge/Elasticsearch%208.17-005571?logo=elasticsearch&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL%2017-4169E1?logo=postgresql&logoColor=white)
![Vue](https://img.shields.io/badge/Vue%203-4FC08D?logo=vuedotjs&logoColor=white)

리뷰를 부탁했는데 하루째 답이 없거나, 승인은 났는데 아무도 머지를 누르지 않은 적이 있나요?
FlowLab은 GitLab 이벤트를 실시간으로 받아 **"누가 누구에게 무엇을 요청했는지"** 를 추적하고,
정해진 시간(기본 24시간) 안에 반응이 없으면 요청받은 사람에게 Mattermost로 알려줍니다.

![나의 현황: 지금 내가 답할 차례인 요청 5건, 그중 2건은 정체](docs/images/my_items.png)

### 핵심 성과

- **웹훅 수신부터 DB 저장까지 중앙값 2.9초** (p95 4.8초, 실제 GitLab 웹훅 210건)
- **처리기가 멈춰도 이벤트를 잃지 않는 구조**: 웹훅을 Kafka에 먼저 쌓아두고(7일 보관), 처리기가 다시 켜지면 이어서 처리합니다. 판정 작업을 교체하느라 멈춘 동안 들어온 이벤트도 유실 없이 저장됐습니다.
- **Kafka가 멈춰도 웹훅을 잃지 않는 구조**: receiver가 웹훅을 파일에 적어두었다가 Kafka가 살아나면 다시 보냅니다. Kafka 재시작 중에 들어온 웹훅 1건이 4분 40초 뒤 저장된 것을 확인했습니다.
- **근거 없는 문장을 버리는 AI 초안** *(담당)*: AI가 쓴 MR 작업 내용은 실제 커밋이나 파일을 근거로 단 것만 남깁니다.
- **같은 정체는 한 번만 알림** *(담당)*: 같은 메시지가 다시 와도 중복해서 보내지 않고, 밤에 생긴 정체는 아침에 요약 1건으로 묶습니다.
- **자동 테스트 442개 통과**: 백엔드 273개, 데이터 파이프라인 169개

### 팀 구성과 역할

| 이름 | 역할 | 담당 |
|---|---|---|
| **조은아** | **백엔드** | **Django REST API, Mattermost 알림, AI MR 메시지 작성, DB 설계(ERD), 프로젝트 여러 개 연결(백엔드와 파이프라인), 기획서·기능정의서** |
| 김성현 | 데이터 · 프론트엔드 | 웹훅 수신·정규화, Flink 정체 판정, 백필, Airflow·Spark 배치, Elasticsearch 검색, Vue 대시보드 |

본문에서 *(담당)* 표시가 붙은 부분이 조은아가 맡은 작업입니다. SSAFY GitLab에서 작업한 결과를 옮긴 저장소라 커밋 기록은 들어 있지 않습니다.

---

## 목차

1. [문제 정의](#1-문제-정의)
2. [주요 화면](#2-주요-화면)
3. [시스템 구조](#3-시스템-구조)
4. [핵심 구현](#4-핵심-구현)
5. [측정 결과](#5-측정-결과)
6. [주요 의사결정](#6-주요-의사결정)
7. [실제 데이터로 잡은 버그](#7-실제-데이터로-잡은-버그)
8. [한계와 다음 단계](#8-한계와-다음-단계)
9. [실행 방법](#9-실행-방법)
10. [폴더와 문서](#10-폴더와-문서)

---

## 1. 문제 정의

팀 프로젝트가 멈추는 건 대부분 **요청을 받은 사람이 요청받은 줄 모를 때**입니다. 비슷한 알림 서비스는 이미 있지만 SSAFY 환경에는 맞지 않았습니다.

| 기존 서비스 | 쓸 수 없던 이유 |
|---|---|
| GitHub 예약 알림, Axolo | GitHub나 Slack이 필요함. SSAFY는 자체 GitLab과 Mattermost를 사용 |
| Mattermost GitLab 플러그인 | 서버 관리자만 설치할 수 있음 |

그래서 교육생이 직접 만들 수 있는 **웹훅만으로** 동작하게 했습니다.

### 무엇을 감지하나

| 항목 (kind) | 열리는 순간 | 요청받는 사람 | 닫히는 순간 | 기본 대기 |
|---|---|---|---|---|
| 리뷰 요청 `review` | Ready MR에 리뷰어 지정 (Draft면 Ready가 되는 순간) | 리뷰어 | 그 리뷰어 Approve · 머지 | 24시간 |
| MR 코멘트 `comment` | `[필수]`·`[질문]`·`[제안]` 코멘트 | MR 작성자 | 그 스레드에 "해결했어요" 답글 (작성자 또는 질문한 사람) | 24시간 |
| 머지 대기 `merge` | Ready + Approve | Approve한 리뷰어 | 머지 | 24시간 |
| 이슈 처리 `issue` | 담당자 지정 | 담당자 | 이슈 닫힘 | 72시간 |
| 이슈 코멘트 `issue_comment` | 이슈의 `[필수]`·`[질문]`·`[제안]` 코멘트 | 작성자 ↔ 담당자 중 상대 | "해결했어요" 답글 (받는 사람 또는 질문한 사람) | 24시간 |

AI로 추측하지 않고, 팀이 정한 [협업 컨벤션](docs/협업_컨벤션_시나리오.md)을 지킨 행동만 봅니다. 그래서 같은 이벤트를 다시 넣으면 항상 같은 결과가 나옵니다. 자세한 기준은 [판정 규칙](docs/판정규칙정리.md)에 있습니다.

---

## 2. 주요 화면

모두 예시 데이터로 띄운 화면입니다.

**항목 상세**: 지금 누구 차례인지, 무엇을 하면 닫히는지 보여줍니다.

![항목 상세: 코멘트 본문, 닫히는 조건, 같은 MR의 다른 코멘트](docs/images/item.png)

**MR 메시지 작성** *(담당: AI와 API)*: 쌓인 커밋으로 초안을 쓰고, 줄마다 어떤 커밋과 파일에서 나온 내용인지 표시합니다.

![MR 메시지 작성: AI 초안 본문과 줄별 출처](docs/images/mr_draft.png)

---

## 3. 시스템 구조

```mermaid
flowchart LR
  GL[GitLab<br/>lab.ssafy.com] -- 웹훅 --> NG[ngrok<br/>고정 도메인]
  MM[Mattermost] -- Outgoing 웹훅 --> NG
  NG -- /webhooks/ --> RC[receiver<br/>FastAPI]
  RC -- raw.gitlab<br/>raw.mattermost --> K[(Kafka)]
  GL -. "REST API 조회 (backfill이 요청)" .-> BF[backfill<br/>놓친 구간 메우기]
  BF -- raw.gitlab --> K
  K --> NZ[normalizer<br/>Python]
  NZ -- events.collab --> K
  K --> FL[detector<br/>PyFlink<br/>keyed state + 이벤트 시간 타이머]
  FL -- 이벤트 · 항목 · 받는 사람 --> PG[(PostgreSQL)]
  FL -- gaps.events --> K
  K --> NT[notifier<br/>Django]
  NT -- "Incoming 웹훅 (정체 · 해결 알림)" --> MM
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

| 단계 | 하는 일 |
|---|---|
| receiver | 웹훅 토큰을 확인하고 Kafka에 넣은 뒤 바로 응답 |
| normalizer | GitLab과 Mattermost의 서로 다른 형식을 공통 이벤트로 변환 |
| detector | 중복을 버리고, 항목마다 타이머를 걸어 마감 시각에 정체 판정 |
| notifier *(담당)* | 정체와 해결을 Mattermost에 멘션으로 알림 |
| backend *(담당)* | 현황, 상세, 일정, 설정, AI 초안 API |
| backfill | 웹훅을 놓친 구간을 GitLab API로 다시 채움 (Airflow가 10분마다 실행) |
| Spark · HDFS | 하루치 이벤트를 보관하고 팀 소통 일지를 집계 |
| Elasticsearch | 지난 논의 한글 검색과 비슷한 논의 추천 (검색·추천·집계 API 포함, 김성현) |

<details>
<summary>Kafka 토픽 4개 (펼치기)</summary>

| 토픽 | 파티션 | 키 | 내용 |
|---|---|---|---|
| `raw.gitlab` | 3 | project id | GitLab 웹훅 원본 + 받은 시각 |
| `raw.mattermost` | 3 | channel id | MM 웹훅 원본 |
| `events.collab` | 3 | project id | 정규화된 공통 이벤트 (`schema_version`, `dedup_key`, `occurred_at`, `actor`, `refs`, `data`) |
| `gaps.events` | 1 | - | 정체 생김 · 닫힘. 같은 항목의 생김 → 닫힘 순서를 지키려고 파티션 1개 |

보관 기간은 모두 7일입니다. 형식은 [Kafka 메시지 명세서](docs/Kafka메시지명세서.md)에 있습니다.

</details>

---

## 4. 핵심 구현

### 4-1. "반응이 없었다"를 판정하기

들어온 이벤트를 처리하는 것과 달리, **일어나지 않은 일**은 이벤트가 없어서 알아채기 어렵습니다. Flink에서 항목마다 이벤트 시간 타이머를 걸고, 마감 시각까지 닫히지 않은 항목만 정체로 판정합니다. 작업이 재시작되면 열린 항목을 DB에서 복구합니다.

### 4-2. 알림은 꼭 필요한 만큼만 *(담당)*

Kafka는 같은 메시지를 두 번 전달할 수 있고, 알림이 잦으면 아무도 보지 않게 됩니다.

- **중복 방지**: 메시지 ID를 기본 키로 저장해 이미 받은 알림은 다시 보내지 않습니다. 보내기 직전에 서버가 죽으면 다시 보내지 않도록 해서, 중복보다 누락을 택했습니다. 놓쳐도 대시보드에는 남습니다.
- **조용한 시간**: 22시부터 8시까지 생긴 정체는 모았다가 아침에 요약 1건으로 보냅니다. 밤사이 해결된 항목은 뺍니다.
- **짝 맞추기**: 정체 알림이 실제로 나간 항목만 해결 알림을 보냅니다.
- **실패 처리**: 전송에 실패한 알림은 기록해 두고 명령으로 다시 보냅니다. 그사이 닫힌 항목은 건너뜁니다.

### 4-3. 근거를 검사하는 AI MR 초안 *(담당)*

AI에게 MR 본문을 맡기면 커밋에 없는 내용을 지어낼 수 있습니다. 그래서 AI의 답을 그대로 쓰지 않고 서버가 검사합니다.

1. 커밋, 바뀐 파일, 코드 diff, 이슈, 비슷한 지난 MR을 모읍니다.
2. AI는 작업 내용과 근거(커밋 번호, 파일 경로)를 JSON으로 답합니다.
3. 서버가 **실제로 있는 근거인지 확인하고, 근거가 없는 항목은 버립니다.**
4. AI가 빠뜨린 커밋은 "그 밖의 변경"으로 붙이고, 모두 버려지면 커밋 메시지로 채웁니다.
5. 팀 MR 템플릿에 맞춰 서버가 본문을 조립합니다.

코드 diff를 보내기 전에는 `.env`나 인증서 같은 파일을 빼고, 토큰이나 비밀번호로 보이는 값을 가립니다. GitLab이나 검색을 읽지 못해도 초안은 만들어집니다.

### 4-4. 서비스 하나로 여러 팀 쓰기 *(담당)*

처음에는 저장소 하나만 `.env`로 연결할 수 있었습니다. 한 사람이 여러 팀에 들어가는 경우를 위해 백엔드 API와 DB를 프로젝트별로 나누고, **파이프라인에서 프로젝트 하나에 묶여 있던 6곳을 모두 바꿨습니다.** ([설계 문서](docs/파이프라인_프로젝트여러개_설계.md))

- 개인 토큰 대신 저장소 하나의 읽기 권한만 가진 토큰을 받습니다.
- 비교만 하는 비밀 값은 해시로, 다시 써야 하는 값은 암호화해서 저장합니다.
- 내가 팀원이 아닌 프로젝트를 요청하면 404로 응답합니다.

---

## 5. 측정 결과

실제로 잰 값만 적었습니다.

| 항목 | 결과 | 측정 방법 |
|---|---|---|
| 웹훅 수신 → DB 저장 | **p50 2.9초 · p95 4.8초** | 실제 GitLab 웹훅 210건, 12/10~12/15, 노트북 Docker 한 대 |
| 60초 넘게 걸린 이벤트 | 6건 (최대 13분 22초) | 판정 작업을 새 버전으로 바꾸느라 멈춘 동안 Kafka에 쌓였다가 처리됨. 유실 없음 |
| Kafka 재시작 중 받은 웹훅 | 1건 중 유실 0건 | 파일에 쌓아두고 다시 보내 4분 40초 뒤 저장됨 |
| 자동 테스트 | **442개 통과** | 백엔드 273(SQLite), 감지 87, 정규화 38, 백필 18, 수신 13, Airflow 13 |

---

## 6. 주요 의사결정

| 결정 | 이유 | 고르지 않은 것 |
|---|---|---|
| 수신과 처리를 Kafka로 분리 | 처리기가 멈춰도 이벤트를 잃지 않고, 판정 로직을 고친 뒤 지난 이벤트로 다시 돌려볼 수 있음 | 바로 처리(재처리 불가), Redis 큐(오래 보관하고 처음부터 다시 읽는 용도가 아님) |
| 정체 판정은 Flink 타이머로 | 항목마다 정확한 마감 시각에 판정해야 함 | cron으로 DB 조회(확인이 늦어지고, 이미 닫힌 항목에 알림이 갈 수 있음) |
| 정규화 단계를 따로 둠 | GitLab 형식이 바뀌어도 판정 로직은 그대로 둘 수 있음 | 판정 작업에서 원본을 바로 해석 |
| 판정에는 AI를 쓰지 않음 | 같은 입력에 항상 같은 결과가 나와야 함 | 대화 내용을 AI로 추측 |
| 관리자가 프로젝트를 등록 *(담당)* | 웹훅은 어차피 저장소 관리자만 달 수 있고, 개인 토큰을 보관하지 않아도 됨 | OAuth 로그인(일정에 비해 얻는 것이 적음) |

자세한 비교는 [ADR](docs/ADR.md)에 있습니다.

---

## 7. 실제 데이터로 잡은 버그

직접 만든 테스트 데이터로는 모두 통과했지만, 실제 GitLab 웹훅을 연결하고 나서야 드러난 문제입니다.
원본 이벤트를 DB에 남겨둔 덕분에 어느 단계에서 틀렸는지 SQL로 좁혀갈 수 있었습니다.

| 증상 | 원인 | 해결 |
|---|---|---|
| 승인하자마자 머지 대기가 정체로 뜸 | GitLab은 승인할 때 MR의 `updated_at`을 바꾸지 않음. 몇 시간 전 시각부터 타이머가 돌았음 | 승인은 웹훅을 받은 시각을 기준으로 사용 |
| `[질문]` 코멘트가 감지되지 않음 | GitLab 새 편집기가 `\[질문\]`으로 바꿔 저장함 | 판정 전에 원래 글자로 되돌림 |
| 코멘트 제목에 머리말이 두 번 나옴 | 머리말을 떼는 규칙이 판정과 화면에서 서로 달랐음 | 같은 규칙으로 통일 |
| 연결 상태가 항상 "이벤트 없음" | 값을 읽기만 하고 채우는 곳이 없었음. 서로 상대가 채운다고 생각한 칸이었음 | API가 최신 이벤트 시각을 직접 조회 |

---

## 8. 한계와 다음 단계

- **컨벤션을 지키지 않은 요청은 놓칩니다.** 머리말 없는 코멘트나 리뷰어 없는 MR도 안내하는 기능을 계획만 하고 구현하지 않았습니다.
- **대기 시간은 모든 프로젝트가 같이 씁니다.** 알림 설정은 프로젝트별로 나눴지만, 대기 시간까지 나누려면 Flink 판정도 고쳐야 합니다.
- **노트북 한 대에서만 돌려봤습니다.** Kafka 브로커가 하나라 브로커 장애에 약하고, 많은 팀이 동시에 쓰는 상황은 측정하지 못했습니다.

---

## 9. 실행 방법

Docker Desktop이 필요합니다.

```bash
cp .env.example .env              # 값 채우기
docker compose up -d --build
docker compose exec backend python manage.py load_config --password <비밀번호>
```

`http://localhost:3000`으로 접속합니다. 화면만 보고 싶으면 백엔드 없이 예시 데이터로 띄울 수 있습니다.

```bash
cd frontend && npm install
cp .env.example .env              # VITE_USE_MOCK=true
npm run dev                       # http://localhost:5173
```

환경 변수, 포트, 웹훅 연결, 백필, 테스트 방법은 [실행 가이드](docs/실행가이드.md)에 정리했습니다.

---

## 10. 폴더와 문서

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

| 문서 | 내용 |
|---|---|
| [기획서](docs/기획서_ver2.md) · [기능정의서](docs/기능정의서.md) | 문제, 사용자, 기능 범위 |
| [협업 컨벤션](docs/협업_컨벤션_시나리오.md) · [판정 규칙](docs/판정규칙정리.md) | 팀이 지키는 규칙과 항목이 열리고 닫히는 조건 |
| [ERD](docs/ERD.md) · [API 명세](docs/API명세서.md) · [Kafka 명세](docs/Kafka메시지명세서.md) | 데이터와 API 형식 |
| [ADR](docs/ADR.md) · [여러 프로젝트 설계](docs/파이프라인_프로젝트여러개_설계.md) | 기술 결정 기록 |
| [개발 컨벤션](docs/개발컨벤션.md) | 브랜치, 커밋, MR 규칙 |
