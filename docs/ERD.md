# ERD + 테이블 정의서

> Dec 19, 2026 / v0.4 (12/21 코드값 추가, 12/22 일정·알림 설정 칸) / 작성: 은아 · 승인: 성현
> 기준: [협업 컨벤션 시나리오](협업_컨벤션_시나리오.md) v1.3 · [판정규칙정리](판정규칙정리.md) v2.5 · [Kafka 메시지 명세서](Kafka메시지명세서.md) v1.6
> 마이그레이션: 이 문서의 테이블·칸은 모두 반영돼 있다(MVP #23, 확장 #29·#32, v0.4 #38, 12/22 일정·알림 설정). 7장 끝 "마이그레이션 할 일" 표가 그 기록이다.
> v0.4 (12/19): 프로젝트 여러 개 연결([ADR-002](ADR.md#adr-002-프로젝트-여러-개를-연결하고-화면에서-고른다)). `projects` 비밀 값 칸, `project_members`·`project_member_roles`(역할도 프로젝트별), `schedules.project_id`.

테이블은 전부 Django 마이그레이션으로 만든다(`backend/`). 개발하면서 계속 고치고, 바꿀 때는 맨 아래 변경 이력에 한 줄 남긴다. 그림과 표가 다르면 **표가 맞는 것**으로 한다.

**목차**

1. [공통 규칙](#1-공통-규칙)
2. [다이어그램](#2-다이어그램)
3. [테이블 목록과 쓰는 쪽](#3-테이블-목록과-쓰는-쪽)
4. [테이블 정의](#4-테이블-정의)
5. [코드값 (enum)](#5-코드값-enum)
6. [확인 필요](#6-확인-필요)
7. [변경 이력](#7-변경-이력)

<br>

---

## 1. 공통 규칙

- **이름**: 테이블·컬럼 모두 snake_case, 테이블은 복수형 (`items`, `members`)
- **시각**: `timestamptz`, UTC로 저장. 화면에서만 한국 시간으로 바꾼다
- **빈 값**: 값이 없으면 `NULL`. 빈 문자열(`''`)로 대신하지 않는다
- **코드값**: enum은 `varchar` + Django `choices`로 둔다. DB enum 타입은 쓰지 않는다(값 추가 때 마이그레이션이 가벼움)
- **JSON**: 구조가 자주 바뀌는 값(웹훅 원본, 의미 비교 결과)만 `jsonb`. 조회 조건에 쓰는 값은 컬럼으로 뺀다
- **ID**: 기본은 `bigint` 자동 증가. 단, `projects.id`는 GitLab 프로젝트 ID를 그대로 쓴다

<br>

---

## 2. 다이어그램

```mermaid
erDiagram
    auth_user ||--o| members : "로그인 계정"
    members }o--o{ roles : "member_roles (v0.4부터 안 씀)"
    projects ||--o{ project_members : ""
    members ||--o{ project_members : "참여 (v0.4)"
    project_members }o--o{ roles : "project_member_roles (v0.4)"
    projects ||--o{ schedules : "v0.4"
    rules }o--o{ roles : "rule_roles"

    projects ||--o{ events : ""
    projects ||--o{ items : ""
    members ||--o{ events : "actor"

    members ||--o{ items : "actor (요청한 사람)"
    items ||--|{ item_recipients : ""
    members ||--o{ item_recipients : "받는 사람"
    items ||--o{ sent_notifications : ""
    members ||--o{ schedules : "등록한 사람"
    members ||--o{ mr_drafts : "만든 사람 (확장)"
    projects ||--o{ mr_drafts : ""
    events }o..o{ mr_drafts : "같은 branch의 push·commit을 근거로 (FK 없음)"

    members {
        bigint id PK
        varchar name
        varchar gitlab_username UK
        varchar mm_username UK
    }
    roles {
        varchar code PK
        varchar name
    }
    projects {
        bigint id PK "GitLab 프로젝트 ID"
        varchar path
        varchar mm_channel_id
        varchar gitlab_webhook_secret_hash
        text gitlab_api_token_enc
    }
    project_members {
        bigint project_id FK
        bigint member_id FK
    }
    rules {
        bigint id PK
        jsonb patterns
        varchar subtype
        bool notify_all
        bool include_recent_worker
    }
    events {
        bigint id PK
        varchar dedup_key UK
        varchar event_type
        varchar branch
        timestamptz occurred_at
        jsonb data
    }
    items {
        bigint id PK
        varchar item_key UK
        varchar kind
        varchar subtype
        varchar status
        timestamptz due_at
    }
    item_recipients {
        bigint item_id FK
        bigint member_id FK
        varchar reason
    }
    sent_notifications {
        varchar message_id PK
        bigint item_id FK
        varchar status
    }
    mr_drafts {
        bigint id PK
        bigint project_id FK
        varchar branch
        varchar based_on_after_sha
        jsonb sources
    }
    schedules {
        bigint id PK
        bigint project_id FK
        date date
        date end_date
        time time
        time end_time
        varchar title
        varchar type
    }
```

설정값 두 테이블(`detection_settings`는 한 줄, `notification_settings`는 프로젝트마다 한 줄)은 그림에서 뺐다. `item_commits`(v0.2부터)와 `item_actions`(v0.3부터)는 안 써서 그림에서 뺐다(테이블은 남아 있음). `rules`는 확장 항목 `change`용이라 MVP에서는 안 읽는다. `events`와 `mr_drafts` 사이 점선은 외래 키가 아니라 `(project_id, branch)`로 찾는 관계다(4장 "MR 메시지 작성 데이터").

<br>

---

## 3. 테이블 목록과 쓰는 쪽

항목 상태는 Flink만 쓴다(Kafka 명세 8장). v0.3부터 화면에 항목 버튼이 없어서 백엔드는 항목을 읽기만 한다. 백엔드가 쓰는 건 설정 테이블과 `schedules`다.

| 테이블 | 내용 | 쓰는 쪽 | 읽는 쪽 |
|---|---|---|---|
| `members` | 팀원, GitLab·MM 계정 연결 | 백엔드(설정 API) | Flink, 백엔드 |
| `roles` · `member_roles` | 역할 코드(프론트·백엔드·데이터)와 팀원 연결. **v0.4부터 `member_roles`는 안 씀**(→ `project_member_roles`) | 백엔드(설정 API) | Flink, 백엔드 |
| `projects` | 연결한 프로젝트 = GitLab 레포 + MM 채널 + 그 둘의 비밀 값(v0.4). 여러 줄 | 백엔드(관리자 화면 `/admin`, `load_config`) | 백엔드, 수신·정규화·Flink·백필·Spark |
| `project_members` · `project_member_roles` | **v0.4.** 프로젝트별 팀원과 그 프로젝트에서의 역할. 드롭다운에 보이는 프로젝트, 팀 현황·설정의 팀원 칸이 이걸로 정해진다 | 백엔드(관리자 화면, 설정 API) | 백엔드, Flink |
| `rules` · `rule_roles` | **확장.** 리뷰어 필요 규칙(파일 패턴 → 리뷰어로 있어야 할 역할) | (확장 때) 백엔드 설정 API | Flink |
| `detection_settings` | 감지 기준값 (한 줄) | 백엔드(설정 API) | Flink, 백엔드 |
| `notification_settings` | 알림 설정 (프로젝트마다 한 줄, 12/22) | 백엔드(설정 API) | 알림 서비스, 백엔드 |
| `events` | `events.collab`에 들어온 모든 이벤트 | Flink | 백엔드(상세 코멘트 스레드, MR 메시지 작성) |
| `items` | 항목과 상태 | **Flink** | 백엔드 |
| `item_recipients` | 항목별 받는 사람과 근거 | **Flink** | 백엔드 |
| `item_commits` | v0.2부터 안 씀 (v1 변경 항목의 커밋 묶음) | — | — |
| `item_actions` | v0.3부터 안 씀 ([관련 없어요] 버튼 삭제) | — | — |
| `schedules` | 팀 일정 캘린더 (직접 등록). v0.4부터 프로젝트별 | 백엔드(일정 API) | 백엔드 |
| `mr_drafts` | **확장.** MR 메시지 작성에서 AI가 만든 초안 | 백엔드(MR 메시지 API) | 백엔드 |
| `mr_writer_settings` | **확장.** MR 메시지 작성 설정 (한 줄). 코드 diff 보내기 | 백엔드(설정 API) | 백엔드 |
| `sent_notifications` | 보낸 MM 알림 | 알림 서비스 | 알림 서비스, 백엔드(처리 이력) |

<br>

---

## 4. 테이블 정의

### members (팀원)

설정의 팀원 표. 여기에 없는 GitLab·MM 계정은 봇으로 보고 항목을 만들지 않는다(판정규칙 5장).

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | `member_id`. Kafka 메시지와 API에서 이 값을 쓴다 |
| user_id | int | Y | FK → auth_user, UNIQUE | 로그인 계정. 시연용 계정은 없을 수 있음 |
| name | varchar(50) | N | | 표시 이름. 예: 사용자1 |
| gitlab_username | varchar(100) | N | UNIQUE | 예: `user1` |
| gitlab_user_id | bigint | Y | UNIQUE | 웹훅에 username이 없을 때 대조용 |
| mm_username | varchar(100) | Y | UNIQUE | 멘션에 쓴다. 비면 멘션 없이 이름만 |
| emails | jsonb | N | 기본 `[]` | 커밋 작성자 이메일 목록. 웹훅 커밋엔 이메일만 와서 정규화가 이걸로 팀원을 찾는다 |
| owned_paths | jsonb | N | 기본 `[]` | 담당 경로 목록. 예: `["frontend/", "pipeline/"]` (설정 화면 표시용) |
| is_active | boolean | N | 기본 true | 빠진 팀원은 지우지 않고 false |
| created_at | timestamptz | N | | |
| updated_at | timestamptz | N | | |

### roles · member_roles (역할)

한 사람이 역할을 여러 개 가질 수 있다(예: 사용자1 = 프론트 · 데이터).

**v0.4부터 `member_roles`는 안 쓴다.** 역할은 프로젝트마다 다를 수 있어서 `project_member_roles`(아래 project_members)로 옮겼다. 마이그레이션 때 처음 프로젝트로 복사하고, 테이블은 지우지 않는다(예전 데이터 확인용). `roles`(코드 표)는 그대로 쓴다.

| 테이블 | 컬럼 | 타입 | 키·제약 | 설명 |
|---|---|---|---|---|
| roles | code | varchar(20) | PK | `frontend` · `backend` · `data` |
| roles | name | varchar(20) | | 프론트 · 백엔드 · 데이터 |
| member_roles | member_id | bigint | FK, (member_id, role_code) UNIQUE | |
| member_roles | role_code | varchar(20) | FK → roles | |

### projects (연결)

v0.4부터 여러 줄이다. 한 줄 = GitLab 레포 하나 + MM 채널 하나. 관리자가 Django 관리자 화면(`/admin`)에서 등록한다([ADR-002](ADR.md#adr-002-프로젝트-여러-개를-연결하고-화면에서-고른다)). 처음 한 줄은 `load_config`가 `.env` 값(`GITLAB_PROJECT_ID` 등)으로 만든다.

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | **GitLab 프로젝트 ID 그대로** (Kafka 메시지의 `project_id`) |
| path | varchar(200) | N | | 예: `tjdgus1947/final-pjt`. 드롭다운에는 마지막 칸(`final-pjt`)을 보여 준다 |
| web_url | varchar(300) | N | | GitLab 링크 만들 때 앞부분 |
| default_branch | varchar(100) | N | 기본 `develop` | |
| mm_channel_id | varchar(50) | Y | UNIQUE (v0.4) | MM 메시지가 어느 프로젝트 것인지 이 값으로 찾는다. 채널 하나는 프로젝트 하나에만 |
| mm_channel_name | varchar(100) | Y | | 예: `final-pjt`. 설정 화면 연결 상태에 `#final-pjt`로 보인다 |
| gitlab_webhook_secret_hash | varchar(64) | Y | | **v0.4.** GitLab 웹훅 secret(`X-Gitlab-Token`)의 SHA-256 hex. 수신 서비스는 받은 값을 해시해서 비교한다 |
| gitlab_api_token_enc | text | Y | | **v0.4.** GitLab Project Access Token(`read_api`)을 Fernet으로 암호화한 값. MR 메시지 작성·진행 막대·백필이 쓴다 |
| mm_outgoing_token_hash | varchar(64) | Y | | **v0.4.** MM Outgoing 웹훅 토큰의 SHA-256 hex |
| mm_incoming_webhook_url_enc | text | Y | | **v0.4.** MM Incoming 웹훅 URL을 Fernet으로 암호화한 값. 그 프로젝트의 알림이 이 채널로 간다 |
| is_active | boolean | N | 기본 true | **v0.4.** 연결을 끊은 프로젝트는 지우지 않고 false. 드롭다운에서 빠진다 |
| created_at | timestamptz | N | | **v0.4** |
| last_gitlab_event_at | timestamptz | Y | | **안 씀**(12/15). 채우는 곳이 없어서 설정 화면 "마지막 이벤트"는 `events`(`source = gitlab`)의 가장 늦은 `received_at`으로 계산한다 |
| last_mm_event_at | timestamptz | Y | | **안 씀**(12/15). "마지막 메시지"는 `events`(`source = mattermost`)의 가장 늦은 `received_at` |

**비밀 값 (v0.4)**: v0.3까지는 `.env`에 하나씩 뒀다. 프로젝트가 여러 개라 v0.4부터 이 테이블에 둔다.
- 비교만 하는 값(웹훅 secret, Outgoing 토큰)은 `_hash`(SHA-256), 꺼내 써야 하는 값(API 토큰, Incoming URL)은 `_enc`(Fernet, 키 = `.env`의 `SECRETS_ENCRYPTION_KEY`)로 둔다. 평문은 저장하지 않는다.
- 관리자 화면은 넣기만 하고 저장한 값을 다시 보여 주지 않는다. API 응답에도 넣지 않는다.
- 비어 있으면 `.env`의 같은 값으로 대신한다(처음 프로젝트를 위한 호환. 발표 뒤에 뺄 예정, [파이프라인 설계](파이프라인_프로젝트여러개_설계.md) 3장).

### project_members (프로젝트별 팀원) — v0.4 새로

누가 어느 프로젝트의 팀원이고 거기서 어떤 역할인지. 화면 드롭다운에는 내가 들어 있는 프로젝트만 보이고, 팀 현황·설정 팀원 표는 지금 고른 프로젝트의 팀원과 역할을 보여 준다. 이름과 GitLab·MM 계정은 지금처럼 `members`에 사람마다 하나고, **역할만 프로젝트마다 따로**다(확인 필요 9). 예: 사용자1은 A 프로젝트에서 프론트, B 프로젝트에서 데이터.

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | |
| project_id | bigint | N | FK → projects, (project_id, member_id) UNIQUE | |
| member_id | bigint | N | FK → members | |
| created_at | timestamptz | N | | |

`project_member_roles (project_member_id FK → project_members, role_code FK → roles, (project_member_id, role_code) UNIQUE)` — 그 프로젝트에서의 역할. 여러 개일 수 있고 비어 있어도 된다. 팀원이 프로젝트에서 빠지면 같이 지워진다(CASCADE).

`load_config`는 처음 프로젝트에 `members.json`의 팀원을 모두 넣는다. 역할은 `members.json`의 `roles`로 채운다. 팀원이 프로젝트에서 빠지면 행을 지운다(`members.is_active`는 그대로). 항목의 받는 사람은 그 프로젝트 팀원 중에서만 고르고, 리뷰어 필요 규칙(확장)은 그 프로젝트에서의 역할로 본다(12/19 #38).

### rules · rule_roles (리뷰어 필요 규칙)

**확장(MVP에서 끔).** `change`(리뷰어 필요) 항목을 만드는 기준. Ready MR이 이 패턴의 파일을 바꿨는데 이 규칙의 역할을 가진 사람(작성자 제외)이 리뷰어에 없으면 항목이 열린다. Flink가 60초마다 다시 읽는다.

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | **바꾸지 않는다.** `change` 항목의 `item_key`(`change:{project}:{mr}:{rule_id}`)에 들어간다 |
| patterns | jsonb | N | | glob 패턴 목록. 규칙 하나에 여러 개. 예: `["docker-compose.yml", "requirements.txt", "package.json"]` (API `patterns`와 같은 모양) |
| subtype | varchar(30) | N | | 5장 `subtype` 값. `change` 항목의 `subtype`이 된다 |
| notify_all | boolean | N | 기본 false | true면 작성자 말고 아무 팀원이나 리뷰어면 된다 |
| include_recent_worker | boolean | N | 기본 false | **v0.2부터 안 씀.** Flink가 아직 이 칸을 SELECT하므로 지우지 않는다 |
| notice_text | varchar(200) | Y | | 안내 문구. `change` 항목의 `summary[1]`과 알림에 같이 나간다 |
| enabled | boolean | N | 기본 true | 설정 화면 "사용" |
| sort_order | int | N | 기본 0 | 화면 표시 순서 |
| created_at · updated_at | timestamptz | N | | |

`rule_roles (rule_id FK, role_code FK)` — 리뷰어로 있어야 할 역할. `notify_all`이 true면 비워둔다. 규칙은 모든 프로젝트 공통이고, "그 역할의 사람"은 MR이 있는 프로젝트의 `project_member_roles`로 찾는다(v0.4).

초깃값 (`config/rules.json`, id 1~5):

| id | patterns | subtype | 리뷰어로 있어야 할 사람 | notice_text |
|---|---|---|---|---|
| 1 | `docs/openapi.json` | `api_breaking` | 프론트 역할 | API 응답이 바뀌었어요. 프론트 확인이 필요해요 |
| 2 | `**/migrations/*.py` | `db_migration` | 아무 팀원 (`notify_all`) | pull 후 migrate 필요 |
| 3 | `docker-compose.yml`, `**/requirements.txt`, `**/package.json` | `dependency` | 아무 팀원 (`notify_all`) | pull 후 다시 빌드 필요 |
| 4 | `.env.example` | `env` | 아무 팀원 (`notify_all`) | 새 환경변수 설정 필요 |
| 5 | `backend/**/models.py` | `model` | 없음 (역할도 `notify_all`도 없어서 항목이 안 생김) | 모델 필드 변경 확인 필요 |

규칙 5는 v1의 "최근 작업자"로만 알리던 규칙이라 v0.2에서는 효과가 없다. 확장에서 `change`를 켤 때 정한다(확인 필요 5번).

### detection_settings (감지 기준값)

한 줄짜리 테이블(id = 1). kind마다 대기 시간 하나(판정규칙 8장). MVP 화면·API는 `review` · `comment` · `merge` · `issue` 4칸만 쓴다. 바뀐 값은 60초 안에 Flink에 반영되고 새로 생기는 항목부터 적용한다. Flink는 칸이 없으면 그 칸만 기본값으로 쓰므로, 마이그레이션 뒤 잡을 다시 올리지 않아도 된다.

| 컬럼 | 타입 | 초깃값 | 쓰이는 곳 |
|---|---|---|---|
| review_wait_minutes | int | 1440 (24시간) | `review` 대기 → 정체. **v0.1 초깃값 240에서 바뀜** |
| comment_wait_minutes | int | 1440 | `comment`, `issue_comment` (같이 씀) |
| mm_wait_minutes | int | 1440 | `mm` (확장) |
| unassigned_wait_minutes | int | 2880 (48시간) | `unassigned` (확장) |
| issue_wait_minutes | int | 4320 (72시간) | `issue` |
| merge_wait_minutes | int | 1440 | `merge` |
| change_wait_minutes | int | 120 (2시간) | `change` (확장) |
| updated_at | timestamptz | | |
| updated_by | bigint FK → members | | |

v0.1의 `mention_window_before_minutes` · `recent_worker_days` · `recent_worker_min_commits` · `participating_days`는 v0.2에서 안 쓴다. 칸은 남아 있다(members 0004는 새 칸 추가만 했다). 설정 API에서는 내려주지 않는다.

마이그레이션 `members/0004_wait_minutes_by_kind`: 새 칸 5개 추가, `review_wait_minutes` 기본값 240 → 1440. 이미 있는 줄은 화면에서 안 바꾼 옛 기본값(240)일 때만 1440으로 올린다.

### notification_settings (알림 설정)

프로젝트마다 한 줄(12/22부터. 그 전엔 모든 프로젝트 공통 한 줄 id = 1). 알림이 그 프로젝트 채널로 가서 팀마다 정하게 했다. 줄이 없는 프로젝트는 처음 읽을 때 기본값으로 만든다.

| 컬럼 | 타입 | 초깃값 | 설명 |
|---|---|---|---|
| project_id | bigint | | FK → `projects`, UNIQUE. 프로젝트가 지워지면 같이 지움 |
| gap_alert_enabled | boolean | true | 정체 생기면 MM 알림 |
| cc_actor | boolean | true | 바꾼 사람 cc 멘션 |
| close_alert_enabled | boolean | true | 닫힘 한 줄 |
| quiet_start | time | 22:00 | 조용한 시간 시작 (한국 시간) |
| quiet_end | time | 08:00 | 조용한 시간 끝 (한국 시간) |
| updated_at | timestamptz | | |
| updated_by | bigint | null | FK → `members`. 마지막으로 저장한 사람 (12/22) |

조용한 시간만 예외로 한국 시간 기준이다. "밤 10시"는 사람 기준이라 UTC로 바꾸면 헷갈린다.

### events (이벤트)

`events.collab`에 들어온 이벤트를 Flink가 그대로 쌓는다. 처리 이력, 상세 화면의 코멘트 스레드(`note_created`, 고친 코멘트는 `note_updated`), MR 메시지 작성(확장)의 근거로 쓴다.

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | |
| event_id | uuid | N | UNIQUE | 정규화가 만든 UUID |
| dedup_key | varchar(200) | N | **UNIQUE** | 중복 차단 (Kafka 명세 5장) |
| schema_version | smallint | N | | |
| source | varchar(20) | N | INDEX | `gitlab` · `mattermost` (`app`은 옛 버튼 이벤트) |
| event_type | varchar(30) | N | INDEX | `push`, `commit`, `mr_opened`, `note_created`, `note_updated`(12/20) … (Kafka 명세 4장) |
| project_id | bigint | N | FK → projects | |
| actor_member_id | bigint | Y | FK → members | null이면 팀원 아님(봇) |
| commit_sha | varchar(40) | Y | INDEX | refs에서 뺀 조회용 컬럼 |
| branch | varchar(200) | Y | | |
| mr_iid | int | Y | INDEX | |
| issue_iid | int | Y | | |
| post_id | varchar(50) | Y | | MM 메시지 |
| item_id | bigint | Y | FK → items | v1.3까지의 버튼 이벤트용. 지금은 비어 있다 |
| data | jsonb | N | | event_type마다 다른 내용 |
| occurred_at | timestamptz | N | INDEX | 판정 기준 시각 |
| received_at | timestamptz | N | | 감지 지연 측정용 |
| stored_at | timestamptz | N | 기본 now() | |

### items (항목)

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | 항목 ID. MM 링크 `/items/{id}` |
| item_key | varchar(300) | N | **UNIQUE** | Flink가 만드는 자연 키. upsert 기준. 아래 "item_key 규칙" 참고. 예: `change:1234:1:a1b2c3d`, `review:1234:7:2` |
| project_id | bigint | N | FK → projects | |
| kind | varchar(20) | N | INDEX | MVP 5가지 `review` · `comment` · `issue_comment` · `merge` · `issue`, 확장 3가지 `mm` · `unassigned` · `change` (5장) |
| subtype | varchar(30) | Y | | `review` · `comment` · `issue_comment` · `change`만. 5장 |
| status | varchar(20) | N | INDEX | `waiting` · `gap` · `resolved` · `dismissed` |
| title | varchar(300) | N | | 예: `MR !7 로그인 화면`, `#14 README 정리`, `MM: @tjdgus1947 !9 …` |
| summary | jsonb | N | 기본 `[]` | 한 줄 요약 목록. `comment`·`issue_comment`는 `summary[0]` = 코멘트 본문(200자). 확장 `change`는 `["DB 변경 파일(…)인데 리뷰어가 없어요. …", 안내 문구]` |
| actor_member_id | bigint | N | FK → members, INDEX | 요청한 사람. kind별로 API 명세서 2장 표 (리뷰·머지 = MR 작성자, 코멘트·이슈 코멘트 = 코멘트 단 사람, 이슈 = 이슈 작성자) |
| target_commit_sha | varchar(40) | Y | | **v0.2부터 안 씀.** Flink가 NULL로 INSERT하므로 칸은 지우지 않는다 |
| target_mr_iid | int | Y | | MR 항목(`review`·`comment`·`merge`·`change`), MR을 가리킨 `mm` |
| target_branch | varchar(200) | Y | | MR 소스 브랜치. 이슈 번호를 앞 숫자에서 뽑는다(`12-로그인-기능` → 12) |
| files | jsonb | N | 기본 `[]` | `change`에서 규칙에 걸린 파일 경로 |
| spec_diff | jsonb | Y | | **v0.2부터 안 씀.** Flink가 NULL로 INSERT하므로 칸은 지우지 않는다 |
| changed_at | timestamptz | N | | 원인 이벤트의 `occurred_at` |
| due_at | timestamptz | N | | 이때까지 안 닫히면 정체 (`changed_at` + kind별 대기 시간) |
| gap_at | timestamptz | Y | | 정체된 시각 |
| resolved_at | timestamptz | Y | | `resolved`·`dismissed`가 된 시각 |
| resolution_method | varchar(10) | Y | | `auto`. `manual`은 v0.2 [관련 없어요]와 `cleanup_v1_items.sql`로 닫힌 옛 항목에만 있다 |
| resolution_signal | varchar(30) | Y | | 5장 `signal` 값 |
| resolved_by_member_id | bigint | Y | FK → members | 닫은 사람. 자동이면 그 행동을 한 사람(승인·머지·답글·담당 지정) |
| created_at | timestamptz | N | | 항목이 처음 쓰인 시각 (감지 지연 측정 끝점) |
| updated_at | timestamptz | N | | |

인덱스: `(status, kind)`, `(actor_member_id, status)`. 열린 항목 조회가 대부분이다.

이슈 번호와 GitLab URL은 칸이 없다. API가 `item_key`·`target_branch`·`projects.web_url`로 만든다(`items/presenters.py` `issue_iid`, 확인 필요 6번).

**item_key 규칙** (Flink가 만든다, 판정규칙 4장)

| kind | 형식 | 예 | 하나당 |
|---|---|---|---|
| `review` | `review:{project}:{mr_iid}:{리뷰어 member_id}` | `review:1234:7:1` | 리뷰어 한 명 |
| `comment` | `comment:{project}:{mr_iid}:{discussion_id}` | `comment:1234:7:9f3a…` | MR 코멘트 스레드 하나 |
| `issue_comment` | `issue_comment:{project}:{issue_iid}:{discussion_id}` | `issue_comment:1234:16:4be1…` | 이슈 코멘트 스레드 하나 (v0.3 새로) |
| `mm` (확장) | `mm:{project}:{post_id}:mr{iid}` · `…:is{iid}` | `mm:1234:abc123:mr9` | MM 글 하나의 번호 하나 |
| `unassigned` (확장) | `unassigned:{project}:{issue_iid}` | `unassigned:1234:14` | 이슈 하나 |
| `issue` | `issue:{project}:{issue_iid}` | `issue:1234:15` | 이슈 하나 |
| `merge` | `merge:{project}:{mr_iid}` | `merge:1234:6` | MR 하나 |
| `change` (확장) | `change:{project}:{mr_iid}:{rule_id}` | `change:1234:11:2` | MR 하나의 규칙 하나 |

같은 이벤트를 다시 넣어도 같은 키가 나와야 해서(리플레이) 순번 대신 대상 번호를 쓴다. `review`는 승인 취소로 다시 열리면 같은 키의 항목이 다시 `waiting`이 된다.

12/14 전 형식(`change:{project}:{rule_id}:{sha}`, `review:…:{계기}`, `person:…`)은 Flink가 재시작 복구에서 건너뛰고, 열려 있던 것은 `scripts/cleanup_v1_items.sql`로 닫는다(확인 필요 7번).

**항목 하나에 받는 사람이 여럿일 수 있다** (MVP에서는 Approve한 리뷰어가 둘 이상인 `merge`, 확장에서는 `mm`·`unassigned`). 사람은 `item_recipients`에 한 줄씩 담는다.

### item_recipients (받는 사람)

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | |
| item_id | bigint | N | FK → items, (item_id, member_id) UNIQUE | |
| member_id | bigint | N | FK → members, INDEX | |
| reason | varchar(20) | N | | MVP `reviewer` · `author` · `assignee`, 확장 `mentioned` · `team` · `rule` (5장) |
| role_code | varchar(20) | Y | FK → roles | v0.2에서는 비어 있다 (v1 규칙 항목용) |
| acknowledged_at | timestamptz | Y | | 확장 `mm`용. 멘션된 사람마다 GitLab에서 반응한 시각(모두 반응해야 닫힘). MVP에서는 비어 있다 |
| dismissed_at | timestamptz | Y | | 이 사람이 빠진 시각(리뷰어에서 빠짐, 이슈 담당자가 바뀜). 남은 사람이 없으면 항목이 `dismissed`로 닫힘 |

`merge`(확장 `unassigned`)는 그 일(머지, 담당자 지정)이 일어나면 받는 사람 모두 한 번에 닫힌다. `issue`는 담당자가 바뀌면 빠진 사람은 `dismissed_at`, 새 사람은 줄이 추가된다.

### item_commits (항목에 묶인 커밋) — v0.2부터 안 씀

v1 변경 항목이 커밋을 묶던 테이블. v0.2의 `change`는 MR 단위라 커밋을 묶지 않는다(Kafka 명세 v1.3 "`item_commits` 안 씀"). 예전 행이 남아 있을 수 있어 테이블은 지우지 않는다.

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| item_id | bigint | N | FK, (item_id, commit_sha) UNIQUE | |
| commit_sha | varchar(40) | N | INDEX | |
| added_at | timestamptz | N | | |

### item_actions (버튼 기록): v0.3부터 안 씀

[관련 없어요] 버튼을 없애서 새 행이 생기지 않는다. 예전 행이 있어서 테이블은 지우지 않는다.

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | `action_id` (Kafka `app:action:{action_id}`) |
| item_id | bigint | N | FK → items, INDEX | |
| member_id | bigint | N | FK → members | 누른 사람 |
| action | varchar(20) | N | | `dismiss`만 (v0.2). 예전 행에 `delivered` · `share` · `acknowledge`가 있을 수 있다 |
| shared_post_id | varchar(50) | Y | | **v0.2부터 안 씀** ([지금 공유하기] 삭제) |
| published_at | timestamptz | Y | | Kafka 발행 성공 시각. null이면 재발행 대상 |
| created_at | timestamptz | N | | |


### sent_notifications (보낸 알림)

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| message_id | varchar(120) | N | PK | `gap_opened:` · `gap_closed:` + `item_key`. 예: `gap_opened:review:1234:7:1`. 같은 값이 오면 다시 안 보낸다 |
| item_id | bigint | Y | FK → items | Flink가 DB에 항목을 쓰기 전까지 `gaps.events`의 `item.id`가 `null`이라 비어 있을 수 있다 |
| item_key | varchar(300) | N | INDEX | 항목 자연 키. `item_id`가 없어도 이걸로 찾는다 |
| type | varchar(20) | N | | `gap_opened` · `gap_closed` |
| status | varchar(20) | N | | `held`(조용한 시간) · `sent` · `skipped`(보류 중 닫힘) · `failed` |
| hold_until | timestamptz | Y | | 조용한 시간이면 보낼 시각 |
| payload | jsonb | Y | | 받은 `gaps.events` 메시지 그대로. 보류·실패한 알림을 나중에 보낼 때 문구를 다시 만든다 |
| sent_at | timestamptz | Y | | |
| created_at | timestamptz | N | | |

### schedules (일정 캘린더) — v0.3 새로

팀 현황 아래 캘린더. 팀이 직접 등록한다(GitLab과 연동 안 함). 같은 프로젝트 팀원은 같은 캘린더를 본다(v0.4부터 프로젝트별). 추가는 그 프로젝트 팀원 누구나, 수정·삭제는 등록한 사람만 한다(API 명세 4.4).

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | |
| project_id | bigint | N | FK → projects, INDEX (project_id, date) | **v0.4.** 마이그레이션 때 있던 일정은 처음 프로젝트(`GITLAB_PROJECT_ID`)로 채운다 |
| date | date | N | INDEX | **한국 날짜**. 캘린더 칸 기준이라 UTC로 바꾸지 않는다 |
| end_date | date | Y | | **12/22.** 여러 날 일정의 끝나는 날짜(한국). `date`보다 뒤. 하루짜리는 비운다 (`schedules/0004`) |
| time | time | Y | | 한국 시간. 없으면 하루 종일 |
| end_time | time | Y | | **12/22.** 끝나는 시간(한국). `time`이 있을 때만. 하루짜리면 `time`보다 뒤 (`schedules/0003`) |
| title | varchar(100) | N | | 예: 확장 범위 회의 |
| type | varchar(20) | N | 기본 `event` | `event`(일정) · `deadline`(마감) |
| memo | varchar(500) | Y | | |
| created_by_member_id | bigint | N | FK → members | 등록한 사람 |
| created_at · updated_at | timestamptz | N | | |

조용한 시간처럼 사람 기준 날짜라 이 테이블만 한국 날짜·시간을 그대로 저장한다.

### MR 메시지 작성 데이터 (확장)

**push 목록은 테이블을 따로 만들지 않고 `events`에서 모은다.** 정규화가 push 하나를 `push` 이벤트 1개 + `commit` 이벤트 N개로 나눠 보내고(Kafka 명세 4장), Flink가 둘 다 `events`에 쌓는다. 화면의 "내 브랜치"와 "쌓인 push"는 이걸 브랜치로 묶어 만든다.

| 화면 | 만드는 방법 |
|---|---|
| 내 브랜치 목록 | `event_type = 'push'`이고 `actor_member_id` = 나인 행을 `branch`로 묶는다. `develop`·`main`·`master`·프로젝트 기본 브랜치는 뺀다(브랜치 삭제 push는 정규화가 안 보냄). 머지된 MR의 브랜치와 남길 커밋이 없는 브랜치도 뺀다. 최근 push 순 |
| Push 1 · 2 · 3 | `push` 행 하나가 Push 하나. `data.commit_shas[]`(오래된 순)로 그 push의 `commit` 행을 찾는다. **그 브랜치로 저장된 `commit` 행만** 쓴다: `commit`은 SHA마다 한 번만 저장되므로 develop을 머지해 오면서 같이 실려 온 develop 커밋은 이미 `branch = develop`으로 있어서 빠진다. `Merge …` 머지 커밋도 뺀다. 그래서 커밋이 하나도 안 남은 push는 숨긴다(`seq`는 남은 push끼리) |
| 브랜치의 push N · 커밋 M | 위에서 남은 push 수와 커밋 수. 브랜치 목록과 push 목록이 같은 계산(`mrwriter/collect.py`)을 써서 숫자가 어긋나지 않는다 |
| 초안이 오래됐나 (`stale`) | 그 브랜치 **마지막 push 행**(숨긴 push 포함)의 `after_sha` ≠ `mr_drafts.based_on_after_sha` |
| 커밋 메시지 · 바뀐 파일 | `commit` 행의 `data.message`, `data.files { added, modified, removed }` |
| 연결된 이슈 | 브랜치 이름 앞 숫자(`feature/18-…` → #18). 이슈 제목은 그 이슈의 마지막 `issue_changed` 행 |
| MR 여부 (MR 없음 / MR !9 · Draft) | 그 브랜치를 `source_branch`로 가진 마지막 MR 이벤트 행의 `data` (`iid`·`draft`·`target_branch`). **"본문 비어 있음"은 아직 못 보여 준다**: 정규화가 MR 본문을 안 실어서 API는 `description_empty: null` |

조회가 브랜치 기준이라 `events`에 인덱스 `(project_id, branch, occurred_at)`를 추가한다.

### mr_writer_settings (MR 메시지 작성 설정) — 확장

한 줄짜리(id = 1). 팀 전체에 적용된다. 템플릿 경로·제목 머리말·커밋 메시지·파일 이름·이슈 내용·이전 초안 보내기는 코드에 고정이라 칸이 없다.

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | 항상 1 |
| send_code_diff | boolean | N | 기본 true (#32) | 켜면 바뀐 코드 줄(GitLab compare diff)을 걸러서 AI에 보낸다. 소스 코드가 외부 AI로 나간다. 12/18부터 기본으로 켠다(`mrwriter/0003`: 사람이 저장한 적 없는 줄도 켬) |
| updated_at | timestamptz | N | | |
| updated_by | bigint | Y | FK → members | 마지막으로 바꾼 사람 |

### mr_drafts (AI 초안) — 확장

`events`와는 외래 키로 묶지 않는다. 초안 하나는 push 행 여러 개와 commit 행 여러 개를 근거로 쓰는데, 이걸 FK로 담으려면 연결 테이블이 필요하다. 대신 **같은 `(project_id, branch)`의 `push`·`commit` 행이 근거**이고, `based_on_after_sha`로 "어느 push까지 봤는지"를, `sources[].refs`로 "어느 커밋·파일에서 나온 묶음인지"를 남긴다. [다시 만들기]는 그 브랜치의 내 마지막 초안을 AI에 같이 보내고, `based_on_after_sha` 다음 push들의 커밋을 "새로 쌓인 커밋"으로 알려 준다(#32). `events`는 Flink만 쓰는 테이블이라, 백엔드 테이블이 거기에 FK를 걸지 않는 편이 안전하기도 하다(Flink가 지우거나 다시 넣어도 안 깨짐).

[MR 메시지 만들기]·[다시 만들기]를 누를 때마다 한 줄. 화면을 다시 열면 마지막 초안을 보여준다.

| 컬럼 | 타입 | NULL | 키·제약 | 설명 |
|---|---|---|---|---|
| id | bigint | N | PK | |
| project_id | bigint | N | FK → projects | |
| member_id | bigint | N | FK → members, INDEX | 만든 사람 (브랜치 주인) |
| branch | varchar(200) | N | INDEX | 소스 브랜치 |
| issue_iid | int | Y | | 브랜치 이름에서 찾은 이슈 |
| based_on_after_sha | varchar(40) | N | | 초안을 만들 때 마지막 push의 `after_sha`. 새 push가 오면 "push가 더 쌓였어요, 다시 만들기"를 띄운다 |
| push_count | int | N | | 근거로 쓴 push 수 ("push 3건 기준") |
| title | varchar(300) | N | | AI가 쓴 제목 |
| body | text | N | | AI가 쓴 본문 (템플릿 형식) |
| sources | jsonb | N | 기본 `[]` | "어디서 나온 내용인가". 본문의 Closes·작업 묶음·리뷰 포인트 한 줄마다 하나. `[{ "section": "작업 내용", "text": "로그인 폼 화면 추가", "refs": { "commit": ["a1c2e3f"], "file": ["frontend/src/validators.js"], "mr": ["!12"] } }]` (#32, `mr`은 검색이 찾은 비슷한 지난 MR). #32 전 행은 `{ "text", "type", "refs": [...] }`이고 API가 읽을 때 바꾼다 |
| past_mrs | jsonb | N | 기본 `[]` | 검색(F1306)이 찾아 AI에 보낸 비슷한 지난 MR `[{ "iid": 12, "title", "url" }]` (#32). 그중 근거로 쓴 것은 `sources[].refs.mr`에도 있다 |
| suggested_issue | jsonb | Y | | AI가 열린 이슈 중에서 추천한 관련 이슈 `{ "iid": 18, "title" }`. 본문의 `Closes`는 사람이 고른다 (#41) |
| tokens_used | integer | Y | | 이 초안에 쓴 토큰(GMS 응답 `usage.total_tokens`). 설정 연결 상태의 "이번 주 토큰" 합에 쓴다 (#32) |
| sent_diff | boolean | N | 기본 false | 코드 diff를 AI에 실제로 보냈는지 (설정 `send_code_diff`가 켜졌고 GitLab에서 diff를 읽었을 때 true) |
| model | varchar(50) | Y | | 쓴 LLM 이름 |
| created_at | timestamptz | N | | |

화면에서 고친 제목·본문은 [임시저장]을 누르면 그 브랜치의 내 마지막 초안 줄(`title`·`body`)을 덮어쓴다(12/21 #41, API 4.5 `PATCH`). 새 줄은 만들지 않는다. AI에 보낸 원문(프롬프트)은 저장하지 않는다.

### 처리 이력은 따로 저장하지 않는다

정체 상세의 처리 이력(감지 → 정체 → 알림 → 해결)은 `items`의 시각 컬럼과 `sent_notifications`를 시간순으로 합쳐 API에서 만든다. 코멘트 스레드(본문·답글)는 `events`의 `note_created`를 `discussion_id`로 모아 만들고, 고친 코멘트는 `note_updated`의 마지막 본문으로 바꿔 보여 준다(확인 필요 8).

<br>

---

## 5. 코드값 (enum)

| 컬럼 | 값 | 화면 표시 |
|---|---|---|
| `items.kind` | MVP: `review` · `comment` · `issue_comment` · `merge` · `issue` | 리뷰 요청 · 코멘트 답변(MR) · 코멘트 답변(이슈) · 머지 대기 · 이슈 처리. 화면 묶음은 리뷰 · 코멘트 · 머지 · 이슈 |
| | 확장: `mm` · `unassigned` · `change` | MM 요청 · 담당자 없음 · 리뷰어 필요 |
| `items.subtype` | `review`: `request` | 리뷰 요청 |
| | `comment` · `issue_comment`: `required` · `question` · `suggestion` | 필수 · 질문 · 제안 (코멘트 머리말) |
| | `change`: `api_breaking` · `api_additive` · `db_migration` · `dependency` · `env` · `model` | API 변경 · API 추가 · DB 변경 · 실행 환경 · 환경변수 · 공통 모델 (규칙 subtype) |
| | 나머지 kind | `NULL` |
| `items.status` | `waiting` · `gap` · `resolved` · `dismissed` | 대기 · 정체 · 해결 · 닫힘(리뷰어에서 빠짐·담당자 바뀜·승인 취소·MR이 머지 없이 닫힘·머리말을 지움) |
| `items.resolution_signal` | 자동: `mr_approved` · `mr_merged` · `mr_closed` · `mr_comment` · `issue_comment` · `resolved_reply` · `asker_resolved`(v2.2, 12/18) · `prefix_removed`(v2.4, 12/20) · `reviewer_removed` · `reviewer_added` · `assigned` · `unassigned` · `issue_closed` · `mr_unapproved` | 문구는 `backend/items/presenters.py` `closed_sentence` (MM 닫힘 알림과 같음). 화면은 `closed_text`가 보는 사람 입장으로 바꾼다(12/21) |
| | 수동: 없음 (v0.3). 옛 행에 `dismiss` · `acknowledge`가 있을 수 있다 | |
| `item_recipients.reason` | `reviewer` · `author` · `assignee` (확장 `mentioned` · `team` · `rule`) | 리뷰어 · 작성자 · 담당자 (멘션됨 · 팀 전체 · 규칙 역할) |
| `schedules.type` | `event` · `deadline` | 일정 · 마감 |
| `mr_drafts.sources[].type` | `commit` · `file` · `issue` · `branch` | 커밋 · 파일 · 이슈 · 브랜치명 |

v1 값(`kind` = `person`, `status` = `shared`, `reason` = `recent_worker`, signal `pulled`·`link_shared`·`delivered`·`share`, action `delivered`·`share`·`acknowledge`)은 `items/0003_convention_kinds`에서 Django `choices`에서 뺐다. 컬럼 타입은 그대로라 마이그레이션은 choices만 바꾼다. 12/14 전 형식으로 열려 있던 항목은 `scripts/cleanup_v1_items.sql`로 `dismissed`(`manual`, `dismiss`)로 닫는다. 지우지 않고 기록은 남긴다.

<br>

---

## 6. 확인 필요

1. ~~영향받는 사람이 여럿일 때 항목 수~~ → **항목 하나에 여러 명**으로 결정(12/8). `item_recipients` 유지
2. ~~`item_key` 만드는 규칙~~ → 결정(12/8). 4장 items의 "item_key 규칙" 참고. (그때 남은 변경(추측) `person` 항목은 12/14에 없앴다)
3. ~~리뷰 항목의 방향~~ → 결정(12/8). 처리자 = 요청을 보낸 쪽, 영향받는 사람 = 받아서 움직여야 하는 쪽으로 모든 종류를 통일. API의 리뷰 뒤집기는 없앤다. (12/8의 "차례가 바뀔 때마다 리뷰 항목을 새로 만들기"는 12/14 v0.2에서 바뀌었다: 리뷰는 리뷰어 차례 하나, 작성자 차례는 코멘트 항목)
4. ~~마일스톤~~ → **테이블 없이** 백엔드가 GitLab 마일스톤 API를 조회하고 5분 캐시하기로 결정(12/8). 스코프 컷 1순위라 테이블을 만들지 않는다
5. **규칙 5(`backend/**/models.py`)**: 최근 작업자로만 알리던 규칙이라 항목이 안 생긴다. `change`가 확장으로 가서 **확장 때 정한다** — 공동. id는 1~5 그대로 둔다
6. ~~**이슈 번호·URL 칸**~~ → **칸 없이 백엔드가 계산**(12/14, #20). 이슈 항목은 `item_key`, MM은 `item_key`의 `is{번호}`, MR 항목은 브랜치 이름 앞 숫자. 나중에 칸을 추가하면 Flink INSERT도 같이 바꿔야 한다
7. ~~**12/14 전 항목**~~ → **`scripts/cleanup_v1_items.sql`로 관련 없음 처리**(12/14, #20). 지우지 않고 `dismissed`로 닫아 기록은 남긴다
8. ~~**코멘트 스레드 데이터**~~ → **결정(12/14)**: 정규화가 `events.data.body`에 본문을 2000자까지 싣는다. 상세 화면 스레드(API 4.6 `thread`)는 `note_created`를 `discussion_id`로 모아 `body`로 만든다. 칸 추가 없음
9. ~~**프로젝트별 역할 (v0.4)**~~ → **역할도 프로젝트별**(12/19, 은아). `project_member_roles`를 새로 두고 `member_roles`는 안 쓴다. 규칙(`rules` · `rule_roles`)은 공통 그대로 두고, Flink는 규칙의 역할을 가진 사람을 **그 MR 프로젝트의 역할**로 찾는다. 그래서 규칙을 프로젝트별로 나눌 필요가 없다
10. **파이프라인이 `projects` 비밀 값을 읽는 방법 (v0.4)**: 수신 서비스는 해시 비교만 해서 키가 필요 없다. 백필·Airflow는 API 토큰을 풀어야 해서 `SECRETS_ENCRYPTION_KEY`와 `backend`의 복호화 함수가 필요하다. ~~함수를 공용 모듈로 뺄지 백필에 복사할지~~ → **백필에 복사**(12/19, 은아). 서비스마다 Docker 빌드 폴더가 따로라 공용 모듈은 빌드 설정까지 바꿔야 한다. Airflow는 백필 코드를 그대로 import한다([파이프라인 설계](파이프라인_프로젝트여러개_설계.md) 3장)

<br>

---

## 7. 변경 이력

| 날짜 | 바뀐 것 | 누가 | 관련 MR |
|---|---|---|---|
| 12/4 | 초안. 테이블 14개, 코드값, 쓰는 쪽 정리 | 은아 | |
| 12/7 | 예시 데이터의 팀원 이름을 사용자1·사용자2로 바꿈 (개발 담당자와 서비스 사용자 구분) | 은아 | |
| 12/7 | `rules.pattern`(줄마다 한 행) → `rules.patterns` jsonb 배열. API 명세서에 맞춤. Flink는 읽을 때 배열을 풀어 쓴다 — 성현 확인 필요 | 은아 | |
| 12/8 | 확인 필요 1번: 항목 하나에 영향받는 사람 여러 명으로 결정, `item_recipients` 유지 | 은아 | |
| 12/8 | 확인 필요 2번: `item_key` 규칙 확정(변경·리뷰). `sent_notifications.message_id`를 `gap_opened:` + `item_key`로, varchar(50) → (120) | 은아 · 성현 | |
| 12/8 | 확인 필요 3번: 리뷰 처리자를 MR 작성자(요청 보낸 쪽)로 바꾸고, 코멘트 답변 항목 추가. `items.subtype`에 `request` · `reply`, 리뷰 `item_key` 끝에 `{계기}` 추가 | 은아 · 성현 | |
| 12/8 | 확인 필요 4번: 마일스톤은 테이블 없이 GitLab API 조회 + 5분 캐시로 결정 | 은아 | |
| 12/9 | `sent_notifications.item_id` NULL 허용, `item_key` 컬럼 추가. 첫 마이그레이션 반영 — 성현 확인 필요 | 은아 | #9 |
| 12/10 | `item_recipients.dismissed_at` 추가 (알아야 할 사람의 [관련 없어요] → 그 사람만 빠짐), `members.emails` jsonb 배열 추가 (커밋 작성자 이메일로 팀원 찾기). 성현 요청 | 은아 · 성현 | #11 |
| 12/10 | `sent_notifications.payload` jsonb 추가 (보류·실패 알림을 나중에 보낼 때 씀) | 은아 | #13 |
| 12/14 | **v0.2: 협업 컨벤션 기준(판정규칙 v2.0)으로 교체.** 마이그레이션은 성현 #20(items 0003, members 0004)에 맞춤. `items.kind` 7가지, `subtype`에 코멘트 머리말, `item_key` 규칙 7종, `item_recipients.reason` 6가지. `detection_settings`를 kind별 대기 시간 7칸으로(`review_wait_minutes` 초깃값 240 → 1440, 옛 칸 4개는 남기고 안 씀). v1 코드값은 choices에서 빼고 열린 v1 항목은 `cleanup_v1_items.sql`로 닫음. `rules`는 리뷰어 필요 규칙으로 뜻이 바뀜(id 1~5 유지). 안 쓰는 칸·테이블(`target_commit_sha`, `spec_diff`, `include_recent_worker`, `shared_post_id`, `item_commits`)은 Flink가 아직 INSERT·SELECT하거나 예전 행이 있어서 지우지 않고 표시만 함 | 은아 | |
| 12/14 | **v0.3: 회의 결론(시나리오 v1.0, 화면 목업 v3) 반영.** `items.kind`에 `issue_comment` 추가(`issue_comment:{project}:{issue}:{discussion_id}`), `mm`·`unassigned`·`change`는 확장 표시. `schedules` 테이블 추가(일정 캘린더, 한국 날짜). MR 메시지 작성(확장): push 목록은 `events`의 `push`·`commit`을 브랜치로 모아 만들고 인덱스 `events (project_id, branch, occurred_at)` 추가, `mr_drafts` 테이블 추가. `item_actions`는 [관련 없어요] 삭제로 안 씀, 오탐률 문장 삭제. `rules`·확장 대기 시간 3칸은 확장. 확인 필요 8(코멘트 스레드 데이터) 추가 | 은아 | #21 |
| 12/15 | 마이그레이션 반영(#23): `items/0004`(kind `issue_comment`), 새 앱 `schedules`(`schedules/0001`). `schedules`는 수정·삭제를 등록한 사람만 해서 `updated_by_member_id` 칸을 뺐다. 마일스톤(확인 필요 4)은 테이블 없이 새 앱 `progress`가 GitLab API를 5분 캐시로 읽는다 | 은아 | #23 |
| 12/15 | `projects.last_gitlab_event_at`·`last_mm_event_at`은 채우는 곳이 없어서 안 씀 표시. 연결 상태는 `events`에서 계산(성현 #26, 테스트·ORM 정리 #28). 칸은 지우지 않는다 | 은아 | #28 |
| 12/15 | MR 메시지 작성(확장) 마이그레이션(`events` 인덱스, `mr_drafts`) 날짜를 12/18로. API 명세 `sources`를 이 문서의 `refs` 배열 형식에 맞춤 | 은아 | |
| 12/15 | MR 메시지 작성 데이터에서 "AI 본문 사용함" 표시 삭제(브랜치 목록에 안 보여줌. 대신 초안 본문 맨 아래에 "AI로 생성됨" 한 줄). `mr_drafts.sent_diff`는 설정이 나중이라 당분간 false | 은아 | |
| 12/17 | 확장 구현(#29): `events` 인덱스, `mr_drafts`, **`mr_writer_settings` 추가**(코드 diff 보내기 켜고 끄기, 한 줄). `mr_drafts.sent_diff`는 diff를 실제로 보냈을 때 true | 은아 | #29 |
| 12/18 | `mr_writer_settings.send_code_diff` 기본 true(`mrwriter/0003`). `mr_drafts.sources`를 `{section, text, refs: {종류: [...]}}`로(칸 변화 없음, jsonb 모양만) | 은아 | #32 |
| 12/18 | `items.resolution_signal`에 `asker_resolved`(질문한 사람의 "해결했어요", 판정규칙 v2.2). `mr_drafts.sources[].refs`에 `mr`(비슷한 지난 MR) | 은아 | #32 |
| 12/18 | `mr_drafts.past_mrs` 추가(검색이 찾은 비슷한 지난 MR, `mrwriter/0004`) | 은아 | #32 |
| 12/18 | `mr_drafts.tokens_used` 추가(설정 연결 상태의 이번 주 토큰, `mrwriter/0005`) | 은아 | #32 |
| 12/19 | **v0.4: 프로젝트 여러 개 연결**(ADR-002). `projects`에 비밀 값 칸 4개(`*_hash` · `*_enc`)·`is_active`·`created_at`, `mm_channel_id` UNIQUE. `project_members` 추가. `schedules.project_id` 추가. 비밀 값은 `.env` 대신 DB(해시·암호화). 확인 필요 9·10 추가 | 은아 | |
| 12/19 | 파이프라인 v0.4 담당을 성현 → 은아로. 확인 필요 10 결정(복호화 함수는 백필에 복사). 설계: [파이프라인 설계](파이프라인_프로젝트여러개_설계.md) | 은아 | |
| 12/19 | 확인 필요 9 결정: **역할도 프로젝트별**. `project_member_roles` 추가, `member_roles`는 안 씀(처음 프로젝트로 복사). 규칙은 공통, Flink가 MR 프로젝트의 역할로 사람을 찾는다 | 은아 | |
| 12/21 | `items.resolution_signal`에 `prefix_removed`(머리말을 지움, 판정규칙 v2.4), `events.event_type`에 `note_updated`(고친 코멘트). 칸 변화 없음. 이제 `items.subtype`은 항목이 생긴 뒤에도 바뀔 수 있다(머리말을 `[제안]` → `[필수]`로 고치면 Flink가 고쳐 씀) | 성현(코드) · 은아(문서) | #40 |
| 12/21 | `mr_drafts.suggested_issue` 추가(AI가 추천한 관련 이슈, `mrwriter/0006`) | 은아 | #41 |
| 12/22 | `schedules.end_time` 추가(끝나는 시간, `schedules/0003`) | 성현 | |
| 12/22 | `notification_settings`를 프로젝트마다 한 줄로: `project_id`(UNIQUE)·`updated_by` 추가, 공통 줄 값을 프로젝트마다 복사하고 공통 줄은 지움(`members/0007~0009`) | 은아 | |
| 12/22 | `schedules.end_date` 추가(여러 날 일정의 끝나는 날짜, `schedules/0004`) | 은아 | #41 |
| 12/23 | 최종 정리: 머리말의 마이그레이션 상태를 한 줄로, "파이프라인 수정 뒤" 같은 끝난 조건 문장 정리, `mr_drafts`의 [임시저장](고친 제목·본문을 덮어씀)을 API와 맞춤, 확인 필요를 번호 순서로·2·3번의 바뀐 결정 표시, 옛 버튼 이벤트 칸 표시. 칸 변화 없음 | 은아 | |

### 마이그레이션 할 일 (v0.2 → v0.3)

| 앱 | 할 일 | 담당 | 상태 |
|---|---|---|---|
| `items` | `Kind` choices에 `issue_comment` 추가 (choices만 바뀜, 컬럼 그대로) | 은아 | ✅ `items/0004_issue_comment_kind` (#23) |
| 새 앱 `schedules` | `schedules` 테이블 생성 | 은아 | ✅ `schedules/0001_initial` (#23) |
| `events` (확장) | 인덱스 `(project_id, branch, occurred_at)` 추가. Flink가 INSERT하는 테이블이라 칸은 안 바꾼다 | 은아 | ✅ `items/0005_events_branch_index` (#29) |
| 새 앱 `mrwriter` (확장) | `mr_drafts` 테이블 생성 | 은아 | ✅ `mrwriter/0001_initial` (#29) |
| `mrwriter` (확장) | `mr_writer_settings` 테이블 생성 | 은아 | ✅ `mrwriter/0002_mr_writer_settings` (#29) |
| `mrwriter` (확장) | `send_code_diff` 기본 true, 사람이 저장한 적 없는 줄도 켬 | 은아 | ✅ `mrwriter/0003_diff_on_by_default` (#32) |
| `items` | `Signal` choices에 `asker_resolved` 추가 (choices만 바뀜, 컬럼 그대로) | 은아 | ✅ `items/0006_asker_resolved_signal` (#32) |
| `items` | `Signal` choices에 `prefix_removed` 추가 (choices만 바뀜, 컬럼 그대로) | 성현 | ✅ `items/0007_alter_item_resolution_signal` (12/21) |
| `mrwriter` (확장) | `mr_drafts.past_mrs` 칸 추가 | 은아 | ✅ `mrwriter/0004_draft_past_mrs` (#32) |
| `mrwriter` (확장) | `mr_drafts.tokens_used` 칸 추가 | 은아 | ✅ `mrwriter/0005_draft_tokens_used` (#32) |
| `mrwriter` (확장) | `mr_drafts.suggested_issue` 칸 추가 | 은아 | ✅ `mrwriter/0006_draft_suggested_issue` (#41) |
| `pipeline/detector/store.py` | `issue_comment` 항목 INSERT, 재시작 복구에서 `issue_comment` 키 읽기 | 성현 | ✅ (#23 detector v2.1) |

### 마이그레이션 할 일 (v0.3 → v0.4)

프로젝트 여러 개 연결(ADR-002). 백엔드·화면을 먼저 하고, 파이프라인은 다음 단계로 한다(12/19부터 은아 담당, 설계는 [파이프라인 설계](파이프라인_프로젝트여러개_설계.md)). 12/19에 파이프라인까지 develop에 들어가서, `/admin`에 등록한 프로젝트는 모두 이벤트가 들어온다.

| 곳 | 할 일 | 담당 | 상태 |
|---|---|---|---|
| `members` | `projects` 칸 추가(비밀 값 4개, `is_active`, `created_at`), `mm_channel_id` UNIQUE | 은아 | ✅ `members/0005_multi_project` (#38) |
| `members` | `project_members` 생성. 데이터 마이그레이션: 처음 프로젝트에 활성 팀원 전원 | 은아 | ✅ `members/0005_multi_project` (#38) |
| `members` | `project_member_roles` 생성. 데이터 마이그레이션: `member_roles`를 처음 프로젝트의 `project_members`로 복사. 백엔드가 역할을 읽고 쓰는 곳을 전부 이걸로(설정 API, Member 객체, 관리자 화면) | 은아 | ✅ `members/0006_project_member_roles` (#38) |
| `schedules` | `project_id` 추가. 있던 일정은 처음 프로젝트로 채운 뒤 NOT NULL | 은아 | ✅ `schedules/0002_schedule_project` (#38) |
| `load_config` | 처음 프로젝트에 `.env`의 비밀 값(`GITLAB_WEBHOOK_TOKEN` · `GITLAB_API_TOKEN` · `MM_OUTGOING_TOKEN` · `MM_INCOMING_WEBHOOK_URL`)과 `MM_CHANNEL_ID` · `MM_CHANNEL_NAME`을 넣고, 팀원 전원을 `project_members`에(역할은 `members.json`의 `roles`로 `project_member_roles`에) | 은아 | ✅ (#38) |
| `backend` | Django 관리자 화면(`/admin`): 프로젝트·프로젝트 팀원 등록, 비밀 값은 넣기만 | 은아 | ✅ (#38) |
| `backend/notifier` | 알림을 항목 프로젝트의 Incoming URL로 보낸다 | 은아 | ✅ (#38) |
| `pipeline/receiver` | GitLab은 본문 `project.id`, MM은 `channel_id`로 `projects` 행을 찾아 해시를 비교한다. 없는 프로젝트·채널은 401. 1분 캐시 | 은아 | ✅ (#38) |
| `pipeline/normalizer` | `mm_message.project_id`를 `channel_id → projects.mm_channel_id`로 찾는다(못 찾으면 버림). `tick`은 활성 프로젝트마다 | 은아 | ✅ (#38) |
| `pipeline/detector` | 받는 사람을 그 이벤트 프로젝트의 `project_members` 중에서만 고르고, 역할은 `project_member_roles`에서 읽는다. 규칙·대기 시간은 그대로 | 은아 | ✅ (#38) |
| `pipeline/backfill` · `airflow` | 활성 프로젝트마다 그 행의 API 토큰으로 돈다 | 은아 | ✅ (#38) |
| `spark/jobs/daily_report.py` | `project_ids`를 `projects`에서 읽는다 | 은아 | ✅ (#38) |
| `members` | 12/22 `notification_settings`를 프로젝트별로: `project_id`·`updated_by` 추가 → 공통 줄 값을 등록된 프로젝트마다 복사·공통 줄 삭제 → `project_id` NOT NULL·UNIQUE | 은아 | ✅ `members/0007~0009` |
| `schedules` | 12/22 `end_time` · `end_date` 추가(둘 다 비워도 됨, 있던 일정은 그대로) | 성현 · 은아 | ✅ `schedules/0003_schedule_end_time` · `0004_schedule_end_date` |

