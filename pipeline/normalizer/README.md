# 정규화 (normalizer)

`raw.gitlab` / `raw.mattermost` → `events.collab` 공통 스키마 (`docs/Kafka메시지명세서.md` 3~5장).

| 들어오는 웹훅 | 나가는 이벤트 | 판정 시각(`occurred_at`) |
| --- | --- | --- |
| Push Hook | `push` 1개 + 커밋마다 `commit` | push를 받은 시각 |
| Merge Request Hook | `mr_opened` · `mr_updated` · `mr_approved` · `mr_unapproved` · `mr_merged` · `mr_closed` | MR `updated_at`. 승인·승인 취소는 받은 시각(Approve가 `updated_at`을 안 바꿔서) |
| Note Hook (MR·이슈·커밋 코멘트) | `note_created` | 코멘트 `created_at` |
| Note Hook (고친 코멘트) | 위와 같은 `note_created`(이미 받았으면 버려짐) + `note_updated` | `note_updated`는 고친 시각 `updated_at` |
| Issue Hook | `issue_changed` | 이슈 `updated_at`. 담당자를 연달아 바꿔 `updated_at`이 안 오른 웹훅은 받은 시각 |
| MM Outgoing | `mm_message` (+ `!7`, `#12`, MR·이슈 URL, `@멘션` 추출) | MM `timestamp` |
| (60초마다, 활성 프로젝트마다) | `tick` 하트비트 | 현재 시각 |

- MR 코멘트에는 그 MR이 지금 Draft인지(`mr_draft`)를 싣는다. 웹훅의 `merge_request.draft`(옛 GitLab은 `work_in_progress`)이고 없으면 `null`. detector가 Draft MR 코멘트로 항목을 열지 않는 데 쓴다(판정규칙 v2.5, 12/22)
- Kafka 레코드 timestamp = `occurred_at`. Flink가 이 시각으로 워터마크를 만든다
- `event_id` = uuid5(`dedup_key`). 같은 웹훅을 다시 처리해도 같은 ID
- 결과를 다 보낸(flush) 뒤에 입력 오프셋을 커밋한다 → 최소 한 번. 중복은 `dedup_key`로 걸러진다
- 팀원 표는 DB `members`에서 읽고 60초마다 다시 읽는다 (`POSTGRES_HOST`가 없으면 `config/members.json`). 표에 없는 계정은 `member_id: null`(봇 취급)
  - 설정 화면에서 팀원을 추가하거나 `gitlab_user_id`·`mm_username`·`emails`를 고치면 60초 안에 반영된다. Flink도 같은 테이블을 읽는다
  - 다시 읽기가 실패하면(DB 재시작 등) 직전 표로 계속 처리한다
- 처음 계획한 `enrich`(GitLab API로 리뷰어 재조회, `spec_diff`, `contains_item_ids`)는 12/14 판정 모델을 바꾸면서 필요 없어져 만들지 않았다. MR 이벤트에 MR의 지금 모습이 통째로 실린다

### 팀원 표 반영 확인 (Docker)
```bash
# MM 아이디를 바꾸고 70초 뒤, 정규화 로그에 "팀원 표 바뀜"
docker compose exec postgres psql -U sotong sotong -c "update members set mm_username = 'test_rename' where id = 2"
sleep 70; docker compose logs --tail 20 normalizer | grep "팀원 표"
# 되돌리기
docker compose exec postgres psql -U sotong sotong -c "update members set mm_username = 'dmsdk702' where id = 2"
```

## 테스트

```bash
pip install confluent-kafka pytest
pytest pipeline/normalizer -q
```

## 끝에서 끝까지 (수신 → raw → 정규화 → events.collab)

`.env`에 `GITLAB_WEBHOOK_TOKEN=local-test`처럼 아무 값이나 넣고 `docker compose up -d --build`.

```bash
export MSYS_NO_PATHCONV=1   # Git Bash만

curl -X POST localhost:8000/webhooks/gitlab -H "X-Gitlab-Token: local-test" -H "X-Gitlab-Event: Push Hook" -H "Content-Type: application/json" -d @samples/gitlab_push.json

docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic events.collab --from-beginning --timeout-ms 10000 --property print.timestamp=true
```

`push` 1줄 + `commit` 1줄(+ 1분마다 `tick`)이 나오고, `CreateTime`이 `occurred_at`과 같으면 성공.
