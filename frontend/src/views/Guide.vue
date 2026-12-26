<script setup>
// 사용 가이드 (/guide). 로그인 없이 본다. 랜딩 상단 "가이드"에서 들어온다.
// 앱 사이드바에서는 /app/guide로 열고, 이때는 사이드바가 있으니 머리띠·꼬리말을 뺀다(embedded).
// 내용 기준: docs/판정규칙정리.md v2.4, docs/협업_컨벤션_시나리오.md v1.2. 규칙이 바뀌면 여기도 같이 고친다.
//
// 12/21 v5: 읽는 사람은 GitLab을 처음 쓰는 팀원. 순서 = 요청 종류 → 화면 안내 → 정체와 알림 → 자주 묻는 것.
// 12/21 v8: 이름 FlowLab, "공을 넘긴다" 비유 대신 요청 표현(은아 #41과 같게)
//   - 요청 종류는 카드를 고르면 그 종류만의 설명 + 장면(GitLab · FlowLab · MM의 작은 화면)을 넘겨 본다.
//   - 장면 속 사람·색·문구는 실제 앱과 같다 (은아 = --from, 성현 = --to, 줄 문구는 ItemRow의 LINE, 알림은 notifier/messages.py).
//   - 실제 화면 위에 띄우는 튜토리얼이 아니라 그림이라 앱 화면이 바뀌어도 깨지지 않는다.
//   - 관리자용 연결 방법은 빼고(관리자 화면에서 운영자가 등록), 팀원이 쓰는 법만 둔다.
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Inbox, Users, PenLine, Settings, Search, FileText, Check, X, ChevronLeft, ChevronRight, ChevronDown, GitPullRequest, MessageSquare, GitMerge, CircleDot } from 'lucide-vue-next'
import { api } from '../api.js'
import LogoMark from '../components/LogoMark.vue'

const SECTIONS = [
  { id: 'kinds', title: '요청 종류' },
  { id: 'screens', title: '화면 안내' },
  { id: 'alert', title: '정체와 알림' },
  { id: 'faq', title: '자주 묻는 것' },
]

// ---- 장면 조각 ----
// 앱 줄(row)과 MM 글은 실제 문구를 그대로 쓴다. at(이름) = MM 멘션
const at = (n) => `<span class="at">@${n}</span>`
const hl = (t, ok = false) => `<span class="hl${ok ? ' ok' : ''}">${t}</span>`
const MR7 = { title: '!7 로그인 화면', sub: 'feature/login → develop' }

const KINDS = [
  {
    key: 'review', name: '리뷰', icon: GitPullRequest,
    when: '내 코드를 동료가 봐 줬으면 할 때',
    short: 'MR을 합치기 전에 동료에게 확인을 부탁해요. 리뷰어가 Approve하면 끝나요.',
    what: 'MR(Merge Request)은 "내가 만든 코드를 합쳐 주세요"라는 요청이에요. 합치기 전에 동료에게 확인을 부탁하는 게 리뷰어 지정이에요. 리뷰어가 코드를 보고 Approve(승인)하면 리뷰가 끝난 거예요.',
    scenes: [
      { title: '은아가 성현을 리뷰어로 지정해요', body: ['MR 오른쪽 Reviewers에서 성현을 골라요', 'Draft인 MR은 Ready가 될 때 요청돼요'], where: 'GitLab',
        wins: [{ t: 'gl', ...MR7, blocks: [{ k: 'side', rows: [['Reviewers', '성현', 'to', true], ['Assignee', '은아', 'from']] }] }] },
      { title: '성현의 받은 것에 생겨요', body: ['몇 초 안에 성현의 나의 현황에 떠요', '은아 화면에는 보낸 것으로 보여요'], where: 'FlowLab',
        wins: [{ t: 'app', tab: 0, row: { av: 'from', line: '은아님이 나를 리뷰어로 지정했어요', sub: 'MR !7 로그인 화면 · feature/login', el: '방금', btn: '리뷰하러 가기' } }] },
      { title: '정해 둔 시간이 지나면 정체가 돼요', body: ['기다리는 시간은 팀이 설정에서 정해요', '그동안 승인이 없으면 MM 팀 채널에 알려요'], where: 'FlowLab · Mattermost',
        wins: [
          { t: 'app', row: { av: 'from', line: '은아님이 나를 리뷰어로 지정했어요', sub: 'MR !7 로그인 화면 · feature/login', gap: true, el: '하루째', btn: '리뷰하러 가기' } },
          { t: 'mm', when: '오후 2:00', lines: [`[FlowLab] ${at('성현')} 은아님이 요청한 MR !7 리뷰가 하루째 기다리고 있어요.`, `cc ${at('은아')}`, '<u>MR 열기</u> <u>대시보드</u>'] },
        ] },
      { title: '성현이 코드를 보고 Approve해요', body: ['리뷰 완료 = Approve예요', '코멘트만 달고 승인을 안 하면 열려 있어요'], where: 'GitLab',
        wins: [{ t: 'gl', ...MR7, blocks: [{ k: 'banner', text: '성현님이 리뷰 중', btn: 'Approve', tone: 'blue' }] }] },
      { title: '항목이 닫혀요', body: ['최근 닫힘으로 옮겨 가요', '정체였으면 채널에도 해결 알림이 가요'], where: 'FlowLab · Mattermost',
        wins: [
          { t: 'app', tab: 2, row: { check: true, line: '내가 승인했어요', sub: 'MR !7 로그인 화면 · feature/login', el: '방금' } },
          { t: 'mm', when: '오후 3:10', lines: ['[FlowLab] 해결: MR !7 로그인 화면 리뷰 · 성현님이 승인했어요', `cc ${at('은아')}`] },
        ] },
    ],
    notes: [
      { t: 'Draft인 MR이면', d: '작업 중이라 리뷰어를 지정해도 아직 안 생겨요. Mark as ready를 누르면 그때 생기고 기다리는 시간도 그때부터예요.' },
      { t: '머지되거나 MR을 닫으면', d: '리뷰 항목도 같이 닫혀요.' },
      { t: '승인을 취소하면', d: '다시 열리고 기다리는 시간도 새로 시작해요.' },
      { t: '리뷰어에서 빼면', d: '"은아님이 나를 리뷰어에서 뺐어요"로 닫혀요.' },
      { t: '자기 MR에 자기를 지정하면', d: '자기에게 한 요청이라 아무것도 안 생겨요.' },
    ],
  },
  {
    key: 'comment', name: '코멘트', icon: MessageSquare,
    when: '코드나 이슈에 질문·고칠 점을 남길 때',
    short: '답이 필요한 글 앞에 [필수]·[질문]·[제안]을 붙여요. 그 글에 "해결했어요" 답글이 달리면 끝나요.',
    what: 'MR이나 이슈에 남기는 글이에요. 그중 상대의 답이 꼭 필요한 글 맨 앞에 머리말을 붙여요. 머리말이 붙은 코멘트만 요청으로 보고, 머리말 없는 글은 그냥 대화로 둬요.',
    prefixes: [['[필수]', '꼭 고쳐야 머지할 수 있는 것'], ['[질문]', '답을 듣고 싶은 것'], ['[제안]', '고치면 좋겠는 것']],
    scenes: [
      { title: '은아가 MR에 질문을 남겨요', body: ['맨 앞에 [질문]을 붙이면 요청한 거예요', '머리말이 없으면 아무것도 안 생겨요'], where: 'GitLab',
        wins: [{ t: 'gl', title: '!50 로그인 화면', sub: 'test/login → develop', blocks: [{ k: 'compose', av: 'from', text: `${hl('[질문]')} 로그인 실패 메시지는 어디서 정하나요?`, btn: 'Comment' }] }] },
      { title: 'MR 작성자 성현의 받은 것에 생겨요', body: ['코멘트를 받은 쪽 차례가 돼요', '은아 화면에는 보낸 것으로 보여요'], where: 'FlowLab',
        wins: [{ t: 'app', tab: 0, row: { av: 'from', line: '은아님이 나에게 [질문] 코멘트를 남겼어요', sub: 'MR !50 로그인 화면 · test/login', el: '방금', btn: '답하러 가기' } }] },
      { title: '정해 둔 시간이 지나면 정체가 돼요', body: ['기다리는 시간은 팀이 설정에서 정해요', '알림에 코멘트 내용도 같이 보여 줘요'], where: 'FlowLab · Mattermost',
        wins: [
          { t: 'app', row: { av: 'from', line: '은아님이 나에게 [질문] 코멘트를 남겼어요', sub: 'MR !50 로그인 화면 · test/login', gap: true, el: '하루째', btn: '답하러 가기' } },
          { t: 'mm', when: '오후 2:00', lines: [`[FlowLab] ${at('성현')} 은아님이 MR !50에 남긴 [질문] 코멘트가 하루째 답을 기다리고 있어요.`, '<span class="q">"로그인 실패 메시지는 어디서 정하나요?"</span>', '고친 뒤 그 코멘트에 "해결했어요" 답글을 달면 닫혀요.', `cc ${at('은아')}`, '<u>코멘트로 가기</u> <u>대시보드</u>'] },
        ] },
      { title: '성현이 답하고 "해결했어요"를 달아요', body: ['그 코멘트 아래 Reply로 달아요', '새 코멘트로 달면 닫히지 않아요'], where: 'GitLab',
        wins: [{ t: 'gl', title: '!50 로그인 화면', sub: 'Overview', blocks: [
          { k: 'note', av: 'from', name: '은아', when: '하루 전', text: `${hl('[질문]')} 로그인 실패 메시지는 어디서 정하나요?` },
          { k: 'note', av: 'to', name: '성현', when: '방금', text: `messages.py에 모아 뒀어요. ${hl('해결했어요', true)}`, reply: true },
          { k: 'replybox' },
        ] }] },
      { title: '항목이 닫혀요', body: ['최근 닫힘으로 옮겨 가요', '정체였으면 채널에도 해결 알림이 가요'], where: 'FlowLab · Mattermost',
        wins: [
          { t: 'app', tab: 2, row: { check: true, line: '내가 "해결했어요"를 달았어요', sub: 'MR !50 로그인 화면 · test/login', el: '방금' } },
          { t: 'mm', when: '오후 3:10', lines: ['[FlowLab] 해결: MR !50 로그인 화면 · 성현님이 "해결했어요"를 달았어요', `cc ${at('은아')}`] },
        ] },
    ],
    reply: true,
    notes: [
      { t: '머리말을 지우거나 다시 붙이면', d: 'GitLab에서 코멘트를 고쳐 머리말을 지우면 "머리말이 사라졌어요"로 닫히고, 다시 붙이면 다시 열려요.' },
      { t: 'Draft인 MR에 단 코멘트는', d: '작업 중이라 할 일로 만들지 않아요. Ready가 된 뒤에 단 코멘트부터 생겨요.' },
      { t: 'Approve·머지로는 안 닫혀요', d: '답을 했는지가 중요해서요. 머지한 뒤에도 "해결했어요"를 달면 닫혀요.' },
      { t: '질문한 사람이 닫아도 돼요', d: '항목 상세의 "비슷한 요청 추천"에서 답을 찾았으면 은아가 직접 "해결했어요"를 달아요.' },
      { t: '이슈에 단 코멘트는', d: '작성자가 달면 담당자 차례, 담당자가 달면 작성자 차례예요. 이슈가 닫혀도 남아요.' },
      { t: '머지된 MR에 달아도', d: '항목이 생겨요. 머지 없이 닫힌 MR에는 안 생겨요.' },
      { t: 'MR을 머지 없이 닫으면', d: '그 MR의 코멘트 항목도 같이 닫혀요.' },
    ],
  },
  {
    key: 'merge', name: '머지', icon: GitMerge,
    when: '승인받은 코드를 합칠 차례일 때',
    short: '승인받은 MR을 실제로 합쳐요. 승인한 사람에게 머지할 차례가 가요.',
    what: '머지(Merge)는 MR의 코드를 실제로 합치는 마지막 단계예요. Draft가 아닌(Ready) MR이 Approve를 받으면, 승인한 사람에게 "머지해 주세요" 차례가 와요. 승인만 하고 잊어버려서 MR이 멈추는 걸 막아요.',
    scenes: [
      { title: 'Ready인 MR을 성현이 승인해요', body: ['Draft가 아니고 Approve가 있으면 생겨요', '둘 중 하나라도 빠지면 안 생겨요'], where: 'GitLab',
        wins: [{ t: 'gl', title: '!8 회원가입', sub: 'feature/signup → develop', blocks: [{ k: 'banner', text: '성현님이 승인했어요 · Ready', btn: 'Merge', tone: 'green' }] }] },
      { title: '승인한 성현의 받은 것에 생겨요', body: ['머지는 승인한 리뷰어의 차례예요', 'MR을 만든 은아에게는 보낸 것이에요'], where: 'FlowLab',
        wins: [{ t: 'app', tab: 0, row: { av: 'from', line: '승인했어요. 이제 머지할 차례예요', sub: 'MR !8 회원가입 · feature/signup', el: '방금', btn: '머지하러 가기' } }] },
      { title: '정해 둔 시간이 지나면 정체가 돼요', body: ['기다리는 시간은 팀이 설정에서 정해요', '승인한 사람을 멘션해서 알려요'], where: 'FlowLab · Mattermost',
        wins: [
          { t: 'app', row: { av: 'from', line: '승인했어요. 이제 머지할 차례예요', sub: 'MR !8 회원가입 · feature/signup', gap: true, el: '하루째', btn: '머지하러 가기' } },
          { t: 'mm', when: '오후 2:00', lines: [`[FlowLab] ${at('성현')} 승인하신 MR !8 회원가입이 하루째 머지를 기다리고 있어요.`, `cc ${at('은아')}`, '<u>MR 열기</u> <u>대시보드</u>'] },
        ] },
      { title: '누군가 Merge를 눌러요', body: ['누가 머지해도 닫혀요', '은아가 직접 머지해도 돼요'], where: 'GitLab',
        wins: [{ t: 'gl', title: '!8 회원가입', sub: 'feature/signup → develop', blocks: [{ k: 'banner', text: '은아님이 develop에 머지했어요', tone: 'purple', done: true }] }] },
      { title: '항목이 닫혀요', body: ['최근 닫힘으로 옮겨 가요', '정체였으면 채널에도 해결 알림이 가요'], where: 'FlowLab',
        wins: [{ t: 'app', tab: 2, row: { check: true, line: '은아님이 머지했어요', sub: 'MR !8 회원가입 · feature/signup', el: '방금' } }] },
    ],
    notes: [
      { t: '여러 명이 승인했으면', d: '승인한 사람 모두의 차례가 되고, 누가 머지하든 한 번에 닫혀요.' },
      { t: '승인을 취소하거나 Draft로 되돌리면', d: '조건이 깨져서 닫혀요. 다시 조건이 맞으면 새로 생겨요.' },
      { t: 'MR을 머지 없이 닫으면', d: '머지 항목도 같이 닫혀요.' },
    ],
  },
  {
    key: 'issue', name: '이슈', icon: CircleDot,
    when: '할 일이나 버그를 누군가에게 맡길 때',
    short: '할 일을 적고 담당자를 정해요. 일을 끝내고 이슈를 닫으면 끝나요.',
    what: '이슈(Issue)는 해야 할 일이나 버그를 적어 두는 곳이에요. 담당자(Assignee)를 정하면 그 사람의 일이 돼요. 이슈는 일이 끝나서 닫혀야 끝난 거예요.',
    scenes: [
      { title: '은아가 이슈를 만들고 성현에게 맡겨요', body: ['이슈 오른쪽 Assignee에서 성현을 골라요', '자기 자신을 고르면 안 생겨요'], where: 'GitLab',
        wins: [{ t: 'gl', title: '#12 로그인 실패 횟수 제한', sub: 'Issue · Open', blocks: [{ k: 'side', rows: [['Assignee', '성현', 'to', true], ['Author', '은아', 'from']] }] }] },
      { title: '성현의 받은 것에 생겨요', body: ['담당자의 차례가 돼요', '은아 화면에는 보낸 것으로 보여요'], where: 'FlowLab',
        wins: [{ t: 'app', tab: 0, row: { av: 'from', line: '은아님이 나를 담당자로 지정했어요', sub: '#12 로그인 실패 횟수 제한', el: '방금', btn: '이슈 보기' } }] },
      { title: '정해 둔 시간이 지나면 정체가 돼요', body: ['기다리는 시간은 팀이 설정에서 정해요', '그동안 안 닫히면 MM에 알려요'], where: 'FlowLab · Mattermost',
        wins: [
          { t: 'app', row: { av: 'from', line: '은아님이 나를 담당자로 지정했어요', sub: '#12 로그인 실패 횟수 제한', gap: true, el: '사흘째', btn: '이슈 보기' } },
          { t: 'mm', when: '오전 10:00', lines: [`[FlowLab] ${at('성현')} 은아님이 맡긴 #12가 사흘째 열려 있어요.`, `cc ${at('은아')}`, '<u>이슈 열기</u> <u>대시보드</u>'] },
        ] },
      { title: '성현이 일을 끝내고 이슈를 닫아요', body: ['Close issue를 눌러요', 'MR에 Closes #12를 쓰면 머지 때 닫혀요'], where: 'GitLab',
        wins: [{ t: 'gl', title: '#12 로그인 실패 횟수 제한', sub: 'Issue', blocks: [{ k: 'banner', text: '성현님이 이슈를 닫았어요', tone: 'blue', done: true }] }] },
      { title: '항목이 닫혀요', body: ['최근 닫힘으로 옮겨 가요', '정체였으면 채널에도 해결 알림이 가요'], where: 'FlowLab',
        wins: [{ t: 'app', tab: 2, row: { check: true, line: '내가 이슈를 닫았어요', sub: '#12 로그인 실패 횟수 제한', el: '방금' } }] },
    ],
    notes: [
      { t: '코멘트로는 안 닫혀요', d: '이슈가 닫혀야만 닫혀요.' },
      { t: '담당자를 바꾸면', d: '빠진 사람은 "은아님이 나를 담당자에서 뺐어요"로 닫히고, 새 담당자에게 생겨요.' },
      { t: '담당자를 모두 뺐다가 다시 지정하면', d: '같은 항목이 다시 열려요.' },
      { t: '이슈에 질문이 있으면', d: '이슈 코멘트에 머리말을 붙여요. 코멘트 카드의 규칙을 그대로 따라요.' },
    ],
  },
]

const SCREENS = [
  { icon: Inbox, name: '나의 현황', body: '받은 것(지금 내 차례), 보낸 것(내가 요청하고 기다리는 것), 최근 닫힘. 종류별로 거르고 최신순·오래된 순으로 볼 수 있어요.' },
  { icon: Users, name: '팀 현황', body: '팀원마다 지금 그 사람 차례인 일, 팀 전체 진행, 일정, 지난 7일 일지, 논의가 몰리는 파일.' },
  { icon: FileText, name: '항목 상세', body: '누구 차례인지, 무엇을 하면 닫히는지, 코멘트 스레드와 이력. 아래 "비슷한 요청 추천"에서 지난 MR·이슈·채널 대화 중 비슷한 것을 찾아 줘요.' },
  { icon: PenLine, name: 'MR 메시지 작성', body: '브랜치에 쌓인 push를 근거로 AI가 팀 MR 템플릿에 맞춰 초안을 써요. 문장마다 근거가 된 커밋·파일·이슈를 보여 줘요.' },
  { icon: Settings, name: '설정', body: '종류별 기다리는 시간, 알림, 조용한 시간을 팀이 정해요. 바꾼 시간은 1분 안에, 새로 생기는 항목부터 적용돼요.' },
  { icon: Search, name: '검색', body: '나의 현황·팀 현황 위 검색창. / 키를 누르면 바로 가요. 화면 글과 MR·이슈·코멘트 원문을 같이 찾아요.' },
]

const FAQ = [
  { q: '코멘트를 달았는데 항목이 안 생겨요', a: '머리말([필수]·[질문]·[제안])로 시작했는지 확인해 주세요. 자기 MR에 자기가 단 코멘트처럼 자기 자신에게 한 요청도 안 만들어요.' },
  { q: '"해결했어요"를 달았는데 안 닫혀요', a: '그 코멘트의 Reply로 달았는지 확인해 주세요. MR 코멘트는 MR 작성자나 질문한 사람, 이슈 코멘트는 차례인 사람이나 질문한 사람이 달아야 해요.' },
  { q: '대시보드에서 직접 닫을 수는 없나요?', a: '없어요. 닫는 것도 GitLab에서 해요. 그래야 GitLab 기록과 대시보드가 항상 같아요.' },
  { q: '기다리는 시간을 바꾸고 싶어요', a: '설정 → 감지 기준에서 종류별로 바꿔요. 팀 전체에 같이 적용돼요.' },
  { q: '웹훅이 잠깐 끊기면 놓치나요?', a: '10분마다 GitLab에 최근 변경을 다시 물어봐서 빠진 것을 메워요. 늦어도 10분 안에는 맞춰져요.' },
  { q: '알림이 계속 오나요?', a: '항목마다 정체가 되는 순간 한 번만 가요. 그 뒤로는 대시보드에만 남고, 닫히면 해결 알림이 한 번 더 가요.' },
]

// ---- 상태: 고른 종류(주소 ?kind=)와 장면 ----
const route = useRoute()
defineProps({ me: { type: Object, default: null } }) // AppShell이 모든 화면에 넘긴다 (여기서는 안 씀)
const embedded = route.path.startsWith('/app')
const router = useRouter()
const kindKey = ref(KINDS.some((k) => k.key === route.query.kind) ? route.query.kind : null) // 처음엔 닫혀 있고, 카드를 누르면 열린다
const kind = computed(() => KINDS.find((k) => k.key === kindKey.value) || null)
const step = ref(0)
const scene = computed(() => kind.value?.scenes[step.value])
function pickKind(key) {
  kindKey.value = kindKey.value === key ? null : key // 같은 카드를 다시 누르면 접는다
  router.replace({ query: { ...route.query, kind: kindKey.value || undefined } })
  if (kindKey.value) {
    nextTick(() => document.getElementById('kdetail')?.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }))
  }
}
watch(kindKey, () => { step.value = 0 })
const go = (i) => { step.value = Math.min(Math.max(i, 0), kind.value.scenes.length - 1) }
function stepKey(e) {
  if (e.key === 'ArrowRight') { e.preventDefault(); go(step.value + 1) }
  if (e.key === 'ArrowLeft') { e.preventDefault(); go(step.value - 1) }
}
function kindKeyNav(e) {
  const i = Math.max(0, KINDS.findIndex((k) => k.key === kindKey.value))
  const cards = e.currentTarget.querySelectorAll('button')
  if (e.key === 'ArrowRight') { e.preventDefault(); cards[(i + 1) % KINDS.length]?.focus() }
  if (e.key === 'ArrowLeft') { e.preventDefault(); cards[(i + KINDS.length - 1) % KINDS.length]?.focus() }
}
// 문장마다 한 줄로 (어색한 줄바꿈 대신 문장 끝에서 끊는다)
const sents = (t) => t.split(/(?<=[.?!])\s+/)
const whereDot = (w) => (w === 'GitLab' ? 'gl' : w.includes('Mattermost') ? 'mmc' : 'st')

const loggedIn = ref(api.useMock)
const startTo = computed(() => (loggedIn.value ? '/app' : '/login'))
const active = ref(SECTIONS[0].id)
let observer
onMounted(async () => {
  if (!api.useMock) { try { await api.me(); loggedIn.value = true } catch { loggedIn.value = false } }
  observer = new IntersectionObserver((entries) => {
    const seen = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
    if (seen.length) active.value = seen[0].target.id
  }, { rootMargin: '-15% 0px -70% 0px' })
  SECTIONS.forEach((s) => { const el = document.getElementById(s.id); if (el) observer.observe(el) })
})
onUnmounted(() => observer?.disconnect())
// 목차: 라우터를 거치지 않고 그 절로 (라우터 scrollBehavior가 맨 위로 올리지 않게)
const toTop = () => window.scrollTo({ top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
function jump(id) {
  document.getElementById(id)?.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  active.value = id
}
</script>

<template>
  <div class="guide" :class="{ embedded }">
    <header v-if="!embedded" class="top">
      <nav class="crumbs" aria-label="위치">
        <RouterLink to="/" class="brand" title="첫 화면"><LogoMark :size="20" /><span class="logo">FlowLab</span></RouterLink>
        <span class="bar" aria-hidden="true"></span>
        <a href="#top" class="sep" @click.prevent="toTop">가이드</a>
      </nav>
      <RouterLink :to="startTo" class="app-btn primary">{{ loggedIn ? '나의 현황' : '로그인' }}</RouterLink>
    </header>

    <section class="hero wrap">
      <h1>가이드</h1>
    </section>

    <div class="body wrap">
      <nav class="toc" aria-label="가이드 목차">
        <a v-for="s in SECTIONS" :key="s.id" :href="`#${s.id}`" :class="{ on: active === s.id }" @click.prevent="jump(s.id)">{{ s.title }}</a>
      </nav>

      <component :is="embedded ? 'div' : 'main'" class="content">
        <!-- 요청 종류 -->
        <section id="kinds">
          <h2>요청 종류</h2>

          <div class="kcards" aria-label="요청하는 방법" @keydown="kindKeyNav">
            <button v-for="k in KINDS" :key="k.key" :aria-expanded="kindKey === k.key" aria-controls="kdetail"
                    :class="{ on: kindKey === k.key }" @click="pickKind(k.key)">
              <span class="khead"><span class="kic"><component :is="k.icon" :size="20" :stroke-width="1.75" /></span><b>{{ k.name }}</b></span>
              <span class="kwhen">{{ k.when }}</span>
              <span class="kshort"><span v-for="(l, li) in sents(k.short)" :key="li" class="ln">{{ l }}</span></span>
              <span class="kmore">{{ kindKey === k.key ? '접기' : '자세히 보기' }}<ChevronDown :size="15" :stroke-width="2" :class="{ up: kindKey === k.key }" /></span>
            </button>
          </div>

          <div v-if="kind" id="kdetail" class="kdetail" :aria-label="`${kind.name} 자세히`">
            <p class="kdtitle"><component :is="kind.icon" :size="18" :stroke-width="1.75" />{{ kind.name }}</p>
            <Transition name="fade" mode="out-in">
              <div :key="kind.key">
                <p class="what"><span v-for="(l, li) in sents(kind.what)" :key="li" class="ln">{{ l }}</span></p>
                <ul v-if="kind.prefixes" class="prefixes">
                  <li v-for="p in kind.prefixes" :key="p[0]"><code>{{ p[0] }}</code>{{ p[1] }}</li>
                </ul>

                <!-- 장면 -->
                <div class="tour">
                  <ol class="steps" role="tablist" aria-label="장면" @keydown="stepKey">
                    <li v-for="(s, i) in kind.scenes" :key="i">
                      <button role="tab" :aria-selected="step === i" :tabindex="step === i ? 0 : -1" :class="{ on: step === i, done: i < step }" @click="go(i)">
                        <span class="n">{{ i + 1 }}</span>
                        <span class="tx"><b>{{ s.title }}</b><small v-if="step === i"><span v-for="(l, j) in s.body" :key="j">{{ l }}</span></small></span>
                      </button>
                    </li>
                  </ol>

                  <div class="stage" role="tabpanel" :aria-label="scene.title">
                    <div class="mtext"><b>{{ step + 1 }}. {{ scene.title }}</b><p>{{ scene.body.join(' · ') }}</p></div>
                    <p class="where"><i :class="whereDot(scene.where)"></i>{{ scene.where }}</p>
                    <Transition name="scene" mode="out-in">
                      <div :key="`${kind.key}-${step}`" class="scene">
                        <template v-for="(w, wi) in scene.wins" :key="wi">
                          <!-- GitLab -->
                          <div v-if="w.t === 'gl'" class="win gitlab">
                            <div class="bar"><span>{{ w.title }}</span><small>{{ w.sub }}</small></div>
                            <template v-for="(b, bi) in w.blocks" :key="bi">
                              <div v-if="b.k === 'compose'" class="compose">
                                <span class="av" :class="b.av">은</span>
                                <div class="box">
                                  <!-- eslint-disable-next-line vue/no-v-html -- 이 파일 안의 고정 문구 -->
                                  <p><span v-html="b.text"></span><span class="caret"></span></p>
                                  <div class="actions"><span class="gbtn">{{ b.btn }}</span></div>
                                </div>
                              </div>
                              <div v-else-if="b.k === 'note'" class="note" :class="{ reply: b.reply }">
                                <span class="av" :class="b.av">{{ b.name.slice(0, 1) }}</span>
                                <!-- eslint-disable-next-line vue/no-v-html -- 이 파일 안의 고정 문구 -->
                                <div><p class="nm">{{ b.name }} <small>{{ b.when }}</small></p><p v-html="b.text"></p></div>
                              </div>
                              <div v-else-if="b.k === 'replybox'" class="replybox">Reply…</div>
                              <div v-else-if="b.k === 'side'" class="side">
                                <div class="fake"><i></i><i></i><i class="short"></i></div>
                                <dl>
                                  <div v-for="r in b.rows" :key="r[0]" :class="{ pick: r[3] }"><dt>{{ r[0] }}</dt><dd><span class="av s" :class="r[2]">{{ r[1].slice(0, 1) }}</span>{{ r[1] }}</dd></div>
                                </dl>
                              </div>
                              <div v-else-if="b.k === 'banner'" class="banner" :class="[b.tone, { done: b.done }]">
                                <span>{{ b.text }}</span><span v-if="b.btn" class="gbtn" :class="b.tone">{{ b.btn }}</span>
                              </div>
                            </template>
                          </div>
                          <!-- FlowLab -->
                          <div v-else-if="w.t === 'app'" class="win app">
                            <div v-if="w.tab !== undefined" class="tabs">
                              <span :class="{ on: w.tab === 0 }">받은 것</span><span :class="{ on: w.tab === 1 }">보낸 것</span><span :class="{ on: w.tab === 2 }">최근 닫힘</span>
                            </div>
                            <div class="row">
                              <span v-if="w.row.check" class="ok"><Check :size="16" :stroke-width="2" /></span>
                              <span v-else class="av" :class="w.row.av">은</span>
                              <div class="t"><p class="l1">{{ w.row.line }}</p><p class="l2">{{ w.row.sub }}</p></div>
                              <span v-if="w.row.gap" class="mark">정체</span>
                              <span class="el">{{ w.row.el }}</span>
                              <span v-if="w.row.btn" class="abtn" :class="{ dark: w.row.gap }">{{ w.row.btn }}</span>
                            </div>
                          </div>
                          <!-- Mattermost -->
                          <div v-else class="win mm">
                            <div class="msg">
                              <span class="bot"><LogoMark :size="14" /></span>
                              <div>
                                <p class="who">FlowLab <small>{{ w.when }}</small></p>
                                <!-- eslint-disable-next-line vue/no-v-html -- 이 파일 안의 고정 문구 -->
                                <p v-for="(l, li) in w.lines" :key="li" v-html="l"></p>
                              </div>
                            </div>
                          </div>
                        </template>
                      </div>
                    </Transition>

                    <div class="nav">
                      <button class="app-btn" :disabled="step === 0" aria-label="이전 장면" @click="go(step - 1)"><ChevronLeft :size="16" />이전</button>
                      <span class="count num">{{ step + 1 }} / {{ kind.scenes.length }}</span>
                      <button v-if="step < kind.scenes.length - 1" class="app-btn primary" @click="go(step + 1)">다음<ChevronRight :size="16" /></button>
                      <button v-else class="app-btn" @click="go(0)">처음부터</button>
                    </div>
                  </div>
                </div>

                <!-- 코멘트만: 답글 규칙 · 고치면 -->
                <template v-if="kind.reply">
                  <h3>"해결했어요"는 꼭 답글로</h3>
                  <div class="compare">
                    <figure class="good">
                      <figcaption><Check :size="15" :stroke-width="2.2" />닫혀요</figcaption>
                      <div class="mini">
                        <p><span class="av s from">은</span><span class="hl">[질문]</span> 에러 메시지는 어디서 정하나요?</p>
                        <p class="in"><span class="av s to">성</span>messages.py에 있어요. 해결했어요</p>
                      </div>
                      <p class="why">그 코멘트의 Reply라서 어느 질문의 답인지 알 수 있어요</p>
                    </figure>
                    <figure class="bad">
                      <figcaption><X :size="15" :stroke-width="2.2" />안 닫혀요</figcaption>
                      <div class="mini">
                        <p><span class="av s from">은</span><span class="hl">[질문]</span> 에러 메시지는 어디서 정하나요?</p>
                        <p><span class="av s to">성</span>해결했어요</p>
                      </div>
                      <p class="why">새 코멘트라서 어느 질문의 답인지 몰라요</p>
                    </figure>
                  </div>

                </template>

                <h3>알아 두면 좋은 것</h3>
                <dl class="notes">
                  <div v-for="n in kind.notes" :key="n.t"><dt>{{ n.t }}</dt><dd><span v-for="(l, li) in sents(n.d)" :key="li" class="ln">{{ l }}</span></dd></div>
                </dl>
              </div>
            </Transition>
          </div>
        </section>

        <section id="screens">
          <h2>화면 안내</h2>
          <ul class="screens">
            <li v-for="s in SCREENS" :key="s.name">
              <component :is="s.icon" :size="18" :stroke-width="1.75" class="ic" />
              <div><b>{{ s.name }}</b><p><span v-for="(l, li) in sents(s.body)" :key="li" class="ln">{{ l }}</span></p></div>
            </li>
          </ul>
        </section>

        <section id="alert">
          <h2>정체와 알림</h2>
          <p class="sub"><span class="ln">기다리는 시간 안에 닫히지 않으면 정체가 돼요.</span><span class="ln">시간은 종류마다 다르고, 설정에서 팀이 바꿀 수 있어요.</span></p>
          <div class="facts">
            <div><b>한 번만</b><p><span class="ln">정체가 되는 순간 받는 사람을 멘션하고 요청한 사람을 cc로 불러요.</span><span class="ln">같은 항목으로 다시 보내지 않아요.</span></p></div>
            <div><b>밤에는 모아서</b><p><span class="ln">조용한 시간(처음 값 밤 10시 ~ 아침 8시)에 생긴 정체는</span><span class="ln">끝나는 시각에 요약 한 건으로 보내요.</span></p></div>
            <div><b>닫히면 한 번 더</b><p><span class="ln">정체 알림이 나갔던 항목이 닫히면</span><span class="ln">무엇이 어떻게 닫혔는지 짧게 알려요.</span></p></div>
          </div>
        </section>

        <section id="faq">
          <h2>자주 묻는 것</h2>
          <details v-for="f in FAQ" :key="f.q">
            <summary>{{ f.q }}</summary>
            <p><span v-for="(l, li) in sents(f.a)" :key="li" class="ln">{{ l }}</span></p>
          </details>
        </section>

        <div class="end">
          <p>준비됐으면 내 차례인 일부터 볼까요?</p>
          <RouterLink :to="startTo" class="app-btn primary">{{ loggedIn ? '나의 현황 열기' : '로그인하기' }}</RouterLink>
        </div>
      </component>
    </div>

    <footer v-if="!embedded" class="foot wrap">
      <span class="brand sm"><LogoMark :size="15" /><span class="logo">FlowLab</span></span>
      <span>SSAFY 16기 대전캠퍼스 · 김성현 · 조은아</span>
    </footer>
  </div>
</template>

<style scoped>
/* 앱 화면 토큰(--ink, --canvas, --from/--to …)을 그대로 쓴다. 가이드 속 작은 화면이 실제 앱과 같아 보이게 */
.guide { background: var(--canvas); color: var(--ink); min-height: 100vh; word-break: keep-all; overflow-wrap: break-word; } /* 한국어를 낱말 단위로 줄바꿈 */
.wrap { width: min(1180px, calc(100% - 48px)); margin-left: auto; margin-right: auto; }
/* 한글은 고정폭 대체 글꼴(굴림체 등) 대신 본문 글꼴로 */
code { font-family: 'Geist Mono Variable', ui-monospace, Menlo, 'SUIT Variable', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif; font-size: .86em; background: var(--panel); border: 1px solid var(--hair); border-radius: 5px; padding: 1px 5px; }

.top { position: sticky; top: 0; z-index: 10; display: flex; align-items: center; justify-content: space-between; padding: 12px 40px;
  background: rgba(253, 253, 252, .9); backdrop-filter: blur(10px); border-bottom: 1px solid var(--hair); }
.brand { display: inline-flex; align-items: center; gap: 9px; text-decoration: none; color: var(--ink); font-weight: 650; font-size: 16px; letter-spacing: -0.02em; }
.brand .logo { font-family: var(--logo); font-weight: 700; letter-spacing: -0.03em; }
.crumbs { display: flex; align-items: center; gap: 4px; }
.crumbs .brand { padding: 6px 8px; margin-left: -8px; border-radius: 8px; }
.crumbs .brand:hover, .crumbs .sep:hover { background: var(--hover); }
.crumbs .bar { width: 1px; height: 18px; background: var(--edge); }
.crumbs .sep { padding: 6px 10px; border-radius: 8px; text-decoration: none; font-size: 16px; color: var(--ink-2); }
.brand.sm { font-size: 13.5px; gap: 7px; }

.hero { padding: 80px 0 56px; }
.hero h1 { margin: 0; font-family: var(--title); font-weight: var(--title-weight); font-size: clamp(32px, 4.6vw, 52px); line-height: 1.18; letter-spacing: -0.035em; }

/* ---- 본문 ---- */
.body { padding-bottom: 80px; }
/* 목차: 맨 위 가로 한 줄. 스크롤해도 위에 붙어 있다 */
.toc { position: sticky; top: 58px; z-index: 5; display: flex; gap: 28px; margin-bottom: 40px; background: var(--canvas); border-bottom: 1px solid var(--hair); overflow-x: auto; scrollbar-width: none; }
.toc a { flex: none; padding: 14px 2px 12px; border-bottom: 2px solid transparent; text-decoration: none; font-size: 15px; white-space: nowrap; color: var(--ink-3); }
.toc a:hover { color: var(--ink-2); }
.toc a.on { color: var(--ink); border-bottom-color: var(--ink); }
.content { min-width: 0; }
.content > section { margin-bottom: 88px; scroll-margin-top: 132px; }
#screens, #alert, #faq { max-width: 860px; }
.ln { display: block; } /* 문장마다 한 줄 */
h2 { margin: 0 0 8px; font-family: var(--title); font-weight: var(--title-weight); font-size: 26px; letter-spacing: -0.025em; }
h3 { margin: 40px 0 14px; font-size: 17px; font-family: var(--title); font-weight: var(--title-weight); letter-spacing: -0.015em; }
.sub { margin: 0 0 24px; font-size: 15.5px; line-height: 1.7; color: var(--ink-2); }

/* 4가지 카드: 크게 2×2, 누르면 아래에 자세히 */
.kcards { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 20px; }
.kcards button { display: flex; flex-direction: column; align-items: flex-start; gap: 10px; text-align: left; padding: 22px 22px 18px; border-radius: 18px;
  border: 1px solid var(--edge); background: #fff; color: var(--ink); transition: border-color .15s, box-shadow .15s, transform .15s; }
.kcards button:hover { border-color: var(--ink-3); box-shadow: 0 8px 24px -16px rgba(28, 27, 27, .25); }
.kcards button.on { border-color: var(--ink); box-shadow: 0 0 0 1px var(--ink); }
.khead { display: flex; align-items: center; gap: 12px; }
.kic { width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; background: var(--panel); color: var(--ink); }
.kcards button.on .kic { background: var(--ink); color: #fff; }
.khead b { font-size: 21px; font-weight: 600; letter-spacing: -0.02em; }
.kwhen { font-size: 15.5px; font-weight: 550; color: var(--ink); }
.kshort { font-size: 14.5px; line-height: 1.65; color: var(--ink-2); }
.kmore { margin-top: 4px; display: inline-flex; align-items: center; gap: 4px; font-size: 13.5px; color: var(--ink-2); }
.kmore svg { transition: transform .2s; }
.kmore svg.up { transform: rotate(180deg); }
.kdtitle { display: flex; align-items: center; gap: 8px; margin: 0 0 12px; font-size: 19px; font-weight: 600; }
.kdetail { scroll-margin-top: 124px; margin-top: 16px; padding: 28px; border-radius: 20px; background: var(--panel); }
.what { margin: 0; max-width: 760px; font-size: 16px; line-height: 1.75; }
.prefixes { list-style: none; padding: 0; margin: 14px 0 0; display: flex; flex-wrap: wrap; gap: 8px 20px; }
.prefixes li { display: flex; gap: 8px; align-items: baseline; font-size: 14.5px; color: var(--ink-2); }
.prefixes code { font-family: var(--sans); font-weight: 600; background: #fff; color: var(--ink); }
.fade-enter-active, .fade-leave-active { transition: opacity .18s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }

/* 장면 */
.tour { display: grid; grid-template-columns: 320px minmax(0, 1fr); margin-top: 24px; border: 1px solid var(--hair); border-radius: 16px; background: #fff; overflow: hidden; }
.steps { list-style: none; margin: 0; padding: 10px; border-right: 1px solid var(--hair); background: #fbfbfa; }
.steps button { width: 100%; display: flex; gap: 12px; align-items: flex-start; text-align: left; padding: 12px 10px; border: 0; border-radius: 10px; background: transparent; color: var(--ink-2); }
.steps button:hover { background: var(--hover); }
.steps button.on { background: #fff; color: var(--ink); box-shadow: 0 1px 2px rgba(28, 27, 27, .06), 0 0 0 1px var(--hair); }
.steps .n { flex: none; width: 22px; height: 22px; border-radius: 50%; display: grid; place-items: center; font-size: 12px; font-weight: 600;
  border: 1px solid var(--edge); background: #fff; color: var(--ink-2); }
.steps .on .n { background: var(--ink); border-color: var(--ink); color: #fff; }
.steps .done .n { background: var(--sage); border-color: var(--sage); color: #fff; }
.steps .tx { display: flex; flex-direction: column; gap: 6px; padding-top: 1px; min-width: 0; }
.steps b { font-size: 14px; font-weight: 550; line-height: 1.45; }
.steps small { display: flex; flex-direction: column; font-size: 13px; line-height: 1.65; color: var(--ink-2); }
.steps small span { white-space: nowrap; }

.stage { display: flex; flex-direction: column; padding: 24px 28px 20px; min-height: 430px; min-width: 0;
  background-image: radial-gradient(rgba(28, 27, 27, .06) 1px, transparent 1.2px); background-size: 22px 22px; }
.mtext { display: none; }
.mtext b { font-size: 15px; font-weight: 600; }
.mtext p { margin: 6px 0 0; font-size: 14px; line-height: 1.65; color: var(--ink-2); }
.where { display: inline-flex; align-items: center; gap: 7px; margin: 0 0 16px; font-size: 13px; color: var(--ink-2); }
.where i { width: 8px; height: 8px; border-radius: 50%; }
.where .gl { background: #e2432a; } .where .st { background: var(--to); } .where .mmc { background: #1e325c; }
.scene { flex: 1; display: flex; flex-direction: column; justify-content: center; gap: 14px; }
.nav { display: flex; align-items: center; justify-content: space-between; margin-top: 18px; }
.count { font-size: 13px; color: var(--ink-3); }
.app-btn:disabled { opacity: .4; cursor: default; }
.scene-enter-active, .scene-leave-active { transition: opacity .2s ease, transform .2s ease; }
.scene-enter-from { opacity: 0; transform: translateY(8px); }
.scene-leave-to { opacity: 0; transform: translateY(-4px); }

/* 작은 화면들 */
.win { background: #fff; border: 1px solid var(--edge); border-radius: 12px; box-shadow: 0 10px 30px -14px rgba(28, 27, 27, .18); overflow: hidden; }
.av { flex: none; width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; font-size: 12.5px; font-weight: 500; color: #fff; }
.av.from { background: var(--from); } .av.to { background: var(--to); }
.av.s { width: 20px; height: 20px; font-size: 10.5px; display: inline-grid; margin-right: 8px; vertical-align: -5px; }
:deep(.hl) { background: #fdf1d6; color: #7a5410; border-radius: 4px; padding: 0 3px; font-weight: 550; }
:deep(.hl.ok) { background: #e3f1e6; color: var(--ok); }
.gitlab .bar { display: flex; align-items: baseline; gap: 10px; padding: 11px 16px; border-bottom: 1px solid var(--hair); font-size: 14px; font-weight: 600; }
.gitlab .bar small { font-weight: 400; color: var(--ink-3); font-size: 12.5px; }
.compose { display: flex; gap: 12px; padding: 16px; }
.compose .box { flex: 1; border: 1px solid #c9c8d0; border-radius: 8px; padding: 12px 14px 10px; }
.compose .box p { margin: 0 0 18px; font-size: 14.5px; }
.caret { display: inline-block; width: 1.5px; height: 1.05em; margin-left: 2px; background: var(--ink); vertical-align: -2px; animation: blink 1s steps(1) infinite; }
@keyframes blink { 50% { opacity: 0; } }
.actions { display: flex; justify-content: flex-end; }
.gbtn { font-size: 12.5px; padding: 6px 12px; border-radius: 6px; background: #1f75cb; color: #fff; white-space: nowrap; }
.gbtn.green { background: #108548; }
.note { display: flex; gap: 12px; padding: 14px 16px 6px; font-size: 14.5px; }
.note p { margin: 0 0 4px; }
.note .nm { font-weight: 600; font-size: 13.5px; }
.note .nm small { font-weight: 400; color: var(--ink-3); margin-left: 4px; }
.note.reply { margin-left: 42px; border-left: 2px solid var(--hair); padding-left: 14px; }
.replybox { margin: 10px 16px 16px 58px; padding: 8px 12px; border: 1px solid var(--edge); border-radius: 8px; font-size: 13px; color: var(--ink-3); }
.side { display: grid; grid-template-columns: 1fr 220px; }
.fake { padding: 18px 16px; display: flex; flex-direction: column; gap: 10px; }
.fake i { height: 9px; border-radius: 5px; background: var(--hover); }
.fake i.short { width: 60%; }
.side dl { margin: 0; padding: 8px 0; border-left: 1px solid var(--hair); }
.side dl div { padding: 10px 16px; }
.side dt { font-size: 12px; font-weight: 600; color: var(--ink-2); margin-bottom: 6px; }
.side dd { margin: 0; font-size: 13.5px; display: flex; align-items: center; }
.side .pick { background: #f3f7fd; box-shadow: inset 2px 0 0 #1f75cb; }
.banner { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 16px; padding: 12px 14px; border-radius: 8px;
  border: 1px solid var(--edge); font-size: 14px; }
.banner.done.purple { background: #f4f0fa; border-color: #ddd0ef; color: #5b3d8a; }
.banner.done.blue { background: #eef3fb; border-color: #cfdcf2; color: #1d4f91; }

.app .tabs { display: flex; gap: 18px; padding: 12px 18px 0; border-bottom: 1px solid var(--hair); font-size: 13.5px; color: var(--ink-3); }
.app .tabs span { padding-bottom: 10px; border-bottom: 2px solid transparent; margin-bottom: -1px; }
.app .tabs .on { color: var(--ink); border-bottom-color: var(--ink); font-weight: 550; }
.row { display: flex; align-items: center; gap: 12px; padding: 14px 18px; }
.row .t { flex: 1; min-width: 0; }
.l1 { margin: 0; font-size: 14.5px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.l2 { margin: 2px 0 0; font-size: 13px; color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.el { font-size: 12.5px; color: var(--ink-3); white-space: nowrap; }
.mark { font-size: 12px; background: var(--mark-bg); color: var(--mark-ink); padding: 2px 7px; border-radius: 4px; }
.abtn { font-size: 12.5px; padding: 7px 12px; border-radius: 999px; border: 1px solid var(--edge); white-space: nowrap; }
.abtn.dark { background: var(--ink); color: #fff; border-color: var(--ink); }
.row .ok { flex: none; width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; border: 1px solid var(--edge); color: var(--ok); }
.msg { display: flex; gap: 12px; padding: 14px 16px; }
.bot { flex: none; width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; border: 1px solid var(--hair); background: var(--panel); }
.msg p { margin: 0 0 3px; font-size: 13.5px; line-height: 1.6; }
.msg .who { font-weight: 650; }
.msg .who small { font-weight: 400; color: var(--ink-3); margin-left: 4px; }
.msg :deep(.q) { color: var(--ink-2); }
.msg :deep(.at) { background: #fff0bf; border-radius: 3px; padding: 0 2px; color: #1e325c; }
.msg :deep(u) { text-decoration: none; color: #1c58d9; margin-right: 8px; }

/* 코멘트: 답글 비교 */
.compare { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.compare figure { margin: 0; border-radius: 14px; padding: 16px 18px; border: 1px solid var(--hair); background: #fff; }
.compare figcaption { display: inline-flex; align-items: center; gap: 6px; font-size: 13.5px; font-weight: 600; margin-bottom: 12px; }
.compare .good figcaption { color: var(--ok); } .compare .good { border-color: #cfe5d5; }
.compare .bad figcaption { color: var(--red); } .compare .bad { border-color: #efd3cc; }
.mini p { margin: 0 0 10px; font-size: 14px; }
.mini .in { margin-left: 26px; padding-left: 12px; border-left: 2px solid var(--hair); }
.why { margin: 4px 0 0; font-size: 13px; color: var(--ink-2); }

/* 알아 두면 좋은 것 */
.notes { margin: 0; display: grid; grid-template-columns: 1fr; gap: 8px; }
.notes div { display: grid; grid-template-columns: 260px 1fr; gap: 16px; align-items: start; padding: 13px 16px; border-radius: 12px; background: #fff; border: 1px solid var(--hair); }
.notes dt { font-size: 14.5px; font-weight: 600; }
.notes dd { margin: 0; font-size: 14px; line-height: 1.6; color: var(--ink-2); }

/* 나머지 절 */
.facts { display: grid; grid-template-columns: 1fr; gap: 10px; }
.facts div { display: grid; grid-template-columns: 150px 1fr; gap: 16px; align-items: start; padding: 16px 18px; border-radius: 14px; background: var(--panel); }
.facts b { font-size: 15.5px; font-weight: 600; }
.facts p { margin: 0; font-size: 14px; line-height: 1.65; color: var(--ink-2); }
.screens { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: 1fr; gap: 0; }
.screens li { display: flex; gap: 12px; padding: 14px 0; border-top: 1px solid var(--hair); }
.screens li > div { display: grid; grid-template-columns: 130px 1fr; gap: 12px; flex: 1; }
.screens .ic { flex: none; margin-top: 2px; color: var(--ink-2); }
.screens b { font-size: 15px; font-weight: 600; }
.screens p { margin: 0; font-size: 14px; line-height: 1.65; color: var(--ink-2); }
details { border-top: 1px solid var(--hair); }
details:last-of-type { border-bottom: 1px solid var(--hair); }
summary { cursor: pointer; list-style: none; padding: 16px 32px 16px 0; font-weight: 550; font-size: 15.5px; position: relative; }
summary::-webkit-details-marker { display: none; }
summary::after { content: ''; position: absolute; right: 6px; top: 22px; width: 7px; height: 7px; border-right: 1.5px solid var(--ink-3); border-bottom: 1.5px solid var(--ink-3);
  transform: rotate(45deg); transition: transform .2s; }
details[open] summary::after { transform: rotate(-135deg); top: 25px; }
details p { margin: 0 0 18px; font-size: 14.5px; line-height: 1.7; color: var(--ink-2); }
.end { display: flex; align-items: center; justify-content: space-between; gap: 16px; max-width: 780px; padding: 22px 24px; border-radius: 16px; background: var(--panel); }
.end p { margin: 0; font-weight: 550; }
.foot { display: flex; justify-content: space-between; padding: 24px 0 40px; border-top: 1px solid var(--hair); font-size: 13px; color: var(--ink-3); }

/* 앱 안(사이드바 옆): 여백은 AppShell이 주므로 여기서는 뺀다. 제목 크기는 다른 앱 화면(PageHero)과 같게 */
.embedded { min-height: 0; }
.embedded .wrap { width: 100%; max-width: 1680px; }
.embedded .hero { padding: 0 0 20px; }
.embedded .hero h1 { font-size: 44px; letter-spacing: -0.02em; }
.embedded .body { padding-bottom: 0; }
.embedded .toc { top: 0; }
.embedded .content > section, .embedded .kdetail { scroll-margin-top: 76px; }
.embedded #screens, .embedded #alert, .embedded #faq, .embedded .end { max-width: none; }

@media (max-width: 1100px) {
  .tour { grid-template-columns: 1fr; }
  .steps { display: flex; gap: 6px; overflow-x: auto; border-right: 0; border-bottom: 1px solid var(--hair); }
  .steps li { flex: none; }
  .steps .tx { display: none; }
  .steps button { padding: 8px; }
  .mtext { display: block; margin-bottom: 14px; }
}
@media (max-width: 900px) {
  .top { padding: 10px 18px; }
  .embedded .hero { padding: 0 0 12px; }
  .embedded .hero h1 { font-size: 32px; }
  .hero { padding: 48px 0 32px; }
  .toc, .embedded .toc { position: static; gap: 20px; margin-bottom: 28px; }
  .kcards { grid-template-columns: 1fr; }
  .kdetail { padding: 18px 14px; }
  .stage { padding: 18px 14px; min-height: 0; }
  .row .abtn, .row .el { display: none; }
  .side { grid-template-columns: 1fr; }
  .fake { display: none; }
  .side dl { border-left: 0; }
  .compare, .facts, .screens, .notes, .facts div, .notes div, .screens li > div { grid-template-columns: 1fr; gap: 4px; }
  .end { flex-direction: column; align-items: flex-start; }
}
@media (prefers-reduced-motion: reduce) {
  .scene-enter-active, .scene-leave-active, .fade-enter-active, .fade-leave-active { transition: none; }
  .caret { animation: none; }
  summary::after { transition: none; }
}
</style>
