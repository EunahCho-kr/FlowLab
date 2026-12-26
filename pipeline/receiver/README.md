# 수신 서비스 (receiver)

GitLab·MM 웹훅 → 토큰 검증 → `raw.gitlab` / `raw.mattermost`에 봉투째 넣고 바로 200.

| 경로 | 검증 | 토픽 · 키 |
| --- | --- | --- |
| `POST /webhooks/gitlab` | `X-Gitlab-Token` 헤더 = `GITLAB_WEBHOOK_TOKEN` | `raw.gitlab`, 키 = project id |
| `POST /webhooks/mattermost` | 본문 `token` = `MM_OUTGOING_TOKEN` (검증 후 지움) | `raw.mattermost`, 키 = channel_id |
| `GET /health` | 없음 | 버퍼에 쌓인 개수 |

**Kafka가 죽어 있으면**: 웹훅에는 계속 200을 준다. 30초 안에 전달이 안 된 메시지는 `/data/buffer.jsonl`에 쌓이고, 10초마다 다시 보낸다.
장애 동안 새로 온 메시지가 버퍼에 있던 것보다 먼저 들어갈 수 있다. 판정은 `occurred_at`(이벤트 시각) 기준이고 중복은 `dedup_key`로 걸러서 순서가 바뀌어도 결과는 같다.

## 테스트 (Kafka 없이)

```bash
pip install -r requirements.txt pytest httpx
pytest -q
```

## 직접 쏴보기 (compose로 띄운 뒤)

`.env.example`을 `.env`로 복사하고 값을 채운다. 아래 `<…>`는 `.env`에 넣은 값.

```bash
curl -X POST localhost:8000/webhooks/gitlab -H "X-Gitlab-Token: <GITLAB_WEBHOOK_TOKEN>" -H "X-Gitlab-Event: Push Hook" -H "Content-Type: application/json" -d '{"object_kind":"push","project":{"id":1234}}'

docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic raw.gitlab --from-beginning --timeout-ms 10000
```

Kafka 장애 흉내: `docker compose stop kafka` → 웹훅 쏘기 → 40초 뒤 `curl localhost:8000/health`의 `buffered`가 늘어남 → `docker compose start kafka` → 10~20초 뒤 0으로.

## 실제 웹훅 연결 (ngrok 고정 도메인)

GitLab(lab.ssafy.com)과 Mattermost는 외부 서버라 노트북의 `localhost:8000`에 직접 못 들어온다.
`tunnel` 서비스가 ngrok 무료 고정 도메인을 공개 HTTPS 주소로 연다. 터널은 frontend(nginx)로 들어가고, nginx가 `/webhooks/`만 receiver로 넘긴다 (12/23부터. 그 전엔 receiver로 바로 갔다).
주소가 바뀌지 않아서 웹훅은 한 번만 등록하면 된다.

**처음 한 번**
1. ngrok 가입 → 대시보드에서 Authtoken 복사, Domains → New +로 무료 고정 도메인 받기
2. `.env`에 `NGROK_AUTHTOKEN`, `NGROK_DOMAIN`(예: `어쩌고.ngrok-free.app`, `https://` 없이) 넣기
3. 띄우기
   ```bash
   docker compose --profile tunnel up -d tunnel
   ```
   터널은 frontend(nginx)로 들어온다. `/webhooks/`는 receiver로, 나머지는 대시보드로 간다 (12/23, 다른 PC에서 대시보드를 열기 위해서). 웹훅 주소는 그대로다
4. 웹훅 등록

| 어디 | 설정 |
|---|---|
| GitLab → Settings → Webhooks | URL `https://<NGROK_DOMAIN>/webhooks/gitlab`, Secret token = `.env`의 `GITLAB_WEBHOOK_TOKEN`, Trigger: Push events, Comments, Work item events, Merge request events, SSL 검증 켬 |
| MM → 통합 → Outgoing Webhooks | 채널 = 팀 공개 채널, 트리거 단어 없음, Callback URL `https://<NGROK_DOMAIN>/webhooks/mattermost`, Content type `application/json`. 만들면 나오는 토큰을 `.env`의 `MM_OUTGOING_TOKEN`에 넣고 `docker compose up -d receiver` |

GitLab 웹훅 Edit 화면에서 저장하면 Secret token이 비워질 수 있다. URL을 고칠 때마다 토큰도 다시 넣는다.

**켤 때 확인할 것**
- GitLab → Settings → Webhooks → Edit → Recent events가 200인지
- GitLab은 실패가 반복되는 웹훅을 자동으로 끈다. 비활성화 표시가 있으면 다시 켠다
- 노트북이 꺼져 있던 동안의 이벤트는 안 들어온다 (나중에 GitLab API 백필로 채운다)
- 브라우저로 `https://<NGROK_DOMAIN>`을 열면 ngrok 무료 경고 페이지가 먼저 뜬다. Visit Site를 누르면 대시보드가 나온다. GitLab·MM 같은 서버 요청에는 안 뜬다
- `/health`는 터널로 안 나간다 (nginx가 `/webhooks/`만 receiver로 넘긴다). receiver 상태는 노트북에서 `curl localhost:8000/health`로 본다
- push 웹훅 본문은 nginx에서 25MB까지 받는다 (`frontend/nginx.conf`의 `client_max_body_size`)

**잘 들어오는지 보기**
```bash
docker compose logs -f receiver          # 200 응답이 찍히는지
K="docker compose exec kafka /opt/kafka/bin"
$K/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic events.collab   # 정규화 결과
```
