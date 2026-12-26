# frontend (Vue 3 + Vite)

대시보드. 지금 있는 화면:

| 경로 | 화면 |
|---|---|
| `/` | 첫 화면. 스크롤 인트로(양쪽 점에서 음파가 뻗어 가운데서 이어짐 → 이어진 점에서 은은한 색 배경이 퍼지며 제목·카드 화면이 열리고 하얗게 바뀜) 뒤에 소개가 이어짐 |
| `/login` | 로그인 (`/api/auth/login`, 세션 쿠키) |
| `/app` | 나의 현황 (API 4.1): 받은 것 / 보낸 것 탭, 최근 닫힌 것, 검색, 종류 필터 4묶음(API `?group=`), 최신순·오래된 순 정렬, 항목 줄(종류 배지 · 누가→누구 · 정체/대기 · 할 일 · [GitLab에서 ○○하러 가기] · [상세 보기]) |
| `/app/team` | 팀 현황 (4.2 · 4.3 · 4.4 · 4.8): 팀원 이름 필터·검색·정렬, 팀원별 "지금 차례인 것" → MVP 진행 막대(얇은 막대) → 일정 캘린더(날짜를 누르면 "일정 상세" 창에서 추가·보기, 등록한 사람만 수정·삭제. 시작~끝 시간, 여러 날 일정은 걸친 날마다 표시) → 논의가 몰리는 파일 → 지난 7일 팀 소통 일지(열린 요청·해결·정체 꺾은선, 원본·집계가 안 맞으면 회색 글씨) |
| `/app/mr-writer` | MR 메시지 작성 (4.5): 왼쪽 "내 브랜치" 목록(개수) → push 목록 → AI 초안. 관련 이슈 드롭다운(AI 추천 표시, [선택 안 함]), 본문 줄 번호, [임시저장], 이 브랜치로 열린 MR이 있으면 본문 복사 후 그 MR 수정 화면을 연다 |
| `/app/settings` | 설정 (4.7 · 4.8): 연결 상태 → 팀원 · 계정 연결 → 알림(고른 프로젝트 기준, 12/22) → 감지 기준(대기 시간 4칸, 모든 프로젝트 공통) → MR 메시지 작성(모든 프로젝트 공통) → 파이프라인 상태(고른 프로젝트 기준, 합계 줄은 `전체` 표시). 저장 버튼은 오른쪽 |
| `/app/guide` | 가이드. 로그인 없이 보는 `/guide`와 같은 화면을 사이드바 옆에 띄운다 |
| `/app/convention` | 팀 협업 컨벤션. 로그인 없이 보는 `/convention`과 같은 내용을 사이드바 옆에 띄운다 |
| `/app/items/:id` | 항목 상세 (4.6): 코멘트 스레드(코드 파일 이름, 답글은 기본 글씨로 마크다운 `\` 뗌) → 항목 정보·닫히는 조건(빠져서 닫힌 이유 포함) → 이 MR의 코멘트 → 비슷한 요청 추천(연관 높은 3개 먼저) → 처리 이력. 제목과 버튼은 한 줄. 뒤로 가면 보던 탭·정렬로 돌아간다. 화면에서 항목을 닫는 버튼은 없다 |
| `/items/:id` | MM 알림 링크 → `/app/items/:id` |

화면 배율: 앱·로그인 화면은 브라우저 100%에서 `--z`(0.8, 창 폭 1279px 이하 0.76, 1023px 이하 0.72)로 줄여 보여 준다. 휴대폰(터치 화면이면서 760px 이하, 또는 480px 이하)만 1 (`src/style.css`, 12/22).

디자인: zinc.com 기준 (흰 바탕, 진회색 제목 `#545250` 좁은 자간, 파랑 `#5682cd`·진회색 `#484642` 버튼, 옅은 회색 테두리 큰 모서리 카드, 고정폭 라벨, 붓 하이라이트). 토큰은 `src/style.css`. 글꼴은 Geist(영문)·Geist Mono·Pretendard(한글)를 npm으로 넣어서 인터넷 없이도 같게 보인다.

## 실행

```bash
cd frontend
npm install
cp .env.example .env      # 백엔드 없이 보려면 VITE_USE_MOCK=true (기본)
npm run dev               # http://localhost:5173
```

- `VITE_USE_MOCK=true`: `src/mock/db.js`(API 명세 응답 예시)로 화면을 띄운다. 시각은 지금 기준으로 만들고, 일정·설정은 메모리에서 바뀐다(새로고침하면 처음으로)
- `VITE_USE_MOCK=false`: `/api`를 백엔드(`VITE_API_TARGET`, 기본 `http://localhost:8001`)로 프록시한다. 같은 주소로 부르니까 세션 쿠키·CSRF가 CORS 없이 된다
- 30초마다 다시 부른다 (API 명세 1장)
- compose로 띄우면 nginx가 `http://localhost:3000`에서 빌드 파일을 주고 `/api`는 backend, `/webhooks/`는 receiver로 넘긴다 (`nginx.conf`). 터널(`--profile tunnel`)을 켜면 다른 PC에서도 `https://<NGROK_DOMAIN>`으로 연다 (12/23, 발표 시연)
- 모든 API 요청에 `ngrok-skip-browser-warning` 헤더를 붙인다. ngrok 무료 도메인에서 JSON 대신 경고 페이지가 오지 않게 하려고. localhost에선 아무 일도 안 한다

## 구조

| 파일 | 역할 |
|---|---|
| `src/api.js` | 백엔드 호출 전부. mock 전환, CSRF 헤더, ngrok 경고 건너뛰기 헤더, 에러 형식(`{ error: { code, message } }`) |
| `src/kinds.js` | 항목 5가지 화면 문구와 4묶음 (판정규칙 2장). 서버가 `go_text`·`todo_text`를 주면 그걸 먼저 쓴다 |
| `src/time.js` | "N시간째"(1분 안이면 "방금"), "N시간 뒤 정체", 한국 시간 |
| `src/search.js` | 현황 검색 공통: 서버 검색 결과에 화면 글(종류·제목·번호·이름) 일치를 더하고, 검색어를 `<mark>`로 강조 |
| `src/views/Landing.vue` | 첫 화면. 스크롤 진행도(0~1)로 그린다 (0 점, 0.5 음파가 만남, 0.92 메인 화면이 다 열림) |
| `src/views/Login.vue` | 로그인 |
| `src/layouts/AppShell.vue` | 왼쪽 사이드바(프로젝트 고르기 드롭다운) + 본문. 로그인 안 했으면(401) `/login`으로 |
| `src/views/MyItems.vue` | 나의 현황 |
| `src/components/ItemRow.vue` | 항목 한 줄 (나의 현황 · 팀 현황) |
| `src/views/TeamItems.vue` | 팀 현황 |
| `src/components/ScheduleCalendar.vue` | 일정 캘린더 (일요일 시작 월 달력, 일정 상세 창) |
| `src/components/SearchBox.vue` | 현황 검색창 + 자동완성 |
| `src/components/SimilarDocs.vue` | 항목 상세의 비슷한 요청 추천 |
| `src/components/TeamJournal.vue` · `FileTrends.vue` | 팀 소통 일지(기간 비교) · 논의가 몰리는 파일 |
| `src/components/PipelineStatus.vue` | 설정의 파이프라인 상태 |
| `src/views/MrWriter.vue` | MR 메시지 작성 |
| `src/views/Settings.vue` | 설정 |
| `src/mock/db.js` | mock 데이터 |
| `src/views/ItemDetail.vue` | 항목 상세 |

항목은 읽기만 한다(API 1장). 닫는 건 GitLab에서 하고, Flink가 바꾼 상태가 다음 폴링에 반영된다.
