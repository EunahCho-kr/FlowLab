# API 명세서

> Dec 19, 2026 / v0.4 / 작성: 은아 · 성현
> 구현: 이 문서의 엔드포인트는 모두 구현돼 있다(MVP #23, 4.5 MR 메시지 작성 #29·#32·#41·#43, 4.8 검색·추천·집계·파이프라인 상태 12/18, v0.4 프로젝트 여러 개 #38). 날짜별로 바뀐 것은 6장 변경 이력
> v0.4 (12/19): 프로젝트 여러 개 연결([ADR-002](ADR.md#adr-002-프로젝트-여러-개를-연결하고-화면에서-고른다)). 공통 규칙에 `X-Project-Id` 헤더, `GET /api/projects` 추가
> 기준: `docs/협업_컨벤션_시나리오.md` v1.3, `docs/화면목업_v3.html`, 판정규칙 v2.5, Kafka 명세 v1.6

**v0.3 (12/14 회의 결론)**:
- MVP 항목은 리뷰 · 코멘트 · 머지 · 이슈 4묶음이다. kind는 `review` · `comment` · `merge` · `issue` · `issue_comment`(새로) 5개다.
- [관련 없어요] 버튼 API(`POST /api/items/{id}/actions`)와 `available_actions`를 없앴다. 오탐률을 포함한 협업 지표(`/api/progress/metrics`)와 날짜별 정체(`/api/progress/daily`)도 없앴다.
- 머지 대기는 리뷰어에게 받은 것, 작성자에게 보낸 것으로 보인다.
- 팀 현황을 팀원별 목록으로 바꾸고 팀원 이름 필터를 붙였다. 일정 캘린더 API(`/api/schedules`)를 추가했다.
- 상세 응답에 차례, 닫히는 조건, 코멘트 스레드를 추가했다.
- 에이전트 Q&A를 없애고 **MR 메시지 작성**(확장)으로 바꿨다.

12/16 MVP 화면이 쓰는 API는 4.0 · 4.1 · 4.2 · 4.3 · 4.4 · 4.6 · 4.7이다. 4.5(MR 메시지 작성)는 확장이다. 4.8(검색·추천·집계·파이프라인 상태)은 12/18 SSAFY 명세를 받고 더했다.

화면(Vue)이 부르는 REST API다. 실제 스펙은 Django + drf-spectacular가 자동 생성하는 `docs/openapi.json`이다. 이 문서는 그 전에 둘이 맞춰 보는 계약서이자 **mock 응답의 원본**이다. 화면은 API가 나오기 전까지 이 문서의 응답 예시를 mock JSON으로 그대로 쓴다. 예시와 실제 응답이 다르면 이 문서를 먼저 고친다.

**목차**

1. [공통 규칙](#1-공통-규칙)
2. [공통 객체](#2-공통-객체)
3. [엔드포인트 목록](#3-엔드포인트-목록)
4. [엔드포인트 상세](#4-엔드포인트-상세)
5. [확인 필요](#5-확인-필요)
6. [변경 이력](#6-변경-이력)

<br>

---

## 1. 공통 규칙

| 항목 | 규칙 |
|---|---|
| 기본 경로 | `/api` |
| 형식 | 요청·응답 모두 `application/json`, UTF-8 |
| 필드 이름 | snake_case |
| 시각 | ISO 8601 UTC이고 `Z`로 끝난다 (예: `2026-12-05T05:02:00Z`). 화면에서 한국 시간으로 바꾼다. 일정(`schedules`)의 날짜와 시간만 한국 기준 `YYYY-MM-DD` · `HH:MM` |
| 빈 값 | 필드를 빼지 않고 `null`로 준다. 목록은 빈 배열 `[]` |
| 인증 | Django 세션 쿠키. `GET /api/auth/csrf`로 CSRF 쿠키를 받고, POST·PUT·DELETE에는 `X-CSRFToken` 헤더를 붙인다 |
| 프로젝트 (v0.4) | 화면이 고른 프로젝트를 모든 요청에 `X-Project-Id: {GitLab 프로젝트 ID}` 헤더로 붙인다. 아래 "프로젝트 고르기" |
| 갱신 | 화면은 30초마다 다시 부른다(폴링). 실시간 푸시는 확장 |
| 항목은 읽기만 | 항목 상태는 Flink만 바꾼다. 화면에는 항목을 닫거나 바꾸는 API가 없다. 닫는 건 GitLab에서 한다 |

### 프로젝트 고르기 (v0.4)

프로젝트 하나 = GitLab 레포 하나 + MM 채널 하나다. 관리자가 등록하고(ERD `projects`), 사용자는 자기가 팀원인 프로젝트(`project_members`) 중에서 고른다.

- **헤더가 없으면** 기본 프로젝트를 쓴다. 기본 = `.env`의 `GITLAB_PROJECT_ID`가 내 프로젝트면 그것, 아니면 내 프로젝트 중 `id`가 가장 작은 것.
- **내 프로젝트가 아니면**(없는 ID, 팀원이 아님, 연결을 끊음) 404 `not_found` "프로젝트를 찾을 수 없어요."다. 다른 팀 프로젝트가 있는지 알려 주지 않으려고 403 대신 404를 쓴다.
- **내 프로젝트가 하나도 없으면** 프로젝트 기준 API는 404 `no_project` "참여 중인 프로젝트가 없어요. 관리자에게 프로젝트 등록을 요청해 주세요."다.
- 숫자가 아닌 값이면 400 `validation_error`다.

| 범위 | API |
|---|---|
| **고른 프로젝트 기준** (헤더를 읽는다) | `/api/me/items` · `/api/team/items` · `/api/progress/milestones` · `/api/schedules` · `/api/mr-writer/*` · `/api/search` · `/api/search/suggest` · `/api/stats/*` · `/api/settings/members` · `/api/settings/connections` · `/api/settings/notifications`(12/22부터) · `/api/pipeline/status`(12/20부터) |
| **항목이 정한다** (헤더를 안 읽는다) | `/api/items/{id}` · `/api/items/{id}/similar`. 항목의 프로젝트에 내가 팀원이 아니면 404. MM 알림 링크로 들어오면 화면이 응답의 `project_id`로 드롭다운을 맞춘다 |
| **전체 공통** (헤더를 안 읽는다) | `/api/auth/*` · `/api/me` · `/api/projects` · `/api/settings/thresholds` · `/api/settings/mr-writer` |

대기 시간·MR 메시지 작성 설정은 프로젝트마다 나누지 않는다(ADR-002). 알림 설정은 12/22부터 프로젝트별이다(4.7).

### 코드값

| `kind` | `group` (화면 종류 필터) | 이름 |
|---|---|---|
| `review` | `review` 리뷰 | 리뷰 요청 |
| `comment` | `comment` 코멘트 | MR 코멘트 답변 |
| `issue_comment` | `comment` 코멘트 | 이슈 코멘트 답변 |
| `merge` | `merge` 머지 | 머지 대기 |
| `issue` | `issue` 이슈 | 이슈 처리 |

- 확장 kind(`mm` · `unassigned` · `change`)는 MVP에서 Flink가 만들지 않는다. 혹시 DB에 있더라도 API는 내려주지 않는다.
- `status`: `waiting`(대기) · `gap`(정체) · `resolved`(해결) · `dismissed`(조건이 사라져서 닫힘: 리뷰어에서 빠짐, 담당자 바뀜, 승인 취소, MR이 머지 없이 닫힘, 코멘트 머리말을 지움)

### 에러 형식

모든 에러는 이 형식 하나로 돌려준다.

```json
{
  "error": {
    "code": "not_found",
    "message": "항목을 찾을 수 없어요.",
    "details": null
  }
}
```

| HTTP | code | 언제 |
|---|---|---|
| 400 | `validation_error` | 요청 값이 틀림. `details`에 필드별 메시지 |
| 401 | `not_authenticated` | 로그인 안 함 |
| 403 | `forbidden` | 권한 없음. 남이 올린 일정을 고치거나 지우려 함 |
| 404 | `not_found` | 없는 항목·리소스. v0.4부터 내 프로젝트가 아닌 프로젝트·항목도 |
| 404 | `no_project` | (v0.4) 참여 중인 프로젝트가 하나도 없음 |
| 502 | `ai_error` | (확장) MR 메시지 AI가 에러를 돌려주거나 알아볼 수 없는 답을 줌 |
| 503 | `ai_unavailable` | (확장) MR 메시지 AI 키(`GMS_KEY`)가 설정되지 않음 |
| 503 | `search_unavailable` | 검색 서버(Elasticsearch)가 꺼져 있거나 5초 안에 답하지 않음 (4.8) |
| 504 | `ai_timeout` | (확장) MR 메시지 AI 응답 시간 초과 |
| 500 | `internal_error` | 그 밖의 서버 오류 |

`message`는 화면에 그대로 띄울 수 있는 한국어 문장으로 쓴다.

<br>

---

## 2. 공통 객체

### Member (팀원 요약)

```json
{ "member_id": 2, "name": "은아", "roles": ["backend"], "mm_username": "dmsdk702" }
```

v0.4부터 `roles`는 프로젝트마다 다르다(ERD `project_member_roles`). 요청의 프로젝트(`X-Project-Id`, 항목 API면 항목의 프로젝트) 기준이고, 헤더가 없으면 기본 프로젝트 기준이다. 그 프로젝트 팀원이 아니면 `[]`.

### Item (항목)

목록이든 상세든 항목은 이 형식 하나로 내려준다. 상세는 여기에 `detail`을 더한다.

```json
{
  "id": 181,
  "project_id": 1515083,
  "kind": "comment",
  "group": "comment",
  "subtype": "required",
  "status": "waiting",
  "title": "MR !9 대시보드 정체 카드",
  "summary": ["정체가 0건일 때 빈 화면만 보여요. \"열린 정체가 없어요\" 같은 안내 문구를 넣어 주세요."],
  "actor": { "member_id": 2, "name": "은아", "roles": ["backend"], "mm_username": "dmsdk702" },
  "recipients": [
    { "member_id": 1, "name": "성현", "roles": ["frontend", "data"], "reason": "author", "dismissed": false }
  ],
  "target": {
    "mr_iid": 9,
    "issue_iid": 9,
    "branch": "feature/9-dashboard-card",
    "url": "https://lab.ssafy.com/tjdgus1947/final-pjt/-/merge_requests/9#note_5521"
  },
  "changed_at": "2026-12-15T02:02:00Z",
  "opened_at": "2026-12-15T02:02:03Z",
  "due_at": "2026-12-16T02:02:00Z",
  "gap_at": null,
  "resolved_at": null,
  "resolution": null,
  "go_text": "답하러 가기",
  "todo_text": "고친 뒤 그 코멘트에 답글로 \"해결했어요\"를 달아 주세요"
}
```

| 필드 | 설명 |
|---|---|
| `project_id` | (v0.4) 이 항목의 GitLab 프로젝트 ID. 상세를 알림 링크로 열었을 때 화면이 드롭다운을 맞추는 데 쓴다 |
| `kind` · `group` · `subtype` · `status` | `group`은 화면 종류 필터 4묶음(위 코드값 표). `subtype`은 `review`면 `request`, `comment`·`issue_comment`면 `required`·`question`·`suggestion`(코멘트 머리말), 나머지는 `null` |
| `summary` | 코멘트 항목이면 `summary[0]`이 코멘트 본문(200자)이다. 머리말(`[필수]` 등)은 떼고 준다(머리말은 `subtype`). 나머지는 `[]` |
| `actor` | 요청한 사람이다. 리뷰 요청·머지 대기는 MR 작성자, 코멘트는 코멘트 단 사람, 이슈 처리는 이슈 작성자 |
| `recipients` | 지금 차례인 사람(받는 사람)이다. `reason`은 `reviewer` · `author` · `assignee`. `dismissed: true`는 리뷰어에서 빠지거나 담당자가 바뀌어 빠진 사람이다. 화면에서는 `dismissed: false`인 사람만 보여준다 |
| `target.issue_iid` | 이슈 항목은 그 이슈다. MR 항목은 브랜치 이름 앞 숫자(`12-로그인-기능`, `feature/12-…`). 없으면 `null` |
| `target.url` | GitLab 링크다. 코멘트 항목은 그 코멘트로 바로 간다(`#note_…`). MR 항목은 MR, 이슈 항목은 이슈 |
| `opened_at` | (12/20) 항목이 DB에 처음 생긴 시각(`items.created_at`). 화면의 최신순·오래된 순 정렬에 쓴다. 웹훅으로 들어온 항목이면 이벤트 직후다 |
| `due_at` | 이때까지 안 닫히면 정체된다. 대기 항목의 "N시간 뒤 정체"은 `due_at`으로 계산한다 |
| `resolution` | 닫혔을 때만 있다. `{ "method": "auto", "signal": "mr_approved", "by": Member }`. signal 값은 Kafka 명세 7장 |
| `go_text` · `todo_text` | **로그인한 사람이 받는 사람일 때만** 채운다(아니면 `null`). 화면의 "GitLab에서 ○○하러 가기" 버튼 글자와 "→ 할 일" 한 줄이다. 아래 표. 화면이 `kind`로 같은 문구를 직접 만들어도 된다(확인 필요 4) |

**`go_text` · `todo_text` (받은 것 카드)**

| kind | `go_text` | `todo_text` |
|---|---|---|
| `review` | 리뷰하러 가기 | MR을 보고 승인하거나 코멘트를 남겨 주세요 |
| `comment` | 답하러 가기 | 고친 뒤 그 코멘트에 답글로 "해결했어요"를 달아 주세요 |
| `issue_comment` | 답하러 가기 | 답하고 그 코멘트에 답글로 "해결했어요"를 달아 주세요 |
| `merge` | 머지하러 가기 | 승인하셨어요. 머지해 주세요 |
| `issue` | 이슈 보기 | 처리하고 이슈를 닫아 주세요 (연결된 MR이 머지되면 자동으로 닫혀요) |

보낸 것 카드의 "○○님 리뷰를 기다리는 중" 문장은 화면이 `recipients`의 이름과 kind로 만든다.

<br>

---

## 3. 엔드포인트 목록

| 메서드 | 경로 | 화면 | 설명 | MVP |
|---|---|---|---|---|
| GET | `/api/auth/csrf` | 공통 | CSRF 쿠키 발급 | ✅ |
| POST | `/api/auth/login` | 공통 | 로그인 | ✅ |
| POST | `/api/auth/logout` | 공통 | 로그아웃 | ✅ |
| GET | `/api/me` | 공통 | 로그인한 팀원 | ✅ |
| GET | `/api/projects` | 공통 (사이드바 드롭다운) | 내가 팀원인 프로젝트 목록 | 확장 (v0.4) |
| GET | `/api/me/items` | 나의 현황 | 받은 것 · 보낸 것 · 최근 닫힌 것 | ✅ |
| GET | `/api/team/items` | 팀 현황 | 팀원별 "지금 ○○님 차례인 것" | ✅ |
| GET | `/api/progress/milestones` | 팀 현황 | MVP 완성 진행 막대 | ✅ |
| GET · POST | `/api/schedules` | 팀 현황 | 일정 목록 · 추가 | ✅ |
| PUT · DELETE | `/api/schedules/{id}` | 팀 현황 | 일정 수정 · 삭제 | ✅ |
| GET | `/api/items/{id}` | 항목 상세 | 항목 + 차례 · 닫히는 조건 · 스레드 · 이력 | ✅ |
| GET | `/api/mr-writer/branches` | MR 메시지 작성 · 나의 현황 배너 | push가 쌓인 내 브랜치 | 확장 |
| GET | `/api/mr-writer/branches/{branch}/pushes` | MR 메시지 작성 (1단계) | 그 브랜치에 쌓인 push 목록 | 확장 |
| GET | `/api/mr-writer/issues` | MR 메시지 작성 (2단계) | 관련 이슈로 고를 열린 이슈 | 확장 |
| POST | `/api/mr-writer/drafts` | MR 메시지 작성 (2단계) | AI 초안 만들기 | 확장 |
| GET | `/api/mr-writer/drafts?branch={branch}` | MR 메시지 작성 (2단계) | 그 브랜치의 마지막 초안 | 확장 |
| PATCH | `/api/mr-writer/drafts` | MR 메시지 작성 (2단계) | 고친 제목·본문 임시저장 | 확장 |
| GET | `/api/search?q={검색어}` | 나의 현황 · 팀 현황 검색창 | 검색어가 제목·본문에 들어간 항목 (강조 표시) | 확장 F1306 (4.8) |
| GET | `/api/search/suggest?q={글자}` | 나의 현황 · 팀 현황 검색창 | 자동완성 후보 (제목·키워드) | 확장 · 심화 F1314 (4.8) |
| GET | `/api/items/{id}/similar` | 항목 상세 | 비슷한 이전 논의 (키워드 + 미리 계산한 추천) | 확장 F1305 (4.8) |
| GET | `/api/stats/daily?days={n}` | 팀 현황 | 팀 소통 일지 (날짜별 집계) | 확장 F1304 (4.8) |
| GET | `/api/stats/compare?days={n}` | 팀 현황 | 기간별 비교 (이번 N일 vs 그 전 N일, 원본 건수 대조) | 확장 · 심화 F1312 (4.8) |
| GET | `/api/stats/files?limit={n}` | 팀 현황 | 논의가 몰리는 파일 (최근 7일) | 확장 F1307 (4.8) |
| GET | `/api/pipeline/status` | 설정 | 파이프라인 단계별 건수 · 최신 시각 | 확장 F1311 (4.8) |
| GET · PUT | `/api/settings/members` | 설정 | 팀원 · 계정 연결 | ✅ |
| GET · PUT | `/api/settings/thresholds` | 설정 | 대기 시간 | ✅ |
| GET · PUT | `/api/settings/notifications` | 설정 | 알림 설정 | ✅ |
| GET | `/api/settings/connections` | 설정 | GitLab · MM · AI 연결 상태 (읽기 전용) | ✅ (AI는 확장) |
| GET · PUT | `/api/settings/mr-writer` | 설정 | MR 메시지 작성 기준 (코드 diff 보내기 켜고 끄기) | 확장 |

**v0.3에서 없앤 것**: `POST /api/items/{id}/actions`([관련 없어요]), `GET /api/progress/daily`(날짜별 정체), `GET /api/progress/metrics`(협업 지표·오탐률), `POST /api/agent/ask`(에이전트 Q&A), `GET · PUT /api/settings/rules`(리뷰어 필요 규칙. 확장 때 다시 넣는다)

<br>

---

## 4. 엔드포인트 상세

### 4.0 인증

**`POST /api/auth/login`**

```json
// 요청
{ "username": "tjdgus1947", "password": "••••" }

// 200
{ "member": { "member_id": 1, "name": "성현", "roles": ["frontend", "data"], "mm_username": "tjdgus1947" } }
```

틀리면 400 `validation_error`이다. **`POST /api/auth/logout`**은 204를 돌려준다.

**`GET /api/me`**는 200 `{ "member": Member }`를 돌려주고, 로그인 안 했으면 401이다.

**`GET /api/projects`** (v0.4): 사이드바 프로젝트 드롭다운이다. 내가 팀원인 활성 프로젝트를 이름 순으로 준다. 비밀 값은 넣지 않는다.

```json
{
  "default_project_id": 1515083,
  "projects": [
    { "project_id": 1515083, "name": "final-pjt", "path": "tjdgus1947/final-pjt", "web_url": "https://lab.ssafy.com/tjdgus1947/final-pjt", "mm_channel_name": "final-pjt" },
    { "project_id": 1498812, "name": "algo-study", "path": "dmsdk702/algo-study", "web_url": "https://lab.ssafy.com/dmsdk702/algo-study", "mm_channel_name": "algo-study" }
  ]
}
```

- `name`은 `path`의 마지막 칸이다.
- `default_project_id`는 헤더가 없을 때 서버가 쓰는 프로젝트(1장 "프로젝트 고르기")다. 프로젝트가 없으면 `null`이고 `projects`는 `[]`다.
- 화면은 고른 `project_id`를 브라우저(localStorage)에 두고 다음에 열 때도 쓴다. 저장한 값이 목록에 없으면 `default_project_id`로 돌아간다.
- 프로젝트를 바꾸면 화면은 지금 화면의 데이터를 새로 부른다. 항목 상세에 있었으면 나의 현황으로 간다(그 항목은 다른 프로젝트 것이라서).

---

### 4.1 나의 현황: `GET /api/me/items`

로그인한 사람 기준으로 열린 항목(대기·정체)을 **받은 것 / 보낸 것**으로 나눠 준다.

| 쿼리 | 값 | 기본 |
|---|---|---|
| `group` | `review` · `comment` · `merge` · `issue` | 없음(전체) |

**나누는 기준**은 모든 종류가 같다 (시나리오 4장 요약 표).

| 목록 | 기준 |
|---|---|
| `received` (받은 것) | 내가 그 항목의 받는 사람이다. 지금 내 차례이고, 빠지지 않았다 |
| `sent` (보낸 것) | 내가 `actor`다. 내가 요청하고 상대 반응을 기다린다 |

| kind | 받은 것 | 보낸 것 |
|---|---|---|
| `review` | 리뷰어 | MR 작성자 |
| `comment` | MR 작성자 | 코멘트 단 사람 |
| `issue_comment` | 코멘트 단 사람이 아닌 쪽 (작성자 ↔ 담당자) | 코멘트 단 사람 |
| `merge` | Approve한 리뷰어 | MR 작성자 |
| `issue` | 담당자 | 이슈 작성자 |

자기 자신에게 보낸 요청은 항목을 만들지 않는다. 그래서 한 항목이 한 사람에게 받은 것과 보낸 것 둘 다로 나오는 일은 없다.

서버는 정체를 먼저, 그 안에서는 오래된 순(`changed_at` 오름차순)으로 준다. **화면은 `opened_at`으로 다시 정렬한다**(12/20): 최신순이 기본이고 오래된 순으로 바꿀 수 있다. 정체도 따로 묶지 않고 같은 순서에 넣는다(정체 표시로 구분). 보고 있던 탭과 정렬은 화면 주소(`?view=sent&sort=old`)에 남아서 상세에서 뒤로 오면 그대로다.

```json
// 200
{
  "counts": {
    "received": { "all": 5, "review": 1, "comment": 2, "merge": 1, "issue": 1 },
    "sent":     { "all": 3, "review": 1, "comment": 1, "merge": 1, "issue": 0 }
  },
  "received": [ Item, Item, Item, Item, Item ],
  "sent": [ Item, Item, Item ],
  "recently_closed": [
    {
      "item_id": 5,
      "kind": "review",
      "group": "review",
      "title": "MR !5 리뷰",
      "status": "resolved",
      "resolution": { "method": "auto", "signal": "mr_approved", "by": { "member_id": 2, "name": "은아", "roles": ["backend"], "mm_username": "dmsdk702" } },
      "resolved_at": "2026-12-15T06:10:00Z",
      "closed_text": "은아님이 승인했어요"
    }
  ]
}
```

- `counts`는 `group` 쿼리와 상관없이 항상 전체 기준이다. 탭 숫자와 종류 필터 칩 숫자에 쓴다.
- `group`에 4묶음 밖의 값(`issue_comment`, `mm` 등)을 주면 400 `validation_error`다.
- `recently_closed`에는 지난 24시간 동안 닫힌 항목 중 내가 받는 사람이거나 `actor`였던 것이 들어간다.
- `closed_text`는 서버가 만들어 준다. 기본 문구는 MM 닫힘 알림과 같다(아래 표).
- **`recently_closed`의 `closed_text`는 보는 사람 입장으로 바꾼다**(12/21). 닫은 사람이 나면 "내가 승인했어요"처럼 쓰고, 내가 질문한 코멘트를 내가 닫았으면 `내가 "해결했어요"를 달았어요`다. MM 알림은 여러 사람이 같이 보니 이름 그대로 쓴다.

| signal | `closed_text` |
|---|---|
| `mr_approved` | {by}님이 승인했어요 |
| `resolved_reply` | {by}님이 "해결했어요"를 달았어요 |
| `asker_resolved` | 질문한 {by}님이 "해결했어요"를 달았어요 (판정규칙 v2.2, 12/18) |
| `mr_merged` | {by}님이 머지했어요 |
| `issue_closed` | {by}님이 이슈를 닫았어요 |
| `reviewer_removed` · `unassigned` | 화면(12/21): 누가 누구를 뺐는지. "은아님이 나를 담당자에서 뺐어요" · "내가 성현님을 리뷰어에서 뺐어요" · 스스로 빠졌으면 "성현님이 담당자에서 빠졌어요". MM 알림과, 빠진 사람을 모를 때는 "리뷰어에서 빠졌어요" · "담당자에서 빠졌어요" |
| `prefix_removed` | 머리말이 사라졌어요 (판정규칙 v2.4, 12/20) |
| `mr_unapproved` | 승인이 취소됐어요 |
| `mr_closed` | {by}님이 MR을 머지하지 않고 닫았어요 |

---

### 4.2 팀 현황: `GET /api/team/items`

팀원마다 **지금 그 사람 차례인 것**(받은 것)을 준다. 화면은 팀원별 칸으로 나눠 보여주고, 위의 팀원 이름 필터(전체 · 성현 · 은아 …)로 한 사람만 골라 본다.

| 쿼리 | 값 | 기본 |
|---|---|---|
| `member_id` | 팀원 ID | 없음(전체 팀원) |

```json
// 200
{
  "members": [
    {
      "member": { "member_id": 1, "name": "성현", "roles": ["frontend", "data"], "mm_username": "tjdgus1947" },
      "counts": { "gap": 2, "waiting": 3 },
      "items": [ Item, Item, Item, Item, Item ]
    },
    {
      "member": { "member_id": 2, "name": "은아", "roles": ["backend"], "mm_username": "dmsdk702" },
      "counts": { "gap": 0, "waiting": 3 },
      "items": [ Item, Item, Item ]
    }
  ],
  "member_counts": { "all": 8, "1": 5, "2": 3 }
}
```

- 활성 팀원(`is_active`)만 나온다. 순서는 로그인한 사람이 먼저, 나머지는 이름순이다.
- 칸 안의 항목 순서는 4.1과 같다. 서버는 정체 먼저로 주고, 화면이 `opened_at`으로 최신순(기본)·오래된 순 정렬을 한다(12/21).
- `member_id`를 주면 `members`에 그 사람 한 명만 온다. `member_counts`는 필터 칩 숫자(팀원별 열린 항목 수, 키는 `member_id`)이고, 필터와 상관없이 항상 전체 기준이다.
- 각 Item의 `go_text` · `todo_text`는 로그인한 사람 기준이라 남의 칸에서는 `null`이다.
- `member_id`가 숫자가 아니거나 활성 팀원이 아니면 400 `validation_error`다.

---

### 4.3 팀 전체 진행: `GET /api/progress/milestones`

GitLab 마일스톤 API를 조회해서 5분 동안 캐시한다. 화면은 **MVP 완성** 마일스톤 하나만 진행 막대로 보여준다.

```json
{
  "milestones": [
    { "id": 3, "title": "MVP 완성", "due_date": "2026-12-16", "closed_issues": 17, "total_issues": 22, "web_url": "https://lab.ssafy.com/..." }
  ],
  "primary_milestone_id": 3
}
```

- `primary_milestone_id`는 화면이 막대로 보여줄 마일스톤이다. 제목이 "MVP"로 시작하는 열린 마일스톤 중 마감이 가장 가까운 것을 고르고, 없으면 `null`이다.
- 이슈 수는 GitLab `issues_statistics`(마일스톤별 전체·닫힌 이슈)로 센다. 토큰은 고른 프로젝트에 등록한 API 토큰(`projects.gitlab_api_token_enc`, `read_api`)이고, 비어 있으면 `.env`의 `GITLAB_API_TOKEN`이다(v0.4).
- 토큰이 없거나 GitLab 조회가 실패하면 에러 대신 200 `{ "milestones": [], "primary_milestone_id": null }`을 준다. 진행 막대만 안 보이고 팀 현황 화면은 그대로 뜬다. 실패한 결과는 캐시하지 않아 다음 요청에 다시 조회한다.

---

### 4.4 일정 캘린더: `/api/schedules`

팀이 **직접 등록하는** 일정이다(회의, 발표 준비, 마감 등). GitLab과 연동하지 않는다. 같은 프로젝트 팀원이 같은 캘린더를 본다(v0.4부터 고른 프로젝트 기준. 추가하면 그 프로젝트 일정이 된다).

| 누가 | 할 수 있는 것 |
|---|---|
| 팀원 누구나 | 보기, 추가 |
| 등록한 사람(`created_by`)만 | 수정, 삭제. 남이 올린 일정이면 403 `forbidden` "본인이 올린 일정만 고칠 수 있어요." |

일정마다 `can_edit`(로그인한 사람이 고칠 수 있는지)을 준다. 화면은 이 값으로 수정·삭제 버튼을 보여줄지 정한다.

**`GET /api/schedules?month=2026-12`**: 그 달에 하루라도 걸친 일정을 준다(여러 날 일정은 앞 달에 시작했어도 나온다). 기본값은 이번 달(한국 기준)이다.

```json
{
  "schedules": [
    { "id": 4, "date": "2026-12-16", "end_date": null, "time": null, "end_time": null, "title": "MVP 마감", "type": "deadline", "memo": null,
      "created_by": { "member_id": 1, "name": "성현", "roles": ["frontend", "data"], "mm_username": "tjdgus1947" },
      "created_at": "2026-12-14T01:00:00Z", "updated_at": "2026-12-14T01:00:00Z", "can_edit": false },
    { "id": 5, "date": "2026-12-18", "end_date": null, "time": "15:00", "end_time": "16:00", "title": "확장 범위 회의", "type": "event", "memo": "MR 메시지 작성 범위 정하기",
      "created_by": { "member_id": 2, "name": "은아", "roles": ["backend"], "mm_username": "dmsdk702" },
      "created_at": "2026-12-14T05:30:00Z", "updated_at": "2026-12-14T05:30:00Z", "can_edit": true }
  ]
}
```

**`POST /api/schedules`**: 일정을 추가한다. 성공하면 201과 만들어진 일정 하나를 돌려준다.

```json
{ "date": "2026-12-18", "end_date": null, "time": "15:00", "end_time": "16:00", "title": "확장 범위 회의", "type": "event", "memo": null }
```

**`PUT /api/schedules/{id}`**: 같은 형식으로 통째로 바꾸고, 200과 바뀐 일정을 돌려준다. **`DELETE /api/schedules/{id}`**는 204를 돌려준다.

| 필드 | 규칙 |
|---|---|
| `date` | 한국 날짜 `YYYY-MM-DD`. 필수. 여러 날 일정이면 시작 날짜 |
| `end_date` | **12/22.** 여러 날 일정의 끝나는 날짜 `YYYY-MM-DD`, 선택. `date`보다 앞이면 400. `date`와 같으면 `null`로 저장한다 |
| `time` | 한국 시간 `HH:MM`. 없으면 `null`이고 하루 종일 일정이 된다 |
| `end_time` | **12/22.** 끝나는 시간 `HH:MM`, 선택. `time`이 있어야 하고, 하루짜리면 `time`보다 뒤여야 한다(아니면 400). 여러 날 일정은 마지막 날의 끝나는 시간이라 더 일러도 된다. 화면은 시작·끝 시간을 같이 받는다 |
| `title` | 1~100자. 필수 |
| `type` | `event`(일정) · `deadline`(마감). 화면에서 색이 다르다 |
| `memo` | 500자까지, 선택 |

---

### 4.5 MR 메시지 작성 (확장)

브랜치에 쌓인 push를 근거로 AI가 MR 템플릿에 맞춘 제목·본문 초안을 쓴다. 판정에는 안 들어간다. 12/17에 만들었다(#29, `backend/mrwriter/`).

**`GET /api/mr-writer/branches`**: push가 감지된 **내** 브랜치다(최근 push 순). 나의 현황 배너도 이 값을 쓴다.

```json
{
  "branches": [
    { "branch": "feature/18-login-form", "push_count": 3, "commit_count": 5, "last_pushed_at": "2026-12-15T06:40:00Z",
      "issue": { "iid": 18, "title": "로그인 폼 만들기" }, "mr": null },
    { "branch": "feature/9-dashboard-card", "push_count": 6, "commit_count": 11, "last_pushed_at": "2026-12-15T04:20:00Z",
      "issue": { "iid": 9, "title": "대시보드 정체 카드" }, "mr": { "iid": 9, "draft": true, "description_empty": null } }
  ]
}
```

- `mr.description_empty`(MR 본문이 비었는지)는 지금 항상 `null`이다. 정규화가 MR 이벤트에 본문을 싣지 않아서 알 수 없다. 화면은 `null`이면 "본문 비어 있음" 표시를 안 한다.

화면은 두 단계다. ① 브랜치를 고르면 쌓인 push 목록과 [MR 메시지 만들기] 버튼이 보이고, ② 버튼을 누르면 AI 초안 화면으로 바뀐다. 초안 화면에서 [← push 목록]으로 돌아간다.

**`GET /api/mr-writer/branches/{branch}/pushes`** (1단계): `{branch}`는 URL 인코딩한다(`feature%2F18-login-form`).

```json
{
  "branch": "feature/18-login-form",
  "issue": { "iid": 18, "title": "로그인 폼 만들기" },
  "target_branch": "develop",
  "commit_count": 5,
  "file_count": 5,
  "pushes": [
    { "seq": 1, "pushed_at": "2026-12-15T01:12:00Z",
      "commits": [ { "sha": "a1c2e3f", "message": "feat: 로그인 폼 UI 추가" }, { "sha": "b4d5f60", "message": "feat: 입력값 검증 추가" } ],
      "files": ["frontend/src/components/LoginForm.vue", "frontend/src/validators.js"] }
  ]
}
```

- push 목록은 `events`의 `push`·`commit` 이벤트를 브랜치로 모아 만든다(ERD "MR 메시지 작성 데이터"). 최근 push가 아래로 간다.
- 그 브랜치로 저장된 커밋만 센다. develop을 머지해 오면서 같이 실려 온 develop 커밋과 `Merge …` 머지 커밋은 빼고, 그래서 커밋이 하나도 안 남은 push는 목록에서 숨긴다(`seq`는 남은 push끼리 1부터). 브랜치 목록의 `push_count`·`commit_count`도 같은 기준이다.
- 브랜치 목록에서 머지된 MR의 브랜치는 뺀다. `files`는 레포 안 경로 그대로다(`frontend/src/LoginForm.vue`). 커밋 `message`는 첫 줄이고 `sha`는 7자리다.
- `{branch}`에 해당하는 push가 없으면 404 `not_found` "이 브랜치에 쌓인 push가 없어요."다.
- 초안은 만들 때마다 `mr_drafts`에 저장한다. 다시 열 때는 아래 `GET /api/mr-writer/drafts`로 마지막 초안을 읽는다.

**`POST /api/mr-writer/drafts`** (2단계: [MR 메시지 만들기])

```json
// 요청
{ "branch": "feature/18-login-form", "issue_iid": 18 }

// 200
{
  "branch": "feature/18-login-form",
  "target_branch": "develop",
  "title": "feat: 로그인 폼 화면 추가",
  "body": "## 관련 이슈\nCloses #18\n\n## 작업 내용\n이메일·비밀번호로 로그인하는 폼을 만들고 로그인 API에 연결해요. ...\n\n- 로그인 폼 화면 추가\n  - 이메일·비밀번호 입력 칸과 `validators.js` 입력값 검증\n...\n\n## 리뷰 포인트\n- `api/auth.js`의 401 처리: ... 봐 주세요\n...\n\n---\nFlowLab AI로 생성됨",
  "sources": [
    { "section": "관련 이슈", "text": "Closes #18", "refs": { "branch": ["feature/18-login-form"] } },
    { "section": "작업 내용", "text": "로그인 폼 화면 추가", "refs": { "commit": ["a1c2e3f", "b4d5f60"], "file": ["frontend/src/validators.js"] } },
    { "section": "리뷰 포인트", "text": "`api/auth.js`의 401 처리: ... 봐 주세요", "refs": { "commit": ["d2b3c4e"], "file": ["frontend/src/api/auth.js"] } }
  ],
  "based_on_pushes": 3,
  "sent_diff": true,
  "past_mrs": [
    { "iid": 12, "title": "로그인 API 추가", "url": "https://lab.ssafy.com/tjdgus1947/final-pjt/-/merge_requests/12" }
  ],
  "suggested_issue": { "iid": 18, "title": "로그인 폼 만들기" },
  "created_at": "2026-12-15T06:52:00Z",
  "gitlab_new_mr_url": "https://lab.ssafy.com/tjdgus1947/final-pjt/-/merge_requests/new?merge_request[source_branch]=feature/18-login-form",
  "open_mr": null
}
```

- **관련 이슈는 사람이 고르고 AI는 추천만 한다(#41).** `issue_iid`(없어도 됨)는 화면에서 고른 이슈이고, 칸이 없으면 브랜치 이름의 이슈 번호를 쓴다. `null`이면 [선택 안 함]이라 이슈 없이 만든다. **둘 다 열린 이슈일 때만 쓴다**: 닫힌 이슈면 `Closes #`을 비워 두고 AI에도 그 이슈를 보내지 않는다(GitLab을 못 읽어 상태를 모르면 번호를 그대로 쓴다). 이 이슈가 본문 `Closes`와 AI에 보내는 이슈 내용이 된다. `suggested_issue`는 AI가 열린 이슈(제목만 보냄) 중에서 추천한 하나이고 본문에는 넣지 않는다. 뚜렷한 게 없거나 목록에 없는 번호면 `null`이다.
- `open_mr`: 이 브랜치로 이미 열려 있는 MR `{ "iid": 59, "url": "…/-/merge_requests/59" }`. 없거나 닫힘·머지됐으면 `null`이다. 같은 브랜치로 MR을 또 만들면 GitLab이 막으므로, 있으면 화면 버튼이 본문을 복사하고 이 MR의 수정 화면(`{url}/edit`)을 연다. 없으면 `gitlab_new_mr_url`에 제목·본문을 실어 열어 GitLab 칸이 채워진다(주소가 7,500자를 넘으면 제목만 싣고 본문은 복사).
- 템플릿은 레포의 `.gitlab/merge_request_templates/MR.md`를 읽는다(협업 컨벤션 시나리오 3-1. GitLab 기본 템플릿 이름 `Default.md`와 겹치지 않게 `MR.md`). 제목 머리말은 커밋 머리말(`feat`·`fix`·`refactor`·`docs`) 중 하나다.
- AI에 보내는 내용은 커밋 메시지(본문까지), 바뀐 파일 이름, 이슈 제목·본문, 코드 diff, 그리고 같은 브랜치에서 내가 만든 이전 초안이다. 코드 diff는 설정(4.7 `send_code_diff`)으로 끌 수 있다(12/18 #32부터 기본 켜짐). 응답의 `sent_diff`가 이 초안을 만들 때 diff를 실제로 보냈는지다.
- **작업 내용은 지금 쌓인 push의 커밋에서만 나온다(#43).** 커밋은 위 push 목록과 같은 기준(이 브랜치로 저장된 커밋, 머지 커밋 뺌)이다. 이슈·이전 초안·지난 MR은 이유와 표현을 돕는 데만 쓰고, 거기에만 있고 커밋에 없는 내용은 쓰지 않는다. 코드 diff도 GitLab compare 결과 중 **이 커밋들이 바꾼 파일만** 보내고(이름 바꾼 파일은 옛 경로로도 맞춤), 길이는 파일마다 고르게 나눠 자른다(한 파일 몫 = 30,000자 ÷ 파일 수, 800~4,000자). 큰 파일 하나가 앞에서 몫을 다 써서 뒤 파일이 빠지던 것을 막으려는 것이다.
- **AI는 커밋을 한 줄씩 옮기지 않고 종합해서 쓴다(#32).** 커밋 본문과 diff를 읽고 같은 목적의 변경을 묶어 "무엇이 어떻게, 왜 바뀌었나"로 쓴다. 본문의 `작업 내용`은 요약 1~3문장(묶음 전체를 아우름) + 묶음(`- `) 1~7개 + 묶음마다 세부(`  - `) 0~3개이고(#43, 한 변경만 길게 쓰지 않게), `리뷰 포인트`는 어느 파일의 무엇을 왜 봐야 하는지 부탁하는 말로 0~3개다.
- **[다시 만들기]면 이전 초안을 고쳐 쓴다(#32).** 그 브랜치에서 내가 만든 마지막 초안(제목·본문, 꼬리말 뺌)과 그 뒤에 쌓인 커밋(`new_commits`)을 같이 보낸다. AI는 이전 초안의 말투·표현만 참고하고 내용은 지금 커밋에서 다시 쓴다(#43). 이전 초안에 있어도 지금 커밋으로 뒷받침되지 않으면 뺀다. 그 뒤에 쌓인 커밋은 초안의 `based_on_after_sha`가 가리키는 push 다음 push들이다(그 push가 숨긴 push였으면 초안을 만든 시각 뒤 push).
- **비슷한 지난 MR을 검색해서 근거로 넣는다(#32, F1306 검색 → F1308 RAG).** 검색어는 이슈 제목 + 커밋 제목(머리말 뗌)이고, 검색 모듈이 이 레포에서 머지된 MR 중 비슷한 것 최대 3개(지금 브랜치 MR 제외)를 준다. AI는 작업 내용·요약에는 쓰지 않고(#43, 이번 MR의 변경이 아니라서), 이번 변경이 그 MR과 이어져 리뷰어가 같이 봐야 할 때만 리뷰 포인트에서 언급하며 `refs.mr`에 `"!12"`를 단다. 작업 묶음에 단 `!12`는 서버가 버리고, **지난 MR만 근거로 단 리뷰 포인트도 버린다**(커밋·파일·이슈 근거가 하나는 있어야 함). 응답의 `past_mrs`는 검색이 찾아 AI에 보낸 지난 MR 전부다(화면의 "비슷한 MR 이력", 다시 보기에도 남는다). 그중 실제 근거로 쓴 것은 `sources[].refs.mr`에도 있다. 검색 함수는 `insights.search.search_mrs`(성현, 타임아웃 2초)이고, 설정 `MRWRITER_SEARCH_MRS`를 비우거나 검색이 실패하면(ES 장애·색인 전) 지난 MR 없이 초안을 만든다(503 아님). 검색 함수 모양은 `backend/mrwriter/similar.py`.
- 이슈를 템플릿(`.gitlab/issue_templates/Feature.md`·`Bug.md`, 시나리오 3-2·3-3)으로 썼으면 본문을 칸별로 나눠 보낸다. `완료 조건`은 리뷰 포인트, `기대 동작`은 버그 MR의 작업 내용 근거(`refs.issue`)가 된다. **이슈 본문이 없으면(제목만 보냄) 이슈는 근거가 될 수 없다**: 본문이 없는데 "완료 조건 확인"을 지어낸 일이 있어서(#32) 서버가 그 근거를 버린다. 제목 머리말은 버그 이슈면 `fix`, 기능 이슈면 `feat`를 먼저 권하고, 이슈가 없으면 커밋에서 가장 많이 쓴 머리말을 권한다. 템플릿 없이 쓴 이슈는 본문 앞 2,000자만 보낸다. 이 기준들은 코드에 고정이다(아래 `settings/mr-writer`는 코드 diff 보내기만 바꾼다).
- `body` 맨 아래에 `---`와 `FlowLab AI로 생성됨` 한 줄을 붙인다. AI가 쓰는 게 아니라 서버가 붙이므로 항상 있고, 근거(`sources`)는 없다. 사용자가 지우고 쓸 수도 있다.
- `sources`는 본문의 `Closes`·작업 묶음·리뷰 포인트 한 줄마다 하나다(요약과 세부 줄은 따로 없다. 세부는 그 묶음의 근거를 같이 쓴다). `section`은 `관련 이슈`·`작업 내용`·`리뷰 포인트`, `refs`는 종류별 배열 묶음 `{ "commit": [SHA 7자리], "file": [경로], "issue": ["#18"], "mr": ["!12"], "branch": [브랜치] }`에서 있는 것만 담는다. 한 묶음이 커밋 여러 개와 파일 여러 개에서 나올 수 있어서다(ERD `mr_drafts.sources`와 같은 형식). #32 전에 저장한 초안(`{text, type, refs: [...]}`)은 읽을 때 이 모양으로 바꾸고 `section`은 `null`이다.
- 근거가 없는 묶음·리뷰 포인트는 쓰지 않는다. 서버가 AI 답을 검사해서 입력에 없는 커밋·파일·이슈를 가리키는 근거는 버리고, 근거가 하나도 안 남은 묶음은 세부까지 같이 뺀다. **작업 묶음은 이번 커밋이나 파일 근거가 있어야 남는다**(#43, 이슈 근거만으로는 못 남음. 리뷰 포인트는 이슈 근거만으로도 됨). 작업 내용이 다 빠지면 커밋 메시지 첫 줄로 모든 커밋을 채우고 요약은 뺀다(빈 초안이나 근거 없는 요약이 나오지 않게).
- **쌓인 커밋은 모두 작업 내용에 들어간다(#43).** AI가 어느 묶음에도 넣지 않은 커밋(묶음 근거에 sha가 없고, 그 커밋이 바꾼 파일도 다 근거에 있지는 않음)은 서버가 맨 아래 `- 그 밖의 변경` 묶음으로 붙이고, 세부는 그 커밋들의 제목(머리말 뗌, 8개 넘으면 "외 N개 커밋")이다. 근거는 그 커밋들이다.
- 본문은 서버가 템플릿 순서대로 조립한다. AI는 제목·작업 내용·리뷰 포인트 문장만 쓰고, `관련 이슈`(`Closes #번호`, 브랜치에 이슈 번호가 없으면 템플릿 그대로)와 `체크리스트`는 서버가 채운다. 리뷰 포인트가 없으면 템플릿 문구가 남는다.
- 템플릿을 GitLab에서 못 읽으면(파일이 기본 브랜치에 없거나 GitLab 장애) 코드에 넣어 둔 같은 템플릿을 쓴다. 이슈 본문을 못 읽으면 이슈 제목만 보낸다. 둘 다 초안 만들기를 막지 않는다.
- LLM은 SSAFY GMS(OpenAI 호환)다(`.env`의 `GMS_KEY`·`GMS_BASE_URL`·`LLM_MODEL`). 키가 없으면 503 `ai_unavailable`, 에러나 알아볼 수 없는 답이면 502 `ai_error`, 30초를 넘으면 504 `ai_timeout`이다. 실패하면 `mr_drafts`에 저장하지 않는다.

**`GET /api/mr-writer/issues`** (관련 이슈 드롭다운): GitLab의 열린 이슈를 최근에 바뀐 순으로 최대 100개 준다. `{ "issues": [{ "iid": 18, "title": "로그인 폼 만들기" }] }`. GitLab을 못 읽으면 빈 목록이다.

**`GET /api/mr-writer/drafts?branch={branch}`** (2단계를 다시 열 때): 그 브랜치에서 내가 만든 마지막 초안이다. 응답은 위 POST와 같은 모양에 `stale` 하나를 더한다.

```json
// 200
{ "branch": "feature/18-login-form", "title": "feat: 로그인 폼 화면 추가", "...": "POST 응답과 같은 필드", "stale": true }
```

- `stale`: 초안을 만든 뒤 그 브랜치에 push가 더 쌓였으면 true다(그 브랜치 마지막 push의 `after_sha` ≠ `mr_drafts.based_on_after_sha`). 화면은 "push가 더 쌓였어요"와 함께 [다시 만들기]를 권한다.
- 초안이 없으면 404 `not_found`다.
- 화면 흐름: [MR 메시지 만들기]를 누르면 먼저 GET한다. 초안이 있으면 그걸 보여주고(LLM을 다시 부르지 않음), 404면 POST로 만든다. [다시 만들기]는 항상 POST다.

**`PATCH /api/mr-writer/drafts`** ([임시저장]): 화면에서 고친 제목·본문으로 그 브랜치에서 내가 만든 마지막 초안을 바꾼다. LLM은 안 부르고 새 행도 안 만든다. 요청은 `{ "branch", "title"(1~300자), "body" }`, 응답은 GET과 같다. 초안이 없으면 404 `not_found`다. [다시 만들기]는 이전 초안을 고쳐 쓰므로 저장한 내용이 다음 초안에 이어진다.

---

### 4.6 항목 상세: `GET /api/items/{id}`

닫힌 항목도 열린다. MM 알림 링크로 들어오는 경우가 있기 때문이다. v0.4부터 `X-Project-Id`가 아니라 항목의 프로젝트로 권한을 본다. 그 프로젝트 팀원이 아니면 404다.

```json
// 200 (MR 코멘트 항목)
{
  "...": "Item 필드 전부",
  "detail": {
    "turn": {
      "now": [ { "member": Member, "role_text": "MR 작성자", "why": "은아님이 [필수] 코멘트를 남겨서 확인이 필요해요" } ],
      "waiting": [ { "member": Member, "role_text": "코멘트 단 사람", "why": "답을 기다리는 중" } ]
    },
    "close_conditions": [
      { "text": "그 코멘트에 \"해결했어요\" 답글", "met": false, "at": null },
      { "text": "MR이 머지 없이 닫힘", "met": false, "at": null }
    ],
    "close_note": "은아님이 MR을 승인하거나 MR이 머지돼도 이 코멘트는 닫히지 않아요",
    "thread": {
      "position": { "file": "src/components/GapList.vue", "line": 42 },
      "notes": [
        { "author": Member, "at": "2026-12-15T02:02:00Z", "body": "[필수] 정체가 0건일 때 빈 화면만 보여요. ...", "resolved_mark": false }
      ]
    },
    "mr_comments": [
      { "item_id": 181, "prefix": "required", "text": "빈 목록일 때 안내 문구 추가", "status": "waiting", "resolved_at": null, "is_this": true },
      { "item_id": 176, "prefix": "required", "text": "카드 날짜를 상대 시간으로", "status": "resolved", "resolved_at": "2026-12-15T04:20:00Z", "is_this": false }
    ],
    "history": [
      { "at": "2026-12-15T02:02:00Z", "type": "detected", "text": "은아님 [필수] 코멘트 → 항목 생김" }
    ]
  }
}
```

| `detail` 필드 | 설명 |
|---|---|
| `turn.now` | 지금 차례인 사람(받는 사람)과 이유 문장이다 |
| `turn.waiting` | 요청하고 기다리는 사람(`actor`)이다 |
| `close_conditions` | 하나라도 일어나면 닫히는 조건과 충족 여부다. kind별 목록은 아래 표 |
| `close_note` | 헷갈리기 쉬운 것 한 줄이다. 코멘트 항목은 "승인하거나 머지돼도 안 닫혀요", 이슈 코멘트는 "이슈가 닫혀도 안 닫혀요". 없으면 `null` |
| `thread` | 코멘트 항목(`comment` · `issue_comment`)만 있다. 스레드 시작 코멘트와 답글이다(`events`의 `note_created`를 `discussion_id`로 모음). **고친 코멘트는 마지막 수정본(`note_updated`)의 본문을 보여 주고**, 순서와 시각은 처음 단 그대로다(12/20). `body`는 정규화가 실은 본문(2000자까지, 머리말 포함 원문)이고, 정규화 v1.4 전 이벤트는 200자 미리보기다. `position`은 코드 줄 코멘트(`DiffNote`)일 때만 `{ "file", "line" }`이고, 파일 전체에 단 코멘트는 `line`이 `null`이다. 나머지 kind는 `thread`가 `null` |
| `mr_comments` | MR 항목(`review` · `comment` · `merge`)만 있다. 같은 MR의 머리말 코멘트 항목 목록이다(오래된 순). `text`는 본문에서 머리말을 뗀 것이다. 나머지 kind는 `[]` |
| `history.type` | `detected` · `gap` · `notified` · `resolved` · `dismissed` |

**`close_conditions` (kind별)**

| kind | 조건 |
|---|---|
| `review` | 그 리뷰어 Approve · MR 머지 · MR이 머지 없이 닫힘 |
| `comment` | 그 코멘트에 "해결했어요" 답글 · 질문한 사람이 "해결했어요" 답글 · MR이 머지 없이 닫힘 |
| `issue_comment` | 그 코멘트에 "해결했어요" 답글 · 질문한 사람이 "해결했어요" 답글 |
| `merge` | 누군가 머지 · MR이 머지 없이 닫힘 |
| `issue` | 이슈 닫힘 (직접 Close 또는 `Closes #` MR 머지) |

할 일이 없어져서 닫힌 항목은 그 이유가 `met: true`인 줄로 하나 더 붙는다: 담당자에서 빠짐(`unassigned`) · 리뷰어에서 빠짐(`reviewer_removed`) · 승인이 취소됨(`mr_unapproved`) · 코멘트에서 머리말을 지움(`prefix_removed`). 그렇게 닫힌 항목에만 나온다.

---

### 4.7 설정

목록형 설정(`members`)은 **PUT으로 목록 전체를 바꾼다**. 화면이 표 하나를 통째로 저장하는 방식이라 단순하다.

v0.4: `members`와 `connections`는 고른 프로젝트 기준이고, 나머지(`thresholds` · `mr-writer`)는 모든 프로젝트에 같이 적용된다. `notifications`는 12/22부터 고른 프로젝트 기준이다. 화면은 공통 설정 제목 옆에 "모든 프로젝트 공통"을 띄운다. 설정 화면 순서는 연결 상태 → 팀원 · 계정 연결 → 알림 → 감지 기준 → MR 메시지 작성 → 파이프라인 상태다(12/22).

**`GET · PUT /api/settings/members`**

```json
{
  "members": [
    { "member_id": 1, "name": "성현", "roles": ["frontend", "data"], "gitlab_username": "tjdgus1947", "mm_username": "tjdgus1947", "is_active": true },
    { "member_id": 2, "name": "은아", "roles": ["backend"], "gitlab_username": null, "mm_username": "dmsdk702", "is_active": true }
  ]
}
```

PUT에서 `member_id`가 없는 행은 새로 만들고, 빠진 행은 `is_active: false`로 바꾼다(지우지 않음).

v0.4부터 GET은 고른 프로젝트의 팀원만 준다. PUT에서 새로 만든 팀원은 그 프로젝트에 넣고, 빠진 행은 **그 프로젝트에서만 뺀다**(`project_members` 행 삭제, `is_active`는 그대로. 다른 프로젝트에서는 계속 팀원). 이름·계정은 사람마다 하나라 고치면 모든 프로젝트에 같이 바뀐다. **`roles`는 그 프로젝트에서만 바뀐다**(`project_member_roles`).

**`GET · PUT /api/settings/thresholds`**

```json
{
  "review_wait_minutes": 1440,
  "comment_wait_minutes": 1440,
  "merge_wait_minutes": 1440,
  "issue_wait_minutes": 4320
}
```

- 값은 분 단위이고 1 ~ 10080(7일)이다. Flink가 60초마다 다시 읽는다.
- `comment_wait_minutes`는 MR 코멘트와 이슈 코멘트에 같이 쓴다.
- 확장 칸(`mm` · `unassigned` · `change`)은 DB에 남아 있지만 API에는 안 나온다.
- 바뀐 값은 새로 생기는 항목부터 적용된다(이미 대기 중인 항목의 타이머는 그대로). 화면 저장 버튼 옆에 이 문장을 띄운다.

**`GET · PUT /api/settings/notifications`**

```json
{ "gap_alert_enabled": true, "cc_actor": true, "close_alert_enabled": true, "quiet_start": "22:00", "quiet_end": "08:00" }
```

조용한 시간만 한국 시간 `HH:MM`이다.

- **고른 프로젝트(`X-Project-Id`)의 설정이다(12/22).** 알림이 그 프로젝트 MM 채널로 가므로 켜고 끄기·cc·조용한 시간도 팀마다 정한다. 처음 읽으면 기본값(위 예시)으로 만든다. 그 프로젝트 팀원이 아니면 404다.
- 알림 서비스는 항목 프로젝트(`item_key` 두 번째 칸)의 설정을 쓴다. 조용한 시간이 끝나는 아침 요약도 프로젝트마다 그 프로젝트 설정으로 보낸다.

**`GET /api/settings/connections`**

```json
{
  "gitlab": { "project_path": "tjdgus1947/final-pjt", "web_url": "https://lab.ssafy.com/tjdgus1947/final-pjt", "last_event_at": "2026-12-15T07:04:00Z", "ok": true },
  "mattermost": { "channel_name": "final-pjt", "last_event_at": "2026-12-15T06:51:00Z", "ok": true },
  "ai": { "provider": "SSAFY GMS", "model": "gpt-5.4-mini", "ok": true, "tokens_this_week": 18420 }
}
```

- `last_event_at`은 `events`에서 그 출처(`gitlab`·`mattermost`)로 가장 늦게 받은 시각(`received_at`)이다. 받은 적이 없으면 `null`이다. 백필이 넣은 행(`data.via = 'backfill'`)은 웹훅 수신이 아니라서 세지 않는다(12/18).
- `ok`는 마지막 수신이 24시간 안이면 true다.
- v0.4: `gitlab` · `mattermost`는 고른 프로젝트의 레포·채널이다. `channel_name`은 `projects.mm_channel_name`이고 등록 안 했으면 `null`이다(화면은 "채널 이름 없음"). `last_event_at`도 그 프로젝트(`events.project_id`)에서만 센다. `ai`는 공통이다.
- `ai`는 MR 메시지 작성(AI) 연결 상태다. `GMS_KEY`가 있으면 위 모양이고 없으면 `null`이다. `tokens_this_week`는 지난 7일 동안 초안을 만들며 쓴 토큰 합(GMS 응답의 `usage.total_tokens`, `mr_drafts.tokens_used`)이다. 외부 AI 비용을 팀이 보려고 횟수 대신 토큰을 보여 준다(12/18 #32). 키가 맞는지는 실제로 불러 봐야 알아서 `ok`는 키가 있으면 true다.

**`GET · PUT /api/settings/mr-writer`** (확장)

팀 전체에 적용되는 MR 메시지 작성 기준이다. **바꿀 수 있는 건 `send_code_diff` 하나**이고, 나머지는 코드에 고정된 값을 보여 주기만 한다(PUT에 넣어도 무시). 저장은 한 줄짜리 테이블 `mr_writer_settings`(ERD).

```json
{
  "template_path": ".gitlab/merge_request_templates/MR.md",
  "title_prefixes": ["feat", "fix", "refactor", "docs"],
  "send_commit_messages": true,
  "send_file_names": true,
  "send_issue_text": true,
  "send_previous_draft": true,
  "send_code_diff": true
}
```

`send_code_diff`는 **12/18(#32)부터 기본으로 켠다.** diff까지 종합해야 커밋 메시지를 옮겨 적는 수준을 넘는 초안이 나와서다. 켜 두면 **소스 코드가 외부 AI(SSAFY GMS)로 그대로 나간다.** 설정 화면은 토글 아래에 이 주의 문구를 늘 보여 주고, 켜져 있으면 강조한다. 이미 있던 설정 줄은 사람이 저장한 적이 없을 때만(`updated_by`가 비었을 때) 켠다(`mrwriter/0003`). `send_previous_draft`(같은 브랜치의 이전 초안 보내기)는 고정값 true다.

켜졌을 때 보내는 diff:
- GitLab compare(`from` = 대상 브랜치, `to` = 소스 브랜치, 공통 조상 기준). MR에 들어갈 변경만이라 develop을 머지해 온 브랜치여도 develop 쪽 변경은 안 들어간다.
- 비밀이 들 만한 파일(`.env*`, 키·인증서, 이름에 `secret`·`credential`이 든 파일)과 잠금 파일·`.min.js`·지운 파일은 통째로 뺀다. 남은 줄에서도 `…_KEY`·`token`·`password`·`secret` 같은 이름의 값은 `***`로 가린다.
- 이번 커밋이 바꾼 파일만 보내고, 모두 30,000자 안에서 파일마다 고르게 나눠 자른다(한 파일 800~4,000자, 4.5 "작업 내용은 지금 쌓인 push의 커밋에서만", #43).
- GitLab에서 diff를 못 읽으면 diff 없이 초안을 만들고 `sent_diff`는 false다.

### 4.8 검색 · 추천 · 집계 · 파이프라인 상태

SSAFY 명세(F1304~F1307 · F1311)에 맞춰 12/18에 더했다(`backend/insights/`). **파이프라인이 만든 결과를 읽기만 한다.** 테이블(`docs` · `doc_recommendations` · `daily_stats` · `file_trends` · `pipeline_runs`)은 Flink·Airflow·Spark가 만들고, Django 모델은 `managed = False`라서 마이그레이션이 테이블을 바꾸지 않는다.

| API | 읽는 곳 | 누가 만드나 |
|---|---|---|
| `/api/search` | ES 색인 `sotong-docs` (한글 형태소 분석기 nori) | Airflow `sotong_search`가 5분마다 바뀐 문서만 색인 |
| `/api/items/{id}/similar` | ES 색인 `sotong-docs` + `doc_recommendations` | ES는 요청할 때 바로 찾는다(키워드). 임베딩 순위는 Airflow `sotong_search`가 5분마다 색인 다음에 계산하고, `sotong_recommend`가 매시 20분에 임베딩을 다시 만든 문서까지 한 번 더 계산 |
| `/api/search/suggest` | ES 색인 `sotong-docs`의 `suggest` 칸 (completion) | 같은 `sotong_search`가 문서마다 제목·키워드를 넣는다 |
| `/api/stats/daily` | `daily_stats` | Airflow `sotong_daily` → Spark (매일 0시 30분, 서울 날짜) |
| `/api/stats/compare` | `daily_stats` + 원본 `events` 건수 | 같은 `daily_stats`를 기간으로 묶고, 원본과 대조는 요청 때 한다 |
| `/api/stats/files` | `file_trends` | 같은 DAG의 Spark 작업 (HDFS 최근 7일 파티션) |
| `/api/pipeline/status` | `events` · `docs` · `pipeline_runs` · ES 건수 | 단계마다 실행 기록을 `pipeline_runs`에 남김. 전체 합계 한 줄 + 프로젝트마다 한 줄(12/20) |

**`GET /api/search?q=리뷰 기준&group=comment`**: 나의 현황·팀 현황 검색창이다. 검색어가 제목·본문에 들어간 논의 문서를 찾고, 그 문서에 붙은 **MVP 항목**으로 바꿔 준다. 화면은 지금 보고 있는 목록을 `item_id`로 거르고, 화면에 보이는 글(종류·제목·브랜치·번호·이름)에 검색어가 있는 항목도 같이 남긴다(12/19, `frontend/src/search.js`).

| 쿼리 | 값 | 기본 |
|---|---|---|
| `q` | 검색어 1~100자. 앞뒤·연속 공백은 하나로 | 필수 |
| `group` | `review` · `comment` · `merge` · `issue` | 없음(전체) |

```json
// 200
{
  "query": "리뷰 기준",
  "matched_docs": 3,
  "results": [
    { "item_id": 181, "kind": "comment", "group": "comment", "status": "waiting", "doc_kind": "thread", "score": 7.41,
      "title_html": "MR !9 대시보드 정체 카드",
      "snippet_html": "…<mark>리뷰</mark> <mark>기준</mark>을 정해 두면 &lt;GapList&gt;에서…" }
  ]
}
```

- 점수 순이다. 검색어는 점수(`multi_match`: 제목 2배 · 키워드 1.5배 · 본문, 검색어 단어가 전부 들어간 문서만. 단어가 세 칸에 나뉘어 있어도 된다(`cross_fields`, 12/19))에, `project_id`는 필터에 들어간다. 문서는 50개까지 보고, 한 항목이 여러 문서에 걸리면 가장 높은 것 하나만 준다.
- `title_html` · `snippet_html`은 **서버가 이스케이프한 HTML**이고 검색어만 `<mark>`로 감싼다(ES `encoder: html`). 화면은 이 두 칸만 `v-html`로 넣는다. 강조할 게 없으면 원문을 이스케이프해서 앞부분만 준다.
- `matched_docs`는 항목으로 바꾸기 전 문서 수다. MM 메시지처럼 항목이 없는 문서도 센다.
- 검색어가 비었거나 100자를 넘거나 `group`이 4묶음 밖이면 400 `validation_error`다. 검색 서버가 꺼져 있거나 5초 안에 답이 없으면 503 `search_unavailable` "검색 서버가 응답하지 않아요. 잠시 뒤 다시 시도해 주세요."다. 색인을 아직 한 번도 안 만들었으면 에러 대신 빈 결과다.

**`GET /api/search/suggest?q=로그`** (심화 F1314 검색 확장 · 자동완성): 검색창에 글자를 치는 동안 그 글자로 시작하는 후보를 준다. 화면은 0.15초 멈추면 부르고, 후보를 고르면 그 말로 `/api/search`를 부른다.

```json
// 200
{ "query": "로그", "suggestions": ["로그인 폼 화면", "로그인", "LoginForm.vue"] }
```

- 후보는 문서마다 넣어 둔 **제목, 머리말(`feat:` · `Draft:`)을 뗀 제목, 키워드(파일 경로·명사)** 다. ES completion 칸(메모리의 접두어 트리)이라 색인 전체를 훑지 않는다. 같은 글은 한 번만, 8개까지다. **고른 프로젝트의 문서에서만** 나온다(12/19, completion 칸의 `project` 문맥).
- `q`가 비었거나 50자를 넘으면 400 `validation_error`, 검색 서버가 2초 안에 답이 없으면 503 `search_unavailable`이다. 색인이 없거나 아직 자동완성 칸이 없으면(아래 매핑 판 올리기 전) 빈 목록이다. 화면은 실패하면 후보만 안 띄우고 검색은 그대로 한다.
- 색인 매핑에 판(`_meta.version`, 지금 3)을 둔다. `sotong_search`는 판이 낮으면 **색인을 지우고 새 매핑으로 다시 만들어 전체를 색인**한다(completion 칸의 문맥은 있던 칸에 더할 수 없어서). 원본은 Postgres `docs`라 잃는 건 없지만 그 몇 초 동안은 검색 결과가 빈다. 그 뒤로는 다시 바뀐 문서만 색인한다.

**`GET /api/items/{id}/similar`**: 항목 상세의 "비슷한 이전 논의"다. 두 가지를 합쳐 준다(12/20).

1. **키워드 추천**: 여는 순간 ES에서 단어가 30% 이상 겹치는 같은 프로젝트 문서를 3개까지 찾는다. 방금 단 코멘트라 문서가 아직 없으면 항목 제목·인용으로 찾는다. 글이 10자 미만이면 찾지 않고, ES가 꺼져 있거나 1.5초 안에 답이 없으면 조용히 건너뛴다(503 아님)
2. **임베딩 추천**: Airflow가 미리 계산해 둔 순위(5개까지)를 뒤에 붙인다. 화면을 열 때 임베딩을 계산하지 않는다

같은 문서가 둘 다에 있으면 한 줄로 합치고 이유를 더한다. 순서는 연관 높은 순으로 ① 둘 다 찾은 문서(임베딩 순위 순) ② 키워드 추천만 ③ 임베딩 추천만이다. 화면은 앞의 3개만 먼저 보여 주고 나머지는 접는다. 상세를 연 뒤 임베딩 계산이 끝나면 다시 열 때 순서가 바뀔 수 있다.

```json
// 200
{
  "doc_key": "thread:1515083:3f2a…",
  "computed": true,
  "can_self_resolve": true,
  "similar": [
    { "rank": 1, "score": 0.812, "reasons": ["같은 파일 GapList.vue", "같은 키워드 정체", "내용이 비슷해요"],
      "doc": { "kind": "thread", "title": "MR !5 정체 목록", "state": "resolved", "prefix": "question", "mr_iid": 5, "issue_iid": null,
               "note_count": 3, "created_at": "2026-12-11T04:10:00Z", "keywords": ["GapList.vue", "정체"],
               "url": "https://lab.ssafy.com/tjdgus1947/final-pjt/-/merge_requests/5#note_5410" },
      "item_id": 142,
      "resolve_reply": "해결했어요 (참고: https://lab.ssafy.com/tjdgus1947/final-pjt/-/merge_requests/5#note_5410)" }
  ]
}
```

- 임베딩 추천의 점수 = 0.7 × 임베딩 코사인 유사도 + 0.2 × 키워드 겹침(Jaccard) + 0.1 × 최신성(exp(−경과일/14)) + 해결된 논의면 0.05. 유사도 0.25 미만은 빼고 5개까지다. 자기 자신, 같은 MR·이슈의 문서, 임베딩이 없는 문서(본문 10자 미만 포함)는 넣지 않는다. 다시 계산하면 그 문서의 이전 순위를 통째로 바꾼다.
- 키워드 추천의 `score`는 ES 점수라 위 점수와 크기가 다르다. 순서는 `rank`를 쓴다.
- `computed: false`는 두 방법 모두 찾은 게 없을 때다. `similar`는 `[]`다.
- `reasons`는 화면에 띄우는 이유 칩이다: 같은 파일(경로 키워드) · 같은 키워드 · 내용이 비슷해요(유사도 0.8 이상이거나 다른 이유가 없을 때) · 같은 단어가 많아요(키워드 추천).
- `item_id`는 추천된 문서에 붙은 MVP 항목이다(없으면 `null`). 화면은 [항목 열기]에 쓴다.
- `can_self_resolve`는 **로그인한 사람이 질문한 사람(`actor`)이고 열린 코멘트 · 이슈 코멘트 항목**일 때 true다(판정규칙 v2.2). 그때만 추천마다 `resolve_reply`를 채운다. 이 문구를 그 GitLab 스레드에 답글로 달면 normalizer가 "해결했어요"를 찾아 항목이 닫힌다(signal `asker_resolved`).
- 없는 항목이면 404 `not_found`다.

**`GET /api/stats/daily?days=7`**: 팀 현황의 팀 소통 일지다. 어제까지 `days`일(서울 날짜, 1~31, 기본 7)이다. 오늘은 하루가 안 끝나서 넣지 않는다.

```json
// 200
{
  "start": "2026-12-11", "end": "2026-12-17",
  "kinds": ["review", "comment", "issue_comment", "merge", "issue"],
  "days": [
    { "day": "2026-12-14", "computed": true, "opened": 17, "resolved": 14, "dismissed": 1, "gaps": 2,
      "activity": { "note_created": 31, "push": 9, "mr_updated": 6 },
      "by_kind": { "review": { "opened": 4, "resolved": 4, "dismissed": 0, "gaps": 0, "median_resolve_minutes": 38.5 }, "...": "kinds 순서대로" } },
    { "day": "2026-12-16", "computed": false, "opened": 0, "resolved": 0, "dismissed": 0, "gaps": 0, "activity": {}, "by_kind": { "...": "전부 0" } }
  ]
}
```

- 계산 안 된 날도 `computed: false`와 0으로 채운다. 차트의 날짜 축이 끊기지 않게.
- `activity`는 그날 받은 이벤트 종류별 건수, `by_kind`는 MVP 5종별 열림·해결·조건 사라짐·정체 건수와 해결까지 걸린 시간 중앙값(분)이다.
- Spark가 HDFS의 그날 파티션을 읽어 계산하고, 같은 날짜를 다시 돌리면 그 날짜 행을 통째로 바꾼다. 계산할 때 `activity` 합계 = HDFS 이벤트 건수, `opened` 합계 = 그날 열린 항목 건수를 대조해서 다르면 실패로 남긴다(`pipeline_runs`).
- `days`가 1~31 밖이거나 숫자가 아니면 400 `validation_error`다.

**`GET /api/stats/compare?days=7`** (심화 F1312 기간별 비교): 어제까지 `days`일(이번 기간)과 그 앞 `days`일(그 전 기간)을 `daily_stats`로 묶어 비교한다. 팀 소통 일지 아래 "그 전 7일과 비교"가 읽는다. `days`는 1~15, 기본 7이다.

```json
// 200
{
  "days": 7,
  "current": {
    "start": "2026-12-11", "end": "2026-12-17", "computed_days": 7,
    "totals": { "opened": 23, "resolved": 19, "dismissed": 1, "gaps": 2, "activity": 103 },
    "daily": [ "…/api/stats/daily의 days와 같은 모양, 빈 날은 0" ],
    "check": { "ok": true, "aggregated": 103, "source": 103, "mismatch_days": [] }
  },
  "previous": { "start": "2026-12-04", "end": "2026-12-10", "...": "같은 모양" },
  "change": {
    "opened": { "current": 23, "previous": 21, "diff": 2, "rate": 9.5 },
    "...": "resolved · dismissed · gaps · activity"
  }
}
```

- 기간의 시작과 끝은 서울 날짜다. 계산 안 된 날은 0으로 채운다(`computed_days`로 며칠이 계산됐는지 안다).
- `rate`는 증감률(%)이고, 그 전 기간이 0이면 `null`이다(0으로 나누지 않는다).
- **`check`는 기간 전체 건수 대조다.** 날마다 집계(`activity` 합)와 원본 `events` 건수(occurred_at의 서울 날짜, HDFS 적재와 같은 기준)를 비교해서, 다른 날을 `mismatch_days`로 준다. 집계 뒤에 그날 이벤트가 늦게 들어오거나(주기 수집·백필) 그날 집계가 아직 없으면 생긴다. 그 날짜는 `sotong_daily`를 `{"day": "YYYY-MM-DD"}`로 다시 돌리면 맞춰진다.
- `days`가 1~15 밖이거나 숫자가 아니면 400 `validation_error`다.

**`GET /api/stats/files?limit=10`**: 팀 현황의 "논의가 몰리는 파일"이다. 가장 최근에 계산한 7일(HDFS 최근 7개 날짜 파티션)이다.

```json
// 200
{
  "end_day": "2026-12-17",
  "files": [
    { "path": "backend/items/views.py", "commits": 6, "code_comments": 4, "authors": 2, "score": 14.0,
      "daily": [ { "day": "2026-12-11", "commits": 0, "code_comments": 0 }, "...", { "day": "2026-12-17", "commits": 2, "code_comments": 1 } ] }
  ]
}
```

- `commits`는 그 파일을 바꾼 커밋 수(머지 커밋 제외), `code_comments`는 그 파일 줄에 단 코멘트(`DiffNote`) 수, `authors`는 바꾸거나 코멘트한 사람 수다. `score` 순으로 `limit`개(1~50, 기본 10)다.
- `daily`는 7일을 다 채운다(없는 날은 0).
- 한 번도 계산 안 했으면 `{ "end_day": null, "files": [] }`다.

**`GET /api/pipeline/status`**: 설정 화면의 파이프라인 상태다. **고른 프로젝트(`X-Project-Id`) 것만** 보여 준다(12/20. 12/19까지는 전체 기준이었다). 수집부터 화면까지 단계마다 건수와 최신 시각을 보여 줘서, 데이터가 어디서 끊겼는지 본다(F1311).

```json
// 200
{
  "stages": [
    { "key": "events", "label": "수집 (이벤트)", "count": 412, "latest_at": "2026-12-18T08:40:11Z" },
    { "key": "docs", "label": "논의 문서", "count": 50, "latest_at": "2026-12-18T08:38:04Z" },
    { "key": "search", "label": "검색 색인", "count": 50, "latest_at": "2026-12-18T08:45:02Z" },
    { "key": "recommend", "label": "추천 계산된 문서", "count": 35, "latest_at": "2026-12-18T08:20:40Z" },
    { "key": "hdfs", "label": "HDFS 적재 (최근 날짜)", "count": 61, "day": "2026-12-17", "latest_at": "2026-12-17T15:31:20Z" }
  ],
  "latest_webhook_at": "2026-12-18T08:40:11Z",
  "latest_backfill_at": "2026-12-18T08:30:02Z",
  "embedding_missing": 13,
  "keywords_missing": 0,
  "search_matches_docs": true,
  "runs": [
    { "stage": "search_index", "target_day": null, "source_count": 2, "written_count": 2, "ok": true,
      "message": "바뀐 문서 2건 색인, 원본 50 / 색인 50", "finished_at": "2026-12-18T08:45:02Z", "project_id": 1515083 }
  ]
}
```

- 숫자는 예시다. `events`는 그 프로젝트에서 `tick`을 뺀 전체, `latest_webhook_at`은 웹훅으로 받은 마지막 시각(백필 행 제외), `latest_backfill_at`은 백필로 넣은 마지막 시각이다.
- `embedding_missing`은 임베딩이 빈 문서 수다. 본문이 10자 미만이라 일부러 안 만든 문서도 들어간다. Airflow `embed_retry`가 나머지를 다시 만든다.
- `search_matches_docs`는 ES 색인 건수 = `docs` 건수인지다. 검색 서버가 꺼져 있으면 색인 건수와 이 값이 `null`이다(이 API는 503을 내지 않는다).
- `runs`는 단계(`collect` · `hdfs_load` · `daily_report` · `file_trends` · `search_index` · `recommend` · `embed_retry`)마다 마지막 실행 한 줄이다. `source_count` → `written_count`로 읽은 건수와 쓴 건수를 대조한다.
- `runs[].project_id`가 `null`이면 **모든 프로젝트를 합친 줄**이다(화면에 `전체` 표시). 그 프로젝트의 줄이 아직 없을 때 대신 준다. `embed_retry`는 원래 합계만 남겨서 항상 `null`이고, `hdfs_load` · `daily_report` · `file_trends`는 12/21 전 코드로 돈 기록이면 `null`이다(다음 `sotong_daily`부터 나뉜다).
- `search_matches_docs`는 새 문서가 들어온 뒤 다음 색인(5분)까지 잠깐 `false`일 수 있다.

<br>

---

## 5. 확인 필요

1. ~~**이슈 코멘트 차례**~~ → 결정(12/14 회의): 제3자가 이슈에 머리말 코멘트를 달면 담당자 차례(담당자가 없으면 작성자). 열린 뒤 담당자가 바뀌어도 받는 사람은 그대로 둔다
2. ~~**`thread` · `mr_comments` 데이터**~~ → 결정(12/14): `events`의 `note_created`를 `discussion_id`로 모으고 본문은 `data.body`(2000자까지)를 쓴다. 칸 추가 없음(ERD 확인 필요 8)
3. ~~**일정 권한**~~ → 결정(12/14): 보기·추가는 누구나, 수정·삭제는 등록한 사람만. 팀이 커지면 남의 일정을 실수로 지울 수 있어서. 응답에 `can_edit`
4. ~~**`go_text` · `todo_text`를 서버가 줄지**~~ → 결정(12/15): 서버는 계속 준다(2장 표 문구). 화면은 이 값을 쓰거나 `kind`로 같은 문구를 직접 만들어도 된다. 문구를 바꾸면 2장 표와 `backend/items/presenters.py` `_GO_TODO`를 같이 고친다
5. **프로젝트를 고르는 방법 (v0.4)**: 헤더(`X-Project-Id`)로 정했다. 주소에 넣는 방법(`/app/p/{id}/…`)은 링크를 공유할 때 좋지만 화면 라우터와 모든 링크를 바꿔야 해서 뺐다. 링크 공유가 필요해지면 다시 본다 — 성현(화면)

<br>

---

## 6. 변경 이력

| 날짜 | 바뀐 것 | 누가 | 관련 MR |
|---|---|---|---|
| 12/4 | 초안. 화면 설계서 API 목록을 바탕으로 엔드포인트 17개, 공통 객체, 에러 형식 정리. 나의 현황을 받은 것 / 보낸 것으로 반영 | 은아 | |
| 12/8 | 리뷰 처리자를 MR 작성자(요청 보낸 쪽)로 바꿈. 4.1 리뷰 뒤집기 삭제, `actor` 설명 수정 (ERD 확인 필요 3번) | 은아 | |
| 12/10 | 4.1 · 4.4 · 4.5 구현(#11). 정한 것: 버튼을 눌러 발행까지 끝난 사람은 Flink가 반영할 때까지 `available_actions`가 빈 배열(다시 누르면 403 "이미 눌렀어요"), 받은 것에서 내가 이미 [확인함]한 항목은 뺌, `recently_closed[].resolution.by`는 공통 Member 형식 전체, 시각은 초 단위까지. `recipients[].dismissed` 추가 | 은아 | |
| 12/14 | **v0.2 협업 컨벤션 반영**: `kind` 7가지, `recipients[].reason` 새 값, `target`에 `issue_iid`·`url` 추가·`commit_sha` 삭제, `available_actions`는 받는 사람만 `dismiss`, 받은 것/보낸 것 기준(내 MR의 머지 대기는 받은 것에만), 상세 `detail`은 `history`만, 버튼 `dismiss`만(502 삭제), 대기 시간 7칸. 마이그레이션 items 0003 · members 0004 | 성현 | |
| 12/14 | **v0.3 회의 결론 반영** (시나리오 v1.0, 화면 목업 v3): kind 5개(`issue_comment` 추가)와 `group` 4묶음, 머지 대기는 리뷰어 받은 것 · 작성자 보낸 것. [관련 없어요] API·`available_actions`·`acknowledged` 삭제, `go_text`·`todo_text` 추가. 팀 현황을 팀원별로 바꾸고 `member_id` 필터(팀원 이름 칩). `/api/schedules` 추가. `/api/progress/daily`·`metrics`(오탐률) 삭제. 상세에 `turn`·`close_conditions`·`thread`·`mr_comments`. 코멘트는 답글로만 닫히고 MR이 머지 없이 닫히면 MR 항목 전부 닫힘(`mr_closed`). 에이전트 대신 MR 메시지 작성(확장). 대기 시간 4칸, 규칙 설정은 확장 | 은아 | #21 |
| 12/14 | 확인 필요 3번 결정: 일정은 팀 전체가 같이 보고, 수정·삭제는 등록한 사람만(403 `forbidden`). 일정에 `can_edit` 추가. 403 에러 코드를 `forbidden` 하나로 | 은아 | #23 |
| 12/15 | **백엔드 구현 반영 (#23)**: 4.0~4.4 · 4.6 · 4.7 구현. 코멘트 항목 `summary`·`mr_comments.text`는 머리말을 뗌, `thread.body`는 정규화 `body`(2000자)·`position`은 `{file, line}`(파일 전체 코멘트는 `line` null). 4.3 토큰 없거나 GitLab 실패 시 빈 목록. 확인 필요 4번 결정(서버가 계속 주고 화면이 만들어도 됨) | 은아 | #23 |
| 12/15 | 연결 상태 `last_event_at`을 `events`에서 계산(성현 #26). 머리말 떼기를 정규화와 같은 규칙으로: 앞의 굵게·인용 표시(`**`·`__`·`>`)도 건너뛰고 닫는 `**`까지 뗀다 | 은아 | #28 |
| 12/15 | 4.5 MR 메시지 작성: `sources[].ref`(문자열)를 ERD에 맞춰 `refs`(배열)로. 만드는 날을 12/18로 | 은아 | |
| 12/15 | 4.5: 마지막 초안 읽기 `GET /api/mr-writer/drafts?branch=` 추가(`stale` 포함, 없으면 404). 템플릿 경로를 `MR.md`로. `body` 맨 아래에 서버가 "🤖 소통 비서 AI로 생성됨" 한 줄을 붙임. `settings/mr-writer`는 나중(12/18엔 고정값) | 은아 | |
| 12/17 | **4.5 MR 메시지 작성 구현 (#29)**: 브랜치·push 목록 규칙(develop 머지로 실려 온 커밋·`Merge` 커밋 빼기, 머지된 MR 브랜치 빼기), 근거 검사, 본문은 서버가 조립, 이슈 템플릿 칸 나눠 보내기. 에러 `ai_unavailable`(503)·`ai_error`(502) 추가. 꼬리말을 "소통 비서 AI로 생성됨"으로(🤖 뺌) | 은아 | #29 |
| 12/17 | 4.7 `GET · PUT /api/settings/mr-writer` 구현: `send_code_diff`만 바꿀 수 있고 나머지는 읽기만. 켜면 GitLab compare diff를 걸러서(비밀 파일 빼기, 값 가리기, 길이 제한) 보낸다. 초안 응답에 `sent_diff` 추가 | 은아 | #29 |
| 12/18 | **심화 F1312 · F1314**: `/api/stats/compare`(이번 N일 vs 그 전 N일, 날짜별 원본 건수 대조) · `/api/search/suggest`(ES completion 자동완성). 색인 매핑 판 `_meta.version` 2, 판이 오르면 한 번 전체 다시 색인 | 성현 | |
| 12/18 | **4.8 검색·추천·집계·파이프라인 상태 추가** (SSAFY 명세 F1304~F1307·F1311): `/api/search` · `/api/items/{id}/similar` · `/api/stats/daily` · `/api/stats/files` · `/api/pipeline/status`. 에러 `search_unavailable`(503) 추가. openapi.json에도 들어가게 뷰에 `@extend_schema` | 성현 | |
| 12/18 | 연결 상태 `last_event_at`에서 백필 행(`data.via = 'backfill'`)을 뺀다. MR 메시지 작성은 MR·이슈의 가장 최근 한 건을 `occurred_at`, 같으면 `received_at` 순으로 고른다(백필 "지금 모습" 이벤트 포함) | 은아 | #29 |
| 12/18 | **4.5 MR 메시지 작성을 종합해서 쓰게 (#32)**: AI가 커밋 본문·diff·이슈를 종합해 요약 + 묶음(세부) + 리뷰 부탁으로 쓴다. [다시 만들기]는 이전 초안과 그 뒤 커밋을 같이 보낸다. `sources`를 `{section, text, refs: {종류: [...]}}`로(옛 초안은 읽을 때 바꿈). 이슈 본문이 없으면 이슈를 근거로 못 씀. 4.7 `send_code_diff` 기본 켜짐, `send_previous_draft` 추가, diff 길이 제한 4,000·30,000자. 검색이 찾은 비슷한 지난 MR을 근거로(`refs.mr`, 검색 모듈이 생기면 동작) | 은아 | #32 |
| 12/18 | 4.1·4.6 닫힘 문구·닫히는 조건에 `asker_resolved`(질문한 사람의 "해결했어요", 판정규칙 v2.2, 성현 #34) | 은아 | #32 |
| 12/18 | 4.5 응답에 `past_mrs`(검색이 찾은 비슷한 지난 MR) 추가 | 은아 | #32 |
| 12/18 | 연결 상태 `ai`를 채움: `{provider, model, ok, tokens_this_week}`(GMS 키가 있을 때). `uses_this_week`(횟수) 대신 지난 7일 토큰 | 은아 | #32 |
| 12/19 | **v0.4 프로젝트 여러 개 연결**(ADR-002): 공통 규칙에 `X-Project-Id`와 API별 범위(프로젝트 기준 · 항목이 정함 · 전체 공통), 에러 `no_project`. `GET /api/projects` 추가. Item에 `project_id`. 일정·팀원 설정·연결 상태는 고른 프로젝트 기준, 팀원 PUT에서 빠진 행은 그 프로젝트에서만 뺌. 대기 시간·알림·MR 메시지 작성 설정·파이프라인 상태는 공통 | 은아 | |
| 12/19 | 역할도 프로젝트별(ERD 확인 필요 9): Member `roles`는 요청 프로젝트 기준, 팀원 PUT의 `roles`는 그 프로젝트에만 적용 | 은아 | |
| 12/19 | 자동완성도 고른 프로젝트 것만(색인 매핑 판 3, 판이 오르면 색인을 지우고 다시 만듦). 검색은 단어가 제목·본문·키워드에 나뉘어 있어도 찾음(`cross_fields`) | 성현 | |
| 12/21 | **12/20~21 피드백 반영**: Item에 `opened_at`(화면 정렬용). 상세 스레드는 고친 코멘트의 마지막 수정본. 닫힘 문구에 `prefix_removed`, 최근 닫힘은 보는 사람 입장으로("은아님이 나를 담당자에서 뺐어요"). `similar`는 여는 순간 키워드 추천을 먼저 주고 임베딩 순위를 뒤에(추천 계산은 1시간 → 5분). `pipeline/status`를 고른 프로젝트 기준으로, `runs[].project_id` 추가 | 성현(코드) · 은아(문서) | #40 |
| 12/21 | 서비스 이름을 소통 비서 → **FlowLab**으로. MR 초안 `body` 꼬리말이 "FlowLab AI로 생성됨"으로 바뀜(예전 꼬리말이 붙은 초안도 그대로 읽음) | 은아 | |
| 12/21 | 4.5 [임시저장] `PATCH /api/mr-writer/drafts` 추가(고친 제목·본문으로 마지막 초안을 바꿈, LLM 안 부름). 초안 응답에 `open_mr`(이 브랜치로 열린 MR, 있으면 화면이 그 MR 수정 화면을 염). 4.8 `similar` 순서를 연관 높은 순(둘 다 찾은 것 → 키워드만 → 임베딩만)으로, 화면은 3개만 먼저 | 은아 | #41 |
| 12/21 | 4.5 관련 이슈를 사람이 고르게: `GET /api/mr-writer/issues` 추가, 초안 요청에 `issue_iid`, 응답에 `suggested_issue`(AI 추천). `mr_drafts.suggested_issue` 칸 추가 | 은아 | #41 |
| 12/22 | 4.5 `issue_iid`가 `null`이면 [선택 안 함]: 이슈 없이 만든다(칸이 없으면 예전처럼 브랜치 이름의 이슈) | 은아 | #41 |
| 12/22 | 4.6 `close_conditions`: 담당자·리뷰어에서 빠짐, 승인 취소, 머리말 삭제로 닫힌 항목에 그 이유를 충족된 줄로 더함 | 은아 | #41 |
| 12/22 | **4.5 MR 메시지를 지금 쌓인 커밋 기준으로 (#43)**: 작업 내용은 쌓인 push의 커밋에서만(이슈·이전 초안·지난 MR은 이유·표현 참고만, 작업 묶음은 커밋·파일 근거 필수, 지난 MR은 리뷰 포인트에서만). diff는 그 커밋이 바꾼 파일만, 파일마다 고르게 잘라 보냄. AI가 빠뜨린 커밋은 `그 밖의 변경`으로 붙임. 묶음 1~7개, 세부 0~3개 | 은아 | #43 |
| 12/22 | 4.4 일정에 `end_time`(끝나는 시간, `time`보다 뒤). 화면은 "일정 상세" 창에서 시작~끝 시간을 받는다 | 성현 | |
| 12/22 | 4.7 `settings/notifications`를 **프로젝트별로**(고른 프로젝트 기준, 1장 범위 표 이동). 알림 서비스도 항목 프로젝트의 설정을 씀 | 은아 | |
| 12/22 | 4.4 일정에 `end_date`(여러 날 일정). `GET ?month=`는 그 달에 하루라도 걸친 일정을 줌. 여러 날 일정의 `end_time`은 마지막 날 시간이라 `time`보다 일러도 됨 | 은아 | #41 |
| 12/23 | 최종 정리: 머리말의 구현 상태를 한 줄로. 3장 4.8 API의 범위를 기능정의서와 맞춰 확장(SSAFY 명세 번호)으로. 4.3 토큰을 프로젝트별로, 4.5 이슈 기준 "설정은 나중" 문장과 4.7 diff 길이(#43 기준)를 지금 코드대로, 옛 버전 참조(시나리오 v1.0, Kafka v1.4) 정리. 형식 변화 없음 | 은아 | |
