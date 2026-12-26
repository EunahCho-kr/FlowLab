# Kafka 메시지 명세서

> Dec 22, 2026 / v1.6 / 작성: 성현 · 은아 (v1.5 + 코멘트에 MR Draft 여부)

토픽은 4개다. 성현 영역과 은아 영역은 `gaps.events`(정체 생김·해결)에서 만난다. 12/14 v1.4부터 대시보드 버튼이 없어서 은아가 `events.collab`에 보내는 메시지는 없다. 은아는 6장(item_key)과 7장만 보면 된다.

**12/14 v1.3**: 협업 컨벤션(`docs/협업_컨벤션_시나리오.md`)에 맞춰 판정 모델을 바꿨다. 항목은 "GitLab에서 누가 누구에게 요청했나" 7가지(7장 표), 전달·확인 분리와 변경 (추측)은 없앴다.

**12/14 v1.4**: 회의 결론(시나리오 v1.0, 화면 목업 v3). MVP 항목은 `review`·`comment`·`merge`·`issue` + 새 `issue_comment`. `mm`·`unassigned`·`change`는 확장이라 꺼 둔다. [관련 없어요] 버튼(`item_action`)을 없앴다. `merge`는 Approve한 리뷰어만 받는 사람이다.

**12/21 v1.5**: 고친 코멘트를 `note_updated`로 따로 보낸다(판정규칙 v2.4). 이슈 담당자를 연달아 바꿔도 버려지지 않게 `issue_changed` 키를 고쳤다. 필드를 더하기만 해서 `schema_version`은 그대로 1이다.

**12/22 v1.6**: MR 코멘트(`note_created`·`note_updated`)에 `mr_draft`를 싣는다. Draft MR에 단 머리말 코멘트와 Draft 동안의 리뷰어 지정은 항목을 열지 않는다(판정규칙 v2.5). 이것도 필드를 더하기만 했다.

**목차**

1. [토픽 목록](#1-토픽-목록)
2. [공통 규칙](#2-공통-규칙)
3. [raw 토픽](#3-raw-토픽)
4. [events.collab 공통 스키마](#4-eventscollab-공통-스키마)
5. [dedup_key 규칙](#5-dedup_key-규칙)
6. [item_key와 Flink 슬롯](#6-item_key와-flink-슬롯)
7. [gaps.events (성현 → 은아)](#7-gapsevents-성현--은아)
8. [항목 상태는 Flink만 쓴다](#8-항목-상태는-flink만-쓴다)
9. [실행 환경과 변경 규칙](#9-실행-환경과-변경-규칙)
10. [변경 이력](#10-변경-이력)

<br>

---

## 1. 토픽 목록

원본은 raw 토픽에 그대로 두고, 판정은 공통 스키마로 바꾼 `events.collab`만 본다. raw를 남겨두면 정규화 로직을 고쳐도 처음부터 다시 돌릴 수 있다.

| 토픽 | 쓰는 쪽 | 읽는 쪽 | 키 | 내용 |
|---|---|---|---|---|
| `raw.gitlab` | 성현(수신) | 성현(정규화) | GitLab 프로젝트 ID | GitLab 웹훅 원본 + 수신 정보 |
| `raw.mattermost` | 성현(수신) | 성현(정규화) | MM 채널 ID | MM Outgoing 웹훅 원본(토큰 제거) + 수신 정보 |
| `events.collab` | 성현(정규화) | 성현(Flink) | GitLab 프로젝트 ID | 공통 스키마로 바꾼 모든 이벤트 (v1.3까지는 은아 백엔드의 버튼 이벤트도 썼다) |
| `gaps.events` | 성현(Flink) | **은아(알림 서비스)** | 없음 (파티션 1개) | 정체 생김 · 알림이 나갔던 항목의 해결 |

- 파티션은 3개, `gaps.events`만 1개. 복제는 1(브로커 하나)
- `gaps.events`가 1개인 이유: 메시지가 적고, 같은 항목의 정체 생김 → 닫힘 순서가 지켜져야 한다. PyFlink Kafka 싱크는 메시지 안의 필드를 키로 뽑는 기능이 없어서, 키 대신 파티션 하나로 순서를 보장한다
- 보관은 전부 7일. 리플레이와 재처리에 충분하다
- 컨슈머 그룹: `cg-normalizer`, `cg-detector`(Flink), `cg-notifier`(은아)
- 같은 키는 같은 파티션으로 가서 프로젝트 단위 순서가 지켜진다

<br>

---

## 2. 공통 규칙

모든 토픽에 같은 규칙을 적용한다.

- **형식**: UTF-8 JSON. 필드 이름은 snake_case
- **시각**: ISO 8601 UTC, `Z`로 끝남. 예: `2026-12-05T05:02:00Z`
- **빈 값**: 필드를 빼지 않고 `null`로 둔다. 받는 쪽이 필드 존재 여부를 신경 쓰지 않게 하려는 것이다
- **버전**: 모든 메시지에 `schema_version`(정수). 필드 추가는 버전을 안 올리고, 삭제·이름 변경·타입 변경은 버전을 올린다
- **전달 보장**: 최소 한 번(at-least-once). 같은 메시지가 두 번 올 수 있다는 걸 전제로 한다. 그래서 받는 쪽은 중복을 스스로 걸러야 한다(5장, 7장)
- **비밀 값**: 웹훅 토큰은 수신 단계에서 검증만 하고 Kafka에 넣지 않는다
- **Kafka 메시지 시각 = `occurred_at`**: 정규화가 `events.collab`에 쓸 때 Kafka 레코드 timestamp를 `occurred_at`(밀리초)으로 넣는다. Flink는 이 시각으로 워터마크를 만든다. PyFlink는 `from_source()`에 넘긴 Python timestamp assigner를 조용히 무시해서(12/4 PoC에서 확인), 판정 시각을 Kafka 레코드에 실어 보내야 파티션별 워터마크가 제대로 돈다

<br>

---

## 3. raw 토픽

수신 서비스는 웹훅을 해석하지 않고 봉투에 담아 넣기만 한다. 그래야 웹훅에 빨리 응답할 수 있다.

```json
{
  "schema_version": 1,
  "source": "gitlab",
  "source_event": "Push Hook",
  "delivery_id": "5f3c…",
  "received_at": "2026-12-05T05:02:03Z",
  "payload": { "object_kind": "push", "...": "웹훅 본문 그대로" }
}
```

| 필드 | 값 |
|---|---|
| `source` | `gitlab` 또는 `mattermost` |
| `source_event` | GitLab은 `X-Gitlab-Event` 헤더 값(Push Hook, Merge Request Hook, Note Hook, Issue Hook). MM은 `outgoing` |
| `delivery_id` | GitLab 웹훅 헤더의 이벤트 UUID, 없으면 `null`. MM은 `post_id` |
| `received_at` | 수신 서비스가 받은 시각 |
| `payload` | 웹훅 본문. MM은 폼 데이터를 JSON으로 바꾼 뒤 `token`을 지운다 |

Kafka가 죽어 있으면 수신 서비스는 같은 봉투를 로컬 파일에 쌓아두고, 살아나면 순서대로 다시 보낸다.

**프로젝트 여러 개 (12/19 구현 #38, 파이프라인은 은아 담당 → [파이프라인 설계](파이프라인_프로젝트여러개_설계.md), [ADR-002](ADR.md#adr-002-프로젝트-여러-개를-연결하고-화면에서-고른다))**: 토큰 검증을 `.env` 값 하나 대신 DB `projects` 행으로 한다. GitLab은 본문 `project.id`로 행을 찾아 `X-Gitlab-Token`의 SHA-256을 `gitlab_webhook_secret_hash`와, MM은 `channel_id`로 행을 찾아 `token`의 SHA-256을 `mm_outgoing_token_hash`와 비교한다. 행이 없거나 `is_active = false`면 401. 행의 해시가 비었으면 `.env` 값과 비교한다(처음 프로젝트 호환). 봉투 형식은 그대로다.

<br>

---

## 4. events.collab 공통 스키마

GitLab이든 MM이든, Flink는 이 형식 하나만 본다. push 하나에 커밋이 여러 개면 `push` 이벤트 하나와 `commit` 이벤트 여러 개로 나눠서 보낸다.

```json
{
  "schema_version": 1,
  "event_id": "b8e1c2d4-…",
  "dedup_key": "gitlab:commit:a1b2c3d",
  "source": "gitlab",
  "event_type": "commit",
  "project_id": 1234,
  "occurred_at": "2026-12-05T05:02:03Z",
  "received_at": "2026-12-05T05:02:03Z",
  "actor": { "member_id": 2, "gitlab_username": "dmsdk702", "mm_username": null },
  "refs": { "commit_sha": "a1b2c3d", "branch": "feature/12-gap-api", "mr_iid": null, "note_id": null, "issue_iid": null, "post_id": null, "item_id": null },
  "data": {
    "message": "응답 필드 정리",
    "files": { "added": [], "modified": ["docs/openapi.json"], "removed": [] }
  }
}
```

| 필드 | 뜻 |
|---|---|
| `event_id` | 정규화가 만드는 UUID(`dedup_key`로 만든 uuid5). 메시지 하나를 가리킨다 |
| `dedup_key` | 같은 사건이면 항상 같은 값. 5장 규칙 |
| `source` | `gitlab` · `mattermost` (`app`은 v1.3까지의 버튼 이벤트, 지금은 안 씀) |
| `occurred_at` | **판정에 쓰는 시각**. push·commit은 push를 받은 시각(커밋 작성 시각은 오래됐을 수 있어서), `mr_approved`·`mr_unapproved`도 받은 시각(승인은 MR의 `updated_at`을 안 바꿔서, 12/15 실데이터로 확인), 담당자를 연달아 바꾼 `issue_changed`도 받은 시각(5장), `note_updated`는 고친 시각(`updated_at`), 나머지는 웹훅에 들어 있는 시각. 리플레이에서는 시나리오 시각 |
| `received_at` | 우리가 받은 시각. 감지 지연 측정에 쓴다 |
| `actor.member_id` | 팀원 표에서 찾은 ID. 없으면 `null` = 팀원 아님(봇) |
| `refs` | 이 이벤트가 가리키는 대상. 해당 없는 칸은 `null` |
| `data` | `event_type`마다 다른 내용(아래 표) |

| event_type | 만드는 곳 | data |
|---|---|---|
| `push` | Push Hook | `branch`, `before_sha`, `after_sha`, `commit_shas[]`, `contains_item_ids[]` |
| `commit` | Push Hook의 커밋마다 | `message`, `files { added[], modified[], removed[] }`, `spec_diff` |
| `mr_opened` · `mr_updated` · `mr_approved` · `mr_unapproved` · `mr_merged` · `mr_closed` | MR Hook | **모두 MR의 지금 모습을 통째로 싣는다** (12/14): `iid`, `url`, `title`, `source_branch`, `target_branch`, `state`, `draft`, `author_member_id`, `reviewers[]`(member_id), `approved_by[]`(리뷰어 중 `state = approved`인 사람) |
| `note_created` | Note Hook | `noteable_type`(MergeRequest · Issue · Commit), `noteable_iid`, `body_preview`(200자), `discussion_id`(같은 스레드면 같은 값), `note_type`(`null` = 스레드 시작 · `DiscussionNote` = 답글 · `DiffNote` = 코드 줄 코멘트), `system`(GitLab 자동 메모 여부), `prefix`(`required`·`question`·`suggestion`·`null`, 본문이 `[필수]`·`[질문]`·`[제안]`으로 시작하면. 앞의 공백·굵게·인용 표시(`**`·`__`·`>`)는 건너뛰고, 새 편집기가 이스케이프한 `\[질문\]`도 인식한다. `body_preview`·`body`도 이스케이프를 되돌려 싣는다), `resolved_mark`(본문에 "해결했어요"), `mr_author_member_id`(MR 코멘트만), `mr_draft`(MR 코멘트만, 웹훅에 실린 MR이 Draft인지. 정보가 없으면 `null`. v1.6, 판정규칙 v2.5), `issue_author_member_id`·`issue_assignees[]`·`issue_state`·`issue_title`·`issue_url`(이슈 코멘트만, 12/14 v1.4. `issue_comment`의 차례 판정용. MR 코멘트는 `null`·`[]`), `body`(본문 2000자까지, 상세 화면 코멘트 스레드용), `position`(코드 줄에 단 코멘트(`DiffNote`)만 `{file, line}`. 새 줄은 `new_path`·`new_line`, 지운 줄은 `old_path`·`old_line`. 그 밖은 `null`). MR 코멘트는 `refs.branch`에 MR의 소스 브랜치가 들어간다 |
| `note_updated` | Note Hook (코멘트를 고쳤을 때, v1.5) | `note_created`와 같은 칸 + `note_id`. 고친 뒤의 본문·머리말이 들어간다. 웹훅의 `action`이 `update`이거나, `action`이 없으면 `updated_at`이 `created_at`보다 2초 이상 늦을 때 수정으로 본다. 이때 `note_created`도 같이 보내는데, 이미 받은 코멘트면 키가 같아 버려지고 처음 보는 코멘트면 이걸로 채워진다 |
| `issue_changed` | Issue Hook | `iid`, `action`, `state`, `milestone_id`, `title`, `url`, `author_member_id`, `assignees[]`(member_id) |
| `mm_message` | MM Outgoing | `channel_id`, `text`, `mentions[]`, `mr_iids[]`, `issue_iids[]`(본문의 `!7`, `#12`, MR 링크에서 추출). `project_id`는 `channel_id`로 `projects.mm_channel_id`를 찾아 넣는다(12/19, #38). 못 찾으면 버린다 |
| `item_action` | ~~은아 백엔드~~ | **v1.4에서 안 씀** (버튼 삭제). 리플레이 데이터에 남아 있으면 Flink가 무시한다 |
| `tick` | 정규화 (60초마다, 프로젝트마다 1개) | `{}`. 아래 하트비트 참고. "프로젝트마다" = `projects`의 활성 행마다(12/19, #38) |

`push.data.contains_item_ids[]`·`commit.data.spec_diff`는 12/14부터 판정에 안 쓴다 (받아감·변경 (추측) 삭제). 칸은 남아 있고 빈 값이다.

**push·commit은 MVP 판정에 안 쓰지만 계속 받아서 `events`에 쌓는다.** 확장의 MR 메시지 작성이 이걸 브랜치별로 모아 "쌓인 push" 목록과 AI 초안의 근거로 쓴다(ERD "MR 메시지 작성 데이터"). 그래서 아래를 지킨다.
- `push`의 `actor` = push한 사람, `refs.branch` = 브랜치. "내 브랜치"는 이 둘로 찾는다
- `commit`의 `actor` = 커밋 작성자(이메일로 찾고, 없으면 push한 사람), `refs.branch` = push된 브랜치
- 브랜치 삭제 push(`after_sha`가 0)는 보내지 않는다

**하트비트(`tick`)**: 이벤트 시간 타이머는 새 이벤트가 들어와 워터마크가 앞으로 가야 울린다. 팀이 24시간 동안 아무것도 안 하면 이벤트가 없어서 "24시간 동안 반응 없음"이 판정되지 않는다. 그래서 정규화가 60초마다 프로젝트마다 `tick` 하나를 `occurred_at` = 현재 시각으로 넣는다. `actor`·`refs`는 전부 `null`이고 `project_id`를 키로 보내서 그 프로젝트의 다른 이벤트와 같은 파티션에 들어간다. Flink는 소스에서 파티션을 합친 뒤 워터마크를 만들어서, 파티션 하나에만 tick이 들어와도 전체 시간이 흐른다(PyFlink idleness 설정이 timestamp assigner를 떨어뜨리는 문제가 있어서 이 방식을 씀). Flink는 `tick`으로 워터마크만 밀고 항목은 만들지 않는다. 리플레이 시연 데이터 끝에도 `tick`을 넣는다. 12/4 PoC에서 샘플을 한꺼번에 넣었을 때 마지막 타이머가 안 울린 걸로 확인했다.

<br>

---

## 5. dedup_key 규칙

같은 사건은 몇 번을 받아도 같은 `dedup_key`가 나오게 만든다. 웹훅 재전송, 리플레이, 백필, 10분마다 도는 주기 수집(Airflow `sotong_collect`)이 모두 이 키로 걸러진다.

| event_type | dedup_key |
|---|---|
| `push` | `gitlab:push:{project_id}:{branch}:{after_sha}` |
| `commit` | `gitlab:commit:{sha}` |
| `mr_*` | `gitlab:mr:{iid}:{action}:{updated_at}` |
| `note_created` | `gitlab:note:{note_id}` |
| `note_updated` | `gitlab:note:{note_id}:edit:{updated_at}` (고칠 때마다 하나) |
| `issue_changed` | `gitlab:issue:{iid}:{action}:{updated_at}`. 아래 두 경우는 뒤에 `:{지문}`을 붙인다 |
| `mm_message` | `mm:post:{post_id}` |
| `item_action` | `app:action:{action_id}` (v1.4부터 안 씀) |
| `tick` | `tick:{project_id}:{occurred_at}` |

- `commit`은 커밋 SHA만으로 키를 만든다. 같은 커밋이 develop 머지로 다시 들어와도 한 번만 처리된다
- **지문** = 상태·담당자(MR은 리뷰어·승인 등)로 만든 짧은 해시. ① GitLab은 이슈 담당자를 연달아 바꾸면 두 번째부터 `updated_at`을 안 올린다. 그대로면 앞 웹훅과 키가 같아 버려지므로, `changes`에 `updated_at`이 없는 `update`에는 지문을 붙이고 `occurred_at`은 받은 시각으로 한다(12/21). ② 백필·주기 수집이 만든 "지금 모습"(`action` = `sync`)도 MR·이슈 모두 지문을 붙인다
- 걸러내는 곳은 두 군데다. Flink가 `dedup_key`별 상태를 7일 동안 들고 있다가 두 번째부터 버리고, DB `events` 테이블에도 `dedup_key` 유일 제약을 건다
- 정규화는 상태를 안 들고 있다. 그래서 죽었다 살아나도 그냥 다시 돌면 된다

<br>

---

## 6. item_key와 Flink 슬롯

12/14 v1.4부터 대시보드에 항목을 닫는 버튼이 없다. 항목을 닫는 건 GitLab에서 컨벤션대로 한 행동(Approve, "해결했어요" 답글, 이슈 닫기, 머지)뿐이라 은아 백엔드가 `events.collab`에 보내는 `item_action`은 없다. (v1.3의 `dismiss` 액션과 `item_actions` 테이블은 안 쓴다.)

`items.item_key`는 아래 형식이고 UNIQUE다. Flink는 이 값으로 항목을 들고 있는 슬롯을 찾는다.

| kind | item_key | Flink 슬롯 | MVP |
|---|---|---|---|
| `review` | `review:{project_id}:{mr_iid}:{리뷰어 member_id}` | `mr:{project_id}:{mr_iid}` | ✅ |
| `comment` | `comment:{project_id}:{mr_iid}:{discussion_id}` | 〃 | ✅ |
| `merge` | `merge:{project_id}:{mr_iid}` | 〃 | ✅ |
| `issue` | `issue:{project_id}:{issue_iid}` | `is:{project_id}:{issue_iid}` | ✅ |
| `issue_comment` | `issue_comment:{project_id}:{issue_iid}:{discussion_id}` | 〃 | ✅ (v1.4 새로) |
| `mm` | `mm:{project_id}:{post_id}:mr{mr_iid}` 또는 `…:is{issue_iid}` | MR이면 `mr:…`, 이슈면 `is:…` | 확장 |
| `unassigned` | `unassigned:{project_id}:{issue_iid}` | `is:{project_id}:{issue_iid}` | 확장 |
| `change` | `change:{project_id}:{mr_iid}:{rule_id}` | `br:{project_id}:{소스 브랜치}` | 확장 |

항목 상태(`status`)는 백엔드가 바꾸지 않는다. Flink만 쓴다(8장).

<br>

---

## 7. gaps.events (성현 → 은아)

Flink가 보내는 메시지는 두 종류다. 누구를 멘션하고 누구를 cc할지는 Flink가 계산해서 넣어주므로, 알림 서비스는 판정 규칙을 몰라도 된다.

| `type` | 언제 | `notify` |
|---|---|---|
| `gap_opened` | 기준 시간까지 안 닫힘. 항목당 한 번 | 아직 반응 안 한 받는 사람 (빠진 사람 제외) |
| `gap_closed` | `gap_opened`를 보낸 항목이 닫힘 | `[]` |

마감 전에 닫힌 항목은 아무것도 안 보낸다. `cc`는 요청한 사람(`actor`)이고, 그 사람이 `notify`에 있으면 비운다.

**MVP 항목 5가지** (판정 규칙 v2.5와 같다. 화면에서는 `comment`·`issue_comment`가 함께 "코멘트" 묶음)

| `kind` | 열림 | 받는 사람(`reason`) | 닫힘 | 기본 대기 |
|---|---|---|---|---|
| `review` | 리뷰어 지정 (Ready일 때, v2.5) | 리뷰어(`reviewer`) | 그 리뷰어 Approve · MR 머지 · 리뷰어에서 빠짐·MR 닫힘(`dismissed`) | 24시간 |
| `comment` | 작성자 아닌 사람의 MR `[필수]`·`[질문]`·`[제안]` 코멘트(Draft MR에 단 것은 빼고, v2.5). `subtype` = `required`·`question`·`suggestion` | MR 작성자(`author`) | 같은 스레드에 작성자 또는 코멘트 단 사람(v2.2)이 "해결했어요" 답글. **Approve·머지로는 안 닫힘**. MR이 머지 없이 닫히거나 머리말을 지우면(v2.4) `dismissed` | 24시간 |
| `merge` | MR이 Ready(Draft 아님) + Approve | Approve한 리뷰어(`reviewer`). 작성자는 `actor`(cc) | 머지 (누가 해도). MR 닫힘·승인 취소·Draft 되돌림은 `dismissed` | 24시간 |
| `issue` | 담당자 지정 (작성자 본인 제외) | 담당자(`assignee`) | 이슈 닫힘 | 72시간 |
| `issue_comment` | 이슈의 `[필수]`·`[질문]`·`[제안]` 코멘트. `subtype`은 `comment`와 같음 | 코멘트 단 사람이 아닌 쪽: 작성자가 달면 담당자(`assignee`), 담당자가 달면 작성자(`author`), 제3자가 달면 담당자(없으면 작성자) | 같은 스레드에 받는 사람 또는 코멘트 단 사람(v2.2)이 "해결했어요" 답글 (이슈가 닫혀도 남음). 머리말을 지우면(v2.4) `dismissed` | 24시간 (`comment_wait_minutes`) |

**확장 항목 3가지** (v1.3 판정 그대로, MVP에서는 만들지 않는다)

| `kind` | 열림 | 받는 사람(`reason`) | 닫힘 | 기본 대기 |
|---|---|---|---|---|
| `mm` | MM 글에 `@멘션` + 이슈/MR 번호 | 멘션된 사람(`mentioned`) | 그 사람이 그 MR에 코멘트·Approve / 그 이슈에 코멘트 | 24시간 |
| `unassigned` | 담당자 없는 열린 이슈 | 팀 전체(`team`) | 담당자 지정 · 이슈 닫힘 | 48시간 |
| `change` | Ready MR이 규칙 파일을 바꿨는데 그 규칙 역할의 사람(작성자 제외)이 리뷰어에 없음. `subtype` = 규칙 subtype | MR 작성자(`author`) | 그 역할의 사람이 리뷰어로 지정 · 머지/닫힘 | 2시간 |

대기 시간은 `detection_settings.{kind}_wait_minutes`로 팀이 바꾼다.

```json
{
  "schema_version": 1,
  "message_id": "gap_opened:review:1234:7:1",
  "type": "gap_opened",
  "occurred_at": "2026-12-16T00:00:00Z",
  "item": {
    "id": 172,
    "item_key": "review:1234:7:1",
    "kind": "review",
    "subtype": "request",
    "title": "MR !7 로그인 화면",
    "summary": [],
    "target": { "mr_iid": 7, "issue_iid": 12, "branch": "12-login", "url": "https://lab.ssafy.com/…/merge_requests/7" },
    "changed_at": "2026-12-15T00:00:00Z",
    "dashboard_path": "/items/172"
  },
  "notify": [{ "member_id": 1, "name": "성현", "mm_username": "tjdgus1947" }],
  "cc": [{ "member_id": 2, "name": "은아", "mm_username": "dmsdk702" }],
  "closed": null
}
```

- `target.issue_iid`: 이슈 항목은 그 이슈, MR 항목은 브랜치 이름 앞 숫자(`12-로그인-기능`, `feature/12-…` → 12). 없으면 `null`
- `target.url`: GitLab 링크. 알림에 바로 쓴다. MM 항목과 재시작 복구된 항목은 `null`일 수 있다 (그때는 `mr_iid`·`issue_iid`로 만든다)
- `comment`·`issue_comment`는 `summary[0]`에 코멘트 본문(200자)
- `change`는 `summary[0]`에 "DB 변경 파일(…)인데 리뷰어가 없어요. 성현님을 리뷰어로 추가해 주세요", 규칙에 안내 문구가 있으면 `summary[1]`
- `gap_closed`도 같은 형식이고 `message_id`가 `gap_closed:{item_key}`, `closed`가 채워진다

**`item.id`와 `dashboard_path`(`/items/{id}`)는 Flink가 DB에 쓴 뒤 채운다.** DB 없이 돌릴 때(pytest·로컬 리플레이)만 `null`이다.

```json
"closed": { "status": "resolved", "method": "auto", "signal": "mr_approved", "by": { "member_id": 1, "name": "성현", "mm_username": "tjdgus1947" } }
```

| `closed` 필드 | 값 |
|---|---|
| `status` | `resolved` · `dismissed` |
| `method` | `auto` (v1.4부터 `manual` 없음) |
| `signal` | `mr_approved`, `mr_merged`, `mr_closed`, `mr_comment`(멘션된 사람의 MR 코멘트), `issue_comment`, `resolved_reply`("해결했어요"), `asker_resolved`(질문한 사람의 "해결했어요", v2.2), `prefix_removed`(코멘트를 고쳐 머리말을 지움, `dismissed`, v2.4), `reviewer_removed`, `reviewer_added`(change), `assigned`(unassigned), `unassigned`(issue 담당자 전원 빠짐), `issue_closed`, `mr_unapproved`(merge 대기 조건 깨짐, `dismissed`). `mr_closed`는 MR이 머지 없이 닫힘 → 그 MR의 `review`·`comment`·`merge` 전부 `dismissed`. `resolved_reply`는 `comment`·`issue_comment` 둘 다. v1.4에서 `dismiss`·`acknowledge` 삭제 |
| `by` | 닫은 사람 `{ member_id, name, mm_username }`. 모르는 계정이면 `member_id`만 있고 나머지 `null` |

**알림 서비스(은아)가 지킬 것**

- `message_id`는 항목마다 고정값이다(`gap_opened:{item_key}`, `gap_closed:{item_key}`). 보낸 `message_id`를 `sent_notifications`에 저장해두고, 같은 값이 다시 오면 MM에 또 올리지 않는다
- 모르는 `type`·`kind`는 건너뛴다
- 밤 10시~아침 8시에 온 `gap_opened`는 모아두었다가(`held`) 8시에 **요약 1건**으로 보낸다. 그때 아직 열린 항목만 넣고, 받을 사람별 건수로 묶어 멘션한다. 요약에 넣은 알림은 `sent`
- 그 사이 같은 항목의 `gap_closed`가 오거나 항목이 이미 닫혔으면 그 정체 알림은 보내지 않는다(`skipped`)
- 밤사이 온 `gap_closed`는 보내지 않는다(`skipped`)
- `gap_closed`는 그 항목의 `gap_opened` 알림이 실제로 나갔을(`sent`) 때만 올린다
- 알림은 모두 팀 채널 하나에 올린다 (`MM_INCOMING_WEBHOOK_URL`)
- **봇이 올리는 글은 아침 요약까지 모두 맨 앞에 `[FlowLab]`를 붙인다.** 정규화가 이 글을 버린다. 안 붙이면 알림 속 `@멘션`·`!7`을 사람이 요청한 걸로 읽어서 `mm` 항목이 또 생긴다
- 알림 문구는 kind별로 판정 규칙 문서 예시를 따른다. 코멘트 항목은 코멘트 본문(`summary[0]`)을 인용하고 닫는 방법을 한 줄 붙인다

<br>

---

## 8. 항목 상태는 Flink만 쓴다

항목의 `status`와 해결 정보를 바꾸는 건 Flink 하나다. 백엔드와 Flink가 같이 쓰면, 한쪽이 닫는 순간과 타이머가 울리는 순간이 겹칠 때 "해결됐는데 알림이 가는" 일이 생긴다. 쓰는 쪽이 하나면 Flink 안에서 순서대로 처리되니까 이런 일이 없다(그래서 v1.4부터 화면에 항목 버튼도 없다).

| 테이블 | 쓰는 쪽 | 읽는 쪽 |
|---|---|---|
| `events` | Flink | 백엔드(코멘트 스레드, MR 메시지 작성, 연결 상태) |
| `items` · `item_recipients` | Flink | 백엔드 |
| `item_actions` | v1.4부터 안 씀 | — |
| `sent_notifications` | 알림 서비스 | 알림 서비스, 백엔드 |
| 팀원 · 규칙 · 기준값 | 백엔드(설정 API) | Flink, 백엔드 |

테이블은 전부 은아가 Django 마이그레이션으로 만든다. 위 표는 누가 어떤 행을 쓰는지만 정한 것이다(컬럼은 ERD 문서).


**설정 읽기**: Flink와 정규화는 팀원·규칙·기준값 테이블을 시작할 때 읽고, 60초마다 다시 읽는다. 바뀐 기준값은 새로 생기는 항목부터 적용하고, 이미 대기 중인 항목의 타이머는 안 바꾼다. 새로 추가된 칸(`comment_wait_minutes` 등)은 다시 읽을 때 같이 확인해서, 마이그레이션 뒤 잡을 다시 올리지 않아도 60초 안에 쓰기 시작한다.

**재시작 복구**: Flink 잡을 새로 올리면 DB의 대기·정체 항목을 읽어 상태와 타이머를 되돌린다(12/11). 12/14 전 형식 항목은 건너뛴다. 그래서 `items`가 Flink 상태의 기준 데이터 역할도 한다.

<br>

---

## 9. 실행 환경과 변경 규칙

Flink는 2.3이 최신이지만 Kafka 커넥터가 2.2까지만 지원해서 2.2를 쓴다. PyFlink 2.2는 Python 3.13을 지원하지 않아서 프로젝트 전체를 Python 3.12로 맞춘다.

| 항목 | 버전 | 근거 |
|---|---|---|
| Flink / PyFlink | 2.2.x | Kafka 커넥터 호환 범위 |
| flink-connector-kafka | 5.0.0-2.2 | Flink 2.1.x · 2.2.x 호환 |
| Python | 3.12 (백엔드 포함 전체) | PyFlink 2.2 지원 범위 3.9~3.12 |
| Java | 17 | Flink 공식 이미지에 포함 |
| Kafka | 브로커 1대, KRaft 모드 | 로컬·시연용 |

12/2 Django PoC는 Python 3.13에서 돌렸지만, 지금은 백엔드도 `python:3.12-slim` 이미지로 돈다.

**명세 변경 규칙**

- 필드를 추가하는 건 `schema_version`을 안 올리고, 받는 쪽은 모르는 필드를 무시한다
- 삭제·이름 변경·타입 변경은 `schema_version`을 올리고, MR + 상대 승인 + MM 공유
- 6장(item_key)과 7장(은아가 읽는 메시지)은 은아 승인이 있어야 확정

**출처** (2026-12-03 확인)

- [apache-flink — PyPI](https://pypi.org/project/apache-flink/)
- [Apache Flink Downloads (커넥터 호환 버전)](https://flink.apache.org/downloads/)
- [FLINK-39646 — Python 예제를 Flink 2.2로 갱신한 커밋](https://mail-archive.com/commits@flink.apache.org/msg67093.html)

<br>

---

## 10. 변경 이력

| 날짜 | 바뀐 것 | 누가 | 관련 MR |
|---|---|---|---|
| 12/3 | 초안. 토픽 4개, 공통 스키마, dedup_key, 버튼 이벤트, gaps.events, 테이블 소유권 | 성현 | |
| 12/4 | Kafka 메시지 시각 = `occurred_at`, 하트비트 `tick` 추가 (Flink PoC 결과) | 성현 | !1 |
| 12/4 | 해결 signal에 `mr_merged` · `mr_closed` 추가, 종류 표시 이름 변경 반영, `item_actions.published_at`으로 재발행 표시 (ERD v0.1에 맞춤) | 성현 | |
| 12/7 | 버튼 이벤트 `data.item_key` 추가, gaps.events `item.item_key` 추가·`item.id` 임시 null, `message_id`를 item_key 기준으로, gaps.events 파티션 1개 | 성현 | #4 |
| 12/7 | 리뷰 항목 item_key, signal `reviewer_removed`, MR 이벤트 `author_member_id` 추가. 리뷰어는 웹훅 최상위 `reviewers`에서 읽는다 (SSAFY GitLab 실제 payload로 확인) | 성현 | #5 |
| 12/7 | MR 코멘트 `refs.branch` 추가, `closed.by` 형식 통일(`mm_username` 포함), 변경 항목 자동 해결(mr_comment·mr_approved·link_shared) 시작 | 성현 | #6 |
| 12/9 | `note_created`에 `discussion_id`·`note_type`·`system` 추가 (SSAFY GitLab 18.11 실제 답글 payload로 확인) | 성현 | #8 |
| 12/10 | Flink가 DB에 쓰기 시작: `gaps.events`의 `item.id`·`dashboard_path` 채움. 설정을 DB에서 읽음 | 성현 | #12 |
| 12/10 | 알아야 할 사람의 [관련 없어요] 처리 구체화: 전원이 빠지면 `dismissed`, 남은 사람이 모두 확인했으면 `resolved`(`acknowledge`). [확인함]의 "전원"은 빠진 사람 제외 (detector 구현에 맞춤) | 은아 | #12 |
| 12/11 | 재시작 복구(DB의 열린 항목으로 상태 되돌림), 정규화 팀원 표를 DB에서 읽음, `[소통 비서]`로 시작하는 MM 글 버림 | 성현 | #14 #15 |
| 12/11 | **전달·확인 분리**: 상태 `shared` 추가, `item_recipients.delivered_at`. [전달했어요]·[지금 공유하기]는 전달만 하고 닫지 않음. `gap_opened`의 notify는 전달 안 된 사람만. 새 type `confirm_requested`. MM 언급은 글쓴이 기준(받는 사람 = 확인, 바꾼 사람 + @멘션 = 전달) | 성현 | #16 |
| 12/11 | 변경 (추측) 에이전트 메시지 형식 초안: `infer.requests`, `infer_result` (7-1장, 확장) | 성현 | |
| 12/14 | **협업 컨벤션 기준으로 판정 모델 교체 (v1.3)**: 항목 7가지(`review`·`comment`·`mm`·`unassigned`·`issue`·`merge`·`change`), 상태 waiting→gap→resolved/dismissed. 전달·확인 분리(`shared`·`delivered_at`·`confirm_requested`)와 변경 (추측)(`person`·`infer.requests`·`infer_result`) 삭제. 버튼은 `dismiss`만. MR 이벤트에 `state`·`draft`·`approved_by`, `mr_unapproved` 추가. 코멘트 `prefix`·`resolved_mark`, 이슈 `assignees`·`author_member_id`. `item_commits` 안 씀. 대기 시간 `{kind}_wait_minutes` | 성현 | |
| 12/14 | **회의 결론 반영 (v1.4)**: MVP 항목 `review`·`comment`·`merge`·`issue` + 새 `issue_comment`(`issue_comment:{p}:{issue}:{discussion_id}`, `is:` 슬롯). `mm`·`unassigned`·`change`는 확장(끔). `item_action`·`dismiss`·`acknowledge`·`method: manual` 삭제. `merge` 받는 사람은 Approve한 리뷰어만. `comment`는 Approve·머지로 안 닫힘(답글로만). `mr_closed`면 그 MR 항목 전부 `dismissed`. `note_created`에 `issue_author_member_id`·`issue_assignees[]` 추가. push·commit은 판정에 안 쓰지만 MR 메시지 작성(확장)용으로 계속 쌓는다 | 은아 | #21 |
| 12/14 | v1.4 구현: `note_created`에 `body`(2000자)·`position`·`issue_state`·`issue_title`·`issue_url` 추가(정규화). detector는 MVP 5종만 만든다(`DETECT_KINDS`) | 성현 | |
| 12/15 | 실데이터 버그 수정 반영(성현 #26): 승인·승인 취소의 `occurred_at`을 받은 시각으로(머지 대기가 열리자마자 정체 되던 문제). 머리말 앞 꾸밈 표시·이스케이프(`\[질문\]`) 인식. 항목 제목에서 머리말을 뗌(꾸밈 표시 포함은 #28) | 은아 | #28 |
| 12/18 | `closed.signal`에 `asker_resolved` 추가: `comment`·`issue_comment`를 질문한 사람(항목의 `actor`)의 "해결했어요" 답글로도 닫는다(판정규칙 v2.2) | 성현 · 은아 | #34, #32 |
| 12/19 | **제안 (파이프라인 은아 담당, [파이프라인 설계](파이프라인_프로젝트여러개_설계.md))**: 프로젝트 여러 개(ADR-002). 수신 토큰 검증을 `projects` 행으로, `mm_message.project_id`를 채널로 찾기, `tick`은 활성 프로젝트마다. 메시지 형식·`schema_version`은 그대로. detector는 받는 사람을 그 프로젝트의 `project_members` 중에서만(ERD v0.4) | 은아 | |
| 12/19 | 위 제안 구현(#38): 수신·정규화·`tick`·detector 모두 `projects`의 활성 행 기준 | 은아 | #38 |
| 12/21 | **v1.5**: `note_updated` 추가(고친 코멘트, 키 `gitlab:note:{id}:edit:{updated_at}`), `closed.signal`에 `prefix_removed`(판정규칙 v2.4). 담당자를 연달아 바꾼 `issue_changed`가 중복으로 버려지던 것을 키에 지문을 붙여 고침 | 성현(코드) · 은아(문서) | #40 |
| 12/21 | 서비스 이름을 소통 비서 → **FlowLab**으로. 봇 글 머리말이 `[FlowLab]`. 정규화는 예전 `[소통 비서]` 글도 계속 버림. 메시지 형식은 그대로 | 은아 | |
| 12/22 | **v1.6**: `note_created`·`note_updated`에 `mr_draft`(판정규칙 v2.5, Draft MR 코멘트는 항목을 안 염). `review`는 Ready일 때만 열림 | 성현(코드) · 은아(문서) | |
| 12/23 | 최종 정리: 버튼 이벤트(`events.collab`의 은아 쓰기, `source = app`, `item_action` 키, 8장 버튼 화면)를 안 씀으로 표시하거나 지움. 8장 `events` 읽는 쪽에서 에이전트 삭제. 프로젝트 여러 개는 구현됨, 하트비트 예시 24시간, Python 3.12 문장, 겹친 `[FlowLab]` 줄 합침. 형식 변화 없음 | 은아 | |
