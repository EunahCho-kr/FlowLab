<script setup>
// 협업 컨벤션 (/convention). 로그인 없이 본다. 랜딩 "컨벤션 확인하러 가기"에서 들어온다.
// 앱 사이드바에서는 /app/convention으로 열고, 이때는 가이드처럼 머리띠·꼬리말을 빼고 목차를 제목 아래 가로로 둔다(embedded).
// 내용 기준: docs/협업_컨벤션_시나리오.md v1.2의 1~3장. 문서가 바뀌면 여기도 같이 고친다.
// 가이드(/guide)는 "FlowLab을 어떻게 쓰나", 이 화면은 "팀이 GitLab에서 지킬 약속"이다.
// 12/21 v2: 일하는 순서대로 GitLab 준비 → 이슈 → 브랜치·커밋 → MR. MM 사용 범위는 뺐다(MM은 알림을 받는 곳).
// 템플릿은 레포의 .gitlab/ 폴더 파일과 같은 내용이고, 복사 버튼으로 바로 가져간다.
import { onMounted, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { Check, Copy, Settings2, CircleDot, GitCommitHorizontal, GitPullRequest } from 'lucide-vue-next'
import { api } from '../api.js'
import LogoMark from '../components/LogoMark.vue'

const TEMPLATES = {
  mr: { name: 'MR 템플릿', path: '.gitlab/merge_request_templates/MR.md', body: `<!-- 오른쪽 Reviewer 칸에서 리뷰어를, Assignee 칸에서 담당자(본인)를 꼭 지정하세요 -->

## 관련 이슈
Closes #

## 작업 내용
-

## 리뷰 포인트
- (리뷰어가 특히 봐줬으면 하는 부분)

## 체크리스트
- [ ] 리뷰어를 지정했어요
- [ ] 로컬에서 실행해 봤어요` },
  feature: { name: '기능 요청', path: '.gitlab/issue_templates/Feature.md', body: `<!-- 오른쪽 Assignee 칸에서 이 기능을 맡을 담당자를 꼭 지정하세요 -->

## 기능 설명
-

## 완료 조건
- [ ]` },
  bug: { name: '버그 · 수정 요청', path: '.gitlab/issue_templates/Bug.md', body: `<!-- 오른쪽 Assignee 칸에서 이 문제를 고칠 담당자를 꼭 지정하세요 -->

## 문제 상황
-

## 재현 방법
1.

## 기대 동작
-` },
}

const PREFIXES = [
  { tag: '[필수]', means: '이 MR에서 꼭 고쳐야 머지할 수 있는 것', ex: '[필수] 비밀번호가 평문으로 저장되고 있어요. 해시 처리해 주세요.' },
  { tag: '[질문]', means: '답을 듣고 싶은 것', ex: '[질문] 여기 예외 처리를 안 한 이유가 있나요?' },
  { tag: '[제안]', means: '고치면 좋겠는 것', ex: '[제안] 이 부분은 함수로 분리하면 읽기 더 좋을 것 같아요.' },
]

// 일하는 순서. rows의 fl = FlowLab이 알아보는 것 (없으면 그냥 약속)
const STAGES = [
  {
    id: 'gitlab', icon: Settings2, name: 'GitLab 준비', when: '프로젝트를 시작할 때 한 번',
    lead: ['개발과 관련된 소통은 전부 GitLab에서 해요.', '레포에 아래 두 가지만 해 두면 나머지 약속을 지키기 쉬워요.'],
    rows: [
      { what: '템플릿 넣기', how: ['아래 세 파일을 레포의 .gitlab/ 폴더에 넣어요.', '이슈·MR을 만들 때 고를 수 있어요.'] },
      { what: 'develop 보호하기', how: ['Settings → Repository → Protected branches에서', 'develop·main의 push 권한을 No one으로 둬요.', '그러면 MR로만 머지돼요.'] },
    ],
    templates: ['feature', 'bug', 'mr'],
  },
  {
    id: 'issue', icon: CircleDot, name: '이슈', when: '할 일이 생겼을 때',
    lead: ['새 기능도, 수정 요청도, 버그도 먼저 이슈로 만들어요.', '일은 이슈에서 시작해요.'],
    rows: [
      { what: '만들기', how: ['Create issue로 만들어요.', '템플릿(기능 요청 / 버그 · 수정 요청)을 골라요.'] },
      { what: '담당자 지정', how: ['오른쪽 Assignee 칸에 맡을 사람을 지정해요.'], fl: '담당자에게 할 일이 생겨요' },
      { what: '질문 · 요청', how: ['이슈 코멘트 맨 앞에 머리말을 붙여요.', '머리말 규칙은 MR 코멘트와 같아요.'], fl: '받는 사람에게 할 일이 생겨요' },
      { what: '답하고 닫기', how: ['답한 뒤 그 코멘트에 Reply로 "해결했어요"를 달아요.', '차례인 사람이나 코멘트를 단 사람이 달면 돼요.'], fl: '그 코멘트 항목이 닫혀요' },
      { what: '이슈 끝내기', how: ['직접 Close해요.', 'MR 본문에 Closes #이슈번호를 쓰면 머지될 때 자동으로 닫혀요.'], fl: '이슈 항목이 닫혀요' },
    ],
  },
  {
    id: 'commit', icon: GitCommitHorizontal, name: '브랜치 · 커밋', when: '작업을 시작할 때',
    lead: ['이슈에서 바로 브랜치를 만들어 작업해요.', 'develop에는 직접 올리지 않아요.'],
    rows: [
      { what: '브랜치 만들기', how: ['이슈의 Create merge request 버튼을 눌러요.', '이슈 번호가 붙은 브랜치와 Draft MR이 같이 생겨요.'], code: ['12-로그인-기능'] },
      { what: '커밋 메시지', how: ['머리말(feat · fix · refactor · docs)로 시작해요.'], code: ['feat: 로그인 API 추가', 'fix: 비밀번호 검증 오류 수정'] },
      { what: '작업 중 push', how: ['이슈 브랜치에는 자유롭게 push해요.', '아직 미완성이면 MR은 Draft로 둬요.'] },
      { what: '하지 않는 것', how: ['develop(또는 main)에 직접 push하지 않아요.', '반드시 MR로 머지해요.'], warn: true },
    ],
  },
  {
    id: 'mr', icon: GitPullRequest, name: 'MR', when: '코드를 합치고 싶을 때',
    lead: ['MR(Merge Request)은 "내 코드를 합쳐 주세요"라는 요청이에요.', '리뷰와 머지가 모두 여기서 일어나요.'],
    rows: [
      { what: '제목 · 본문', how: ['제목은 feat: · fix: · refactor:로 시작해요.', '본문은 MR 템플릿을 쓰고 Closes #이슈번호를 꼭 적어요.'] },
      { what: '리뷰 요청', how: ['오른쪽 Reviewer 칸에 리뷰어를 지정해요.', 'Draft인 동안은 요청으로 보지 않고, Ready가 되면 그때 요청돼요.'], fl: '리뷰어에게 할 일이 생겨요' },
      { what: '리뷰 통과', how: ['문제가 없으면 리뷰어가 Approve해요.'], fl: '리뷰 항목이 닫혀요' },
      { what: '수정 요청', how: ['Approve하기 어려우면 리뷰어가 머리말 코멘트를 달아요.', '이 MR에서 꼭 고칠 것은 [필수]예요.'], fl: 'MR 작성자에게 할 일이 생겨요', prefixes: true },
      { what: '고치고 답하기', how: ['고쳐서 push한 뒤 그 코멘트에 Reply로 "해결했어요"를 달아요.', 'Resolve 버튼은 쓰지 않아요.', '코멘트를 단 리뷰어가 직접 달아도 돼요.'], fl: '그 코멘트 항목이 닫혀요' },
      { what: '작업 완료', how: ['템플릿과 Closes #이 있는지 확인해요.', 'Mark as ready를 눌러요.'] },
      { what: '머지 대기', how: ['Ready 상태에서 리뷰어가 Approve하면 머지할 차례예요.'], fl: '승인한 리뷰어에게 할 일이 생겨요' },
      { what: '머지', how: ['누군가 Merge해요.', 'Closes #로 연결된 이슈도 자동으로 닫혀요.'], fl: '머지 · 리뷰 항목이 닫혀요' },
      { what: '머지하지 않고 닫기', how: ['Close merge request를 눌러요.'], fl: '그 MR의 항목이 전부 닫혀요' },
    ],
    draft: true,
    templates: ['mr'],
  },
]

// 복사: 실패해도(권한·http) 화면은 그대로. 버튼 글자로만 알린다
const copied = ref('')
async function copy(key, text) {
  try {
    await navigator.clipboard.writeText(text)
    copied.value = key
    setTimeout(() => { if (copied.value === key) copied.value = '' }, 1600)
  } catch { copied.value = '' }
}
const tplPick = ref({ gitlab: 'feature', mr: 'mr' })

const embedded = useRoute().path.startsWith('/app')
const loggedIn = ref(api.useMock)
const active = ref(STAGES[0].id)
let observer
onMounted(async () => {
  if (!api.useMock) { try { await api.me(); loggedIn.value = true } catch { loggedIn.value = false } }
  observer = new IntersectionObserver((entries) => {
    const seen = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
    if (seen.length) active.value = seen[0].target.id
  }, { rootMargin: '-15% 0px -70% 0px' })
  STAGES.forEach((s) => { const el = document.getElementById(s.id); if (el) observer.observe(el) })
})
onUnmounted(() => observer?.disconnect())
const smooth = () => (matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth')
const toTop = () => window.scrollTo({ top: 0, behavior: smooth() })
function jump(id) {
  document.getElementById(id)?.scrollIntoView({ behavior: smooth() })
  active.value = id
}
</script>

<template>
  <div class="conv" :class="{ embedded }">
    <header v-if="!embedded" class="top">
      <nav class="crumbs" aria-label="위치">
        <RouterLink to="/" class="brand" title="첫 화면"><LogoMark :size="20" /><span class="logo">FlowLab</span></RouterLink>
        <span class="bar" aria-hidden="true"></span>
        <a href="#top" class="sep" @click.prevent="toTop">협업 컨벤션</a>
      </nav>
      <div class="right">
        <RouterLink to="/guide" class="app-btn">가이드</RouterLink>
        <RouterLink :to="loggedIn ? '/app' : '/login'" class="app-btn primary">{{ loggedIn ? '나의 현황' : '로그인' }}</RouterLink>
      </div>
    </header>

    <section class="hero wrap">
      <h1>팀 협업 컨벤션</h1>
      <!-- 순서 한눈에: 누르면 그 단계로 -->
      <ol v-if="!embedded" class="road" aria-label="일하는 순서">
        <li v-for="(s, i) in STAGES" :key="s.id">
          <a :href="`#${s.id}`" @click.prevent="jump(s.id)">
            <span class="ri"><component :is="s.icon" :size="18" :stroke-width="1.75" /></span>
            <span class="rt"><small>{{ i + 1 }}</small><b>{{ s.name }}</b><em>{{ s.when }}</em></span>
          </a>
        </li>
      </ol>
    </section>

    <div class="body wrap">
      <nav class="toc" aria-label="컨벤션 목차">
        <a v-for="(s, i) in STAGES" :key="s.id" :href="`#${s.id}`" :class="{ on: active === s.id }" @click.prevent="jump(s.id)"><span class="tn">{{ i + 1 }}</span>{{ s.name }}</a>
      </nav>

      <component :is="embedded ? 'div' : 'main'" class="content">
        <section v-for="(s, i) in STAGES" :id="s.id" :key="s.id" class="stage" :class="{ last: i === STAGES.length - 1 }">
          <div class="node" aria-hidden="true"><component :is="s.icon" :size="18" :stroke-width="1.75" /></div>
          <div class="sbody">
            <p class="step">{{ i + 1 }}단계 · {{ s.when }}</p>
            <h2>{{ s.name }}</h2>
            <p class="sub lines"><span v-for="l in s.lead" :key="l">{{ l }}</span></p>

            <ol class="rows">
              <li v-for="r in s.rows" :key="r.what" :class="{ warn: r.warn }">
                <span class="what">{{ r.what }}</span>
                <div class="how">
                  <p class="lines"><span v-for="l in r.how" :key="l">{{ l }}</span></p>
                  <p v-if="r.code" class="codes"><code v-for="c in r.code" :key="c">{{ c }}</code></p>
                  <ul v-if="r.prefixes" class="prefixes">
                    <li v-for="p in PREFIXES" :key="p.tag">
                      <code class="tag">{{ p.tag }}</code>
                      <div><b>{{ p.means }}</b><span class="ex">{{ p.ex }}</span></div>
                    </li>
                  </ul>
                </div>
                <span class="fl"><template v-if="r.fl"><LogoMark :size="13" />{{ r.fl }}</template></span>
              </li>
            </ol>

            <div v-if="s.draft" class="note">
              <h3>Draft와 Ready는 언제 바꾸나요?</h3>
              <ul>
                <li><b>이슈의 Create merge request로 만들면</b> 처음부터 Draft예요. 다 끝나면 Mark as ready를 눌러요.</li>
                <li><b>작업을 다 끝내고 MR을 따로 만들면</b> Draft를 체크하지 않고 만들어요.</li>
                <li><b>Draft인 동안은 리뷰어 지정도, 머리말 코멘트도 할 일로 만들지 않아요.</b></li>
                <li>작업 중이라 알림도 안 가요. Mark as ready를 누르면 그때부터 알아봐요.</li>
              </ul>
            </div>

            <div v-if="s.templates" class="tpl">
              <div class="ttabs" role="tablist" :aria-label="`${s.name} 템플릿`">
                <button v-for="k in s.templates" :key="k" role="tab" :aria-selected="tplPick[s.id] === k" :class="{ on: tplPick[s.id] === k }" @click="tplPick[s.id] = k">
                  {{ TEMPLATES[k].name }}
                </button>
              </div>
              <div class="tbody" role="tabpanel">
                <div class="thead"><code>{{ TEMPLATES[tplPick[s.id]].path }}</code>
                  <button class="app-btn sm" @click="copy(`${s.id}-${tplPick[s.id]}`, TEMPLATES[tplPick[s.id]].body)">
                    <Check v-if="copied === `${s.id}-${tplPick[s.id]}`" :size="14" :stroke-width="2" /><Copy v-else :size="14" :stroke-width="1.75" />{{ copied === `${s.id}-${tplPick[s.id]}` ? '복사했어요' : '복사' }}
                  </button>
                </div>
                <pre>{{ TEMPLATES[tplPick[s.id]].body }}</pre>
              </div>
            </div>
          </div>
        </section>

        <div class="end">
          <p>FlowLab 화면은 어떻게 쓰는지 궁금하면</p>
          <RouterLink :to="embedded ? '/app/guide' : '/guide'" class="app-btn primary">가이드 보기</RouterLink>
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
/* 가이드(/guide)와 같은 틀 · 토큰 */
.conv { background: var(--canvas); color: var(--ink); min-height: 100vh; word-break: keep-all; overflow-wrap: break-word; } /* 한국어를 낱말 단위로 줄바꿈 */
.lines > span { display: block; } /* 문장마다 한 줄 */
.wrap { width: min(1180px, calc(100% - 48px)); margin-left: auto; margin-right: auto; }
/* 한글은 고정폭 대체 글꼴(굴림체 등) 대신 본문 글꼴로 */
code { font-family: 'Geist Mono Variable', ui-monospace, Menlo, 'SUIT Variable', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif; font-size: .86em; background: var(--panel); border: 1px solid var(--hair); border-radius: 5px; padding: 1px 5px; }

.top { position: sticky; top: 0; z-index: 10; display: flex; align-items: center; justify-content: space-between; padding: 12px 40px;
  background: rgba(253, 253, 252, .9); backdrop-filter: blur(10px); border-bottom: 1px solid var(--hair); }
.crumbs { display: flex; align-items: center; gap: 4px; }
.brand { display: inline-flex; align-items: center; gap: 9px; text-decoration: none; color: var(--ink); font-size: 16px; }
.brand .logo, .foot .logo { font-family: var(--logo); font-weight: 700; letter-spacing: -0.03em; }
.crumbs .brand { padding: 6px 8px; margin-left: -8px; border-radius: 8px; }
.crumbs .brand:hover, .crumbs .sep:hover { background: var(--hover); }
.crumbs .bar { width: 1px; height: 18px; background: var(--edge); }
.crumbs .sep { padding: 6px 10px; border-radius: 8px; text-decoration: none; font-size: 16px; color: var(--ink-2); }
.right { display: flex; gap: 8px; }
.brand.sm { font-size: 13.5px; gap: 7px; }

.hero { padding: 80px 0 56px; }
.hero h1 { margin: 0; font-family: var(--title); font-weight: var(--title-weight); font-size: clamp(34px, 4.6vw, 52px); letter-spacing: -0.035em; }

/* 순서 한눈에 */
.road { list-style: none; padding: 0; margin: 36px 0 0; display: grid; grid-template-columns: repeat(4, 1fr); gap: 0; position: relative; }
.road li { position: relative; }
.road li:not(:last-child)::after { content: ''; position: absolute; top: 31px; left: 58px; right: 6px; height: 1px; background: var(--edge); }
.road a { display: flex; align-items: flex-start; gap: 12px; padding: 12px; border-radius: 14px; text-decoration: none; color: var(--ink); position: relative; z-index: 1; }
.road a:hover { background: var(--hover); }
.ri { flex: none; width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; background: #fff; border: 1px solid var(--edge); }
.rt { display: flex; flex-direction: column; gap: 1px; padding-top: 1px; background: var(--canvas); padding-right: 8px; }
.road a:hover .rt { background: transparent; }
.rt small { font-size: 12px; color: var(--ink-3); }
.rt b { font-size: 16px; font-weight: 600; }
.rt em { font-style: normal; font-size: 13px; color: var(--ink-2); }

.body { display: grid; grid-template-columns: 180px minmax(0, 1fr); gap: 56px; padding-bottom: 80px; }
.toc { position: sticky; top: 84px; align-self: start; display: flex; flex-direction: column; gap: 1px; }
.toc a { display: flex; align-items: center; gap: 10px; padding: 7px 10px; border-radius: 8px; text-decoration: none; font-size: 14px; color: var(--ink-3); }
.toc a:hover { color: var(--ink); background: var(--hover); }
.toc a.on { color: var(--ink); background: var(--panel); font-weight: 550; }
.tn { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; font-size: 11.5px; border: 1px solid var(--edge); background: #fff; }
.toc a.on .tn { background: var(--ink); color: #fff; border-color: var(--ink); }
.content { min-width: 0; max-width: 980px; }

/* 단계: 왼쪽 세로줄로 이어진다 */
.stage { display: grid; grid-template-columns: 44px minmax(0, 1fr); gap: 20px; position: relative; padding-bottom: 72px; scroll-margin-top: 84px; }
.stage:not(.last)::before { content: ''; position: absolute; left: 21px; top: 48px; bottom: 8px; width: 1px; background: var(--edge); }
.node { width: 44px; height: 44px; border-radius: 14px; display: grid; place-items: center; background: var(--ink); color: #fff; }
.sbody { min-width: 0; padding-top: 2px; }
.step { margin: 0 0 4px; font-size: 13px; color: var(--ink-3); }
h2 { margin: 0 0 8px; font-family: var(--title); font-weight: var(--title-weight); font-size: 26px; letter-spacing: -0.025em; }
h3 { margin: 0 0 10px; font-size: 15.5px; font-family: var(--title); font-weight: var(--title-weight); }
.sub { margin: 0 0 20px; font-size: 15.5px; line-height: 1.7; color: var(--ink-2); }

.rows { list-style: none; margin: 0; padding: 0; border: 1px solid var(--hair); border-radius: 14px; background: #fff; }
.rows > li { display: grid; grid-template-columns: 130px minmax(0, 1fr) 220px; gap: 16px; padding: 14px 18px; border-top: 1px solid var(--hair); align-items: start; }
.rows > li:first-child { border-top: 0; }
.rows > li.warn { background: var(--wait-bg); }
.what { font-size: 14.5px; font-weight: 600; padding-top: 1px; }
.how p { margin: 0; font-size: 14.5px; line-height: 1.65; color: var(--ink-2); }
.codes { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px !important; }
.fl { white-space: nowrap; display: inline-flex; align-items: flex-start; gap: 6px; font-size: 13px; font-weight: 550; color: var(--ink); line-height: 1.5; }
.fl :deep(svg) { flex: none; margin-top: 3px; }

.prefixes { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 6px; }
.prefixes li { display: grid; grid-template-columns: 58px minmax(0, 1fr); gap: 12px; align-items: center; padding: 10px 12px; border-radius: 10px; background: var(--panel); }
.prefixes .tag { font-family: var(--sans); font-weight: 600; font-size: 13px; text-align: center; padding: 3px 0; background: #fdf1d6; border-color: #f1e2bd; color: #7a5410; }
.prefixes b { display: block; font-size: 14px; font-weight: 600; }
.prefixes .ex { display: block; margin-top: 2px; font-size: 13.5px; color: var(--ink-2); }
.app-btn.sm { height: 30px; padding: 0 12px; font-size: 13px; gap: 6px; background: #fff; }

.note { margin-top: 12px; padding: 18px 20px; border-radius: 14px; background: var(--panel); }
.note ul { margin: 0; padding-left: 18px; }
.note li { font-size: 14.5px; line-height: 1.75; color: var(--ink-2); }
.note li b { color: var(--ink); }

.tpl { margin-top: 12px; border: 1px solid var(--hair); border-radius: 14px; background: #fff; overflow: hidden; }
.ttabs { display: flex; gap: 4px; padding: 8px; background: var(--panel); border-bottom: 1px solid var(--hair); flex-wrap: wrap; }
.ttabs button { padding: 7px 12px; border-radius: 8px; border: 0; background: transparent; color: var(--ink-2); font-size: 13.5px; }
.ttabs button:hover { background: var(--hover); }
.ttabs button.on { background: #fff; color: var(--ink); font-weight: 550; box-shadow: 0 0 0 1px var(--hair); }
.thead { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 14px; border-bottom: 1px solid var(--hair); }
.tbody pre { margin: 0; padding: 16px 18px; font: 13px/1.7 var(--mono); white-space: pre-wrap; color: var(--ink); background: #fcfcfb; }

.end { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 22px 24px; border-radius: 16px; background: var(--panel); }
.end p { margin: 0; font-weight: 550; }
.foot { display: flex; justify-content: space-between; padding: 24px 0 40px; border-top: 1px solid var(--hair); font-size: 13px; color: var(--ink-3); }

@media (max-width: 960px) {
  .top { padding: 10px 18px; }
  .right .app-btn:not(.primary) { display: none; }
  .hero { padding: 48px 0 32px; }
  .road { grid-template-columns: 1fr 1fr; }
  .road li::after { display: none; }
  .body { grid-template-columns: 1fr; gap: 0; }
  .toc { display: none; }
  .stage { grid-template-columns: 1fr; gap: 10px; }
  .stage::before { display: none; }
  .rows > li { grid-template-columns: 1fr; gap: 6px; }
  .prefixes li { grid-template-columns: 52px 1fr; }
  .end { flex-direction: column; align-items: flex-start; }
}

/* 앱 사이드바에서 열었을 때: 가이드(/app/guide)와 같은 제목·가로 목차 */
.embedded { min-height: 0; }
.embedded .wrap { width: 100%; max-width: 1680px; }
.embedded .hero { padding: 0 0 20px; }
.embedded .hero h1 { font-size: 44px; line-height: 1.18; letter-spacing: -0.02em; }
.embedded .body { display: block; padding-bottom: 0; }
.embedded .toc { top: 0; z-index: 5; display: flex; flex-direction: row; gap: 28px; margin-bottom: 40px; background: var(--canvas); border-bottom: 1px solid var(--hair); overflow-x: auto; scrollbar-width: none; }
.embedded .toc a { flex: none; padding: 14px 2px 12px; border-bottom: 2px solid transparent; border-radius: 0; font-size: 15px; font-weight: 400; white-space: nowrap; }
.embedded .toc a:hover { background: none; color: var(--ink-2); }
.embedded .toc a.on { background: none; color: var(--ink); border-bottom-color: var(--ink); }
.embedded .tn { display: none; }
.embedded .content { max-width: none; }
.embedded .stage { scroll-margin-top: 76px; }
@media (max-width: 900px) {
  .embedded .hero { padding: 0 0 12px; }
  .embedded .hero h1 { font-size: 32px; }
  .embedded .toc { position: static; gap: 20px; margin-bottom: 28px; }
}
</style>
