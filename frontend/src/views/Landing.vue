<script setup>
// 첫 화면. 스크롤로 진행하는 인트로: 양쪽 점(요청을 주고받는 두 사람)에서 음파가 뻗어 나와 가운데서 이어지고,
// 이어진 점에서 은은한 색 배경이 번지듯 퍼지며 메인 화면(제목 + 카드 3개)이 열리고, 다 열리면 배경이 하얘진다.
//   0    양쪽 점만
//   0.50 두 음파가 가운데서 만남 (점이 반짝)
//   0.92 메인 화면이 다 열림 → 1까지 배경이 하얗게 바뀐 뒤 아래로 홈페이지가 이어진다
// 스크롤 진행도(p)로 그린다. 스크롤을 올리면 거꾸로 돌아간다.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, setProjectId } from '../api.js'
import { ChevronDown } from 'lucide-vue-next'
import LogoMark from '../components/LogoMark.vue'
import { KINDS } from '../kinds.js'

const intro = ref(null)
const track = ref(null) // 인트로가 진행되는 스크롤 거리
const p = ref(0) // 0~1
const page = ref(null)
const z = ref(1) // 화면 배율. CSS의 --z를 읽는다 (데스크톱 0.75, 휴대폰 1)
const vw = ref(document.documentElement.clientWidth) // 아래 그림 좌표는 배율을 적용하기 전 크기로 계산한다
const vh = ref(window.innerHeight)
const entered = ref(false) // 처음 점이 나타나는 애니메이션

function onScroll() {
  const el = intro.value
  if (!el) return
  const total = track.value.offsetHeight
  p.value = Math.min(1, Math.max(0, -el.getBoundingClientRect().top / total))
}
function onResize() {
  z.value = Number(getComputedStyle(page.value).getPropertyValue('--z')) || 1
  vw.value = document.documentElement.clientWidth / z.value
  vh.value = window.innerHeight / z.value
  onScroll()
}
let raf = 0
const tick = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(onScroll) }
onMounted(() => {
  window.addEventListener('scroll', tick, { passive: true })
  window.addEventListener('resize', onResize)
  onResize()
  requestAnimationFrame(() => (entered.value = true))
})
onUnmounted(() => {
  window.removeEventListener('scroll', tick)
  window.removeEventListener('resize', onResize)
  cancelAnimationFrame(raf)
})

const clamp = (t) => Math.min(1, Math.max(0, t))
const ease = (t) => t * t * (3 - 2 * t) // smoothstep
const seg = (a, b) => ease(clamp((p.value - a) / (b - a)))

// 음파 모양: 양 끝은 잔잔하고 가운데로 갈수록 크게, 굵기가 고르지 않게 (말소리처럼)
const geom = computed(() => {
  const W = vw.value, H = vh.value
  const left = W * 0.12, right = W * 0.88, mid = H / 2
  const amp = Math.min(H * 0.26, 230)
  const N = 240
  const pts = []
  for (let n = 0; n <= N; n++) {
    const t = n / N
    const env = Math.pow(Math.sin(Math.PI * t), 1.6) * (0.55 + 0.45 * Math.abs(Math.sin(2.6 * Math.PI * t + 0.6)))
    const y = mid - amp * env * Math.sin(2 * Math.PI * 7 * t) // 정수 주기 → t=0.5(가운데)에서 정확히 중심선을 지나서 두 선이 그 점에서 만난다
    pts.push([left + (right - left) * t, y])
  }
  const path = (arr) => 'M' + arr.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(' L')
  const half = Math.floor(N / 2)
  return {
    W, H, left, right, mid, cx: (left + right) / 2,
    leftPath: path(pts.slice(0, half + 1)), // 왼쪽 점 → 가운데
    rightPath: path(pts.slice(half).reverse()), // 오른쪽 점 → 가운데
    R: (Math.hypot(W, H) / 2 + 20) / 0.55, // 선명한 안쪽(55%)이 화면을 다 덮는 반경
  }
})

const grow = computed(() => seg(0.04, 0.5)) // 음파가 뻗는 정도
const met = computed(() => p.value >= 0.49) // 두 음파가 만남
// 이어진 점에서 경계 없이 번지듯 열림: 가운데는 선명, 바깥 45%는 서서히 투명
const revealMain = computed(() => {
  if (open.value <= 0) return { visibility: 'hidden' } // 열리기 전에는 눌리거나 초점이 가지 않게
  if (open.value >= 1) return {}
  const r = Math.max(ease(open.value) * geom.value.R, 0.1) // 천천히 시작해 빨라졌다 부드럽게 끝
  const m = `radial-gradient(circle at ${geom.value.cx}px ${geom.value.mid}px, #000 ${r * 0.55}px, transparent ${r}px)`
  return { maskImage: m, WebkitMaskImage: m }
})
const content = computed(() => ({ opacity: seg(0.66, 0.78) })) // 배경이 먼저 퍼지고 제목·카드가 뒤따라 떠오른다
const sky = computed(() => ({ opacity: 1 - seg(0.88, 1) })) // 다 열리면 색 배경이 걷히고 하얀 바탕이 남는다
const open = computed(() => seg(0.55, 0.92)) // 가운데서 화면이 열리는 정도
const fade = (from, to) => 1 - seg(from, to)
// 이미 로그인돼 있으면(세션 쿠키 유효) 시작하기·로그인 대신 바로 앱으로
const loggedIn = ref(api.useMock)
// 마무리의 [프로젝트 선택]: 내가 팀원인 프로젝트를 고르면 그 프로젝트의 나의 현황으로 간다. 로그인 전이면 로그인부터
const projects = ref([])
const projMenu = ref(false)
async function loadProjects() {
  try { projects.value = (await api.projects()).projects || [] } catch { projects.value = [] }
}
function closeProjMenu(e) { if (!e.target.closest?.('.projpick')) projMenu.value = false }
function projKey(e) { if (e.key === 'Escape') projMenu.value = false }
onMounted(() => { document.addEventListener('click', closeProjMenu); document.addEventListener('keydown', projKey) })
onUnmounted(() => { document.removeEventListener('click', closeProjMenu); document.removeEventListener('keydown', projKey) })
onMounted(async () => {
  if (!api.useMock) { try { await api.me(); loggedIn.value = true } catch { loggedIn.value = false } }
  if (loggedIn.value) await loadProjects()
})
const start = computed(() => (loggedIn.value ? '/app' : '/login'))
async function logout() {
  await api.logout().catch(() => {})
  loggedIn.value = false
}

// 감지 섹션: MVP 5가지와 지금까지 기다린 시간 예시. 24시간이 지나면 점이 빨간색, 아니면 초록색
const OPENS = {
  review: '리뷰어 지정', comment: 'MR에 [필수]·[질문]·[제안] 코멘트', issue_comment: '이슈에 [필수]·[질문]·[제안] 코멘트',
  merge: 'Ready + Approve', issue: '담당자 지정',
}
const WAITED = { review: 5, comment: 26, issue_comment: 2, merge: 18, issue: 96 } // 시간 단위
const waitText = (h) => (h >= 48 ? `${Math.floor(h / 24)}일` : `${h}시간`)
const kinds = Object.keys(OPENS).map((k) => ({ k, label: KINDS[k].label, opens: OPENS[k], wait: waitText(WAITED[k]), late: WAITED[k] >= 24 }))

// 추천 섹션: 화면을 설명하는 예시
const similar = [
  { where: 'MR !4 코멘트', title: '토큰 만료 시 재로그인 처리', state: '해결됨', tag: 'ok' },
  { where: 'MR !5', title: '로그인 세션 유지 추가', state: '머지됨', tag: 'ok' },
  { where: '이슈 #9', title: '로그인 만료 기준 정하기', state: '열림', tag: 'wait' },
]
</script>

<template>
  <div ref="page" class="page">
    <!-- 스크롤 인트로: 점·음파 화면과 메인 화면이 같은 자리에 겹쳐 고정되고, 끝의 track 길이만큼 스크롤하면 풀린다 -->
    <section ref="intro" class="intro">
      <div class="sticky" :style="{ visibility: open >= 1 ? 'hidden' : 'visible' }"> <!-- 다 열리면 숨긴다: 메인 화면이 올라간 자리에 비치지 않게 -->
        <header class="nav" :style="{ opacity: fade(0.45, 0.62), pointerEvents: p > 0.6 ? 'none' : 'auto' }">
          <RouterLink to="/" class="brand"><LogoMark :size="20" /><span>FlowLab</span></RouterLink>
          <div class="right">
            <button v-if="loggedIn && !api.useMock" class="btn" @click="logout">로그아웃</button>
            <RouterLink :to="start" class="btn primary">{{ loggedIn ? '나의 현황' : '로그인' }}</RouterLink>
          </div>
        </header>

        <!-- 두 점과 음파 -->
        <svg class="wave" :class="{ entered }" :viewBox="`0 0 ${geom.W} ${geom.H}`" :style="{ opacity: 1 - open * 0.9 }">
          <defs>
            <linearGradient id="wg" gradientUnits="userSpaceOnUse" :x1="geom.left" :x2="geom.right" y1="0" y2="0">
              <stop offset="0" stop-color="#b98fb3" /><stop offset=".5" stop-color="#545250" /><stop offset="1" stop-color="#6fa1a4" />
            </linearGradient>
          </defs>
          <path :d="geom.leftPath" pathLength="1" class="line" :style="{ strokeDashoffset: 1 - grow }" />
          <path :d="geom.rightPath" pathLength="1" class="line" :style="{ strokeDashoffset: 1 - grow }" />
          <g class="dot l"><circle :cx="geom.left" :cy="geom.mid" r="16" class="halo" /><circle :cx="geom.left" :cy="geom.mid" r="7" /></g>
          <g class="dot r"><circle :cx="geom.right" :cy="geom.mid" r="16" class="halo" /><circle :cx="geom.right" :cy="geom.mid" r="7" /></g>
        </svg>


        <p class="hint" :style="{ opacity: fade(0.02, 0.12) }">스크롤해서 시작하기 <span>↓</span></p>
      </div>

      <!-- 메인 화면: 제목 + 카드 3개가 한 화면에 꽉 찬다 -->
      <div class="main" :style="revealMain">
        <div v-if="open > 0 && p < 1" class="sky" :style="sky" aria-hidden="true"><i class="a"></i><i class="b"></i><i class="c"></i><i class="d"></i><div class="grain"></div></div>
        <!-- 히어로 -->
        <section class="hero dots" :style="content">
          <span class="tile t1"><b>리뷰</b><small>!7</small></span>
          <span class="tile t2"><b>[질문]</b><small>코멘트</small></span>
          <span class="tile t3"><b>#16</b><small>이슈 코멘트</small></span>
          <span class="tile t4"><b>#18</b><small>이슈 처리</small></span>
          <span class="tile t5"><b>!6</b><small>merge 대기</small></span>
          <h1 class="display"><span class="name">FlowLab</span>놓친 요청 없이, <span class="brush">끊김 없는 협업</span></h1>
          <div class="cta">
            <RouterLink :to="start" class="btn primary">{{ loggedIn ? '나의 현황' : '로그인' }}</RouterLink>
            <RouterLink :to="loggedIn ? '/app/guide' : '/guide'" class="btn">가이드</RouterLink>
          </div>
        </section>

        <!-- 세 가지 시선 -->
        <section class="cards wrap" :style="content">
          <article class="card">
            <h3>나의 현황</h3>
            <p>내가 주고받은 업무를 유형별로 확인하고 관리해요.</p>
            <RouterLink :to="start" class="more" aria-label="나의 현황 바로가기">바로가기 <span>→</span></RouterLink>
          </article>
          <article class="card">
            <h3>팀 현황</h3>
            <p>팀원별 업무 현황과 팀 전체의 협업 흐름을 한눈에 확인해요.</p>
            <RouterLink :to="loggedIn ? '/app/team' : '/login?next=/app/team'" class="more" aria-label="팀 현황 바로가기">바로가기 <span>→</span></RouterLink>
          </article>
          <article class="card">
            <h3>설정</h3>
            <p>팀원을 연결하고 업무 감지 및 알림 기준을 설정해요.</p>
            <RouterLink :to="loggedIn ? '/app/settings' : '/login?next=/app/settings'" class="more" aria-label="설정 바로가기">바로가기 <span>→</span></RouterLink>
          </article>
        </section>
      </div>
      <div ref="track" class="track" aria-hidden="true"></div>
    </section>

    <!-- 감지 -->
    <section id="detect" class="feature wrap">
      <div class="copy">
        <h2 class="display">컨벤션 기반<br />요청 감지</h2>
        <p class="desc">정해진 작성 규칙에 따라 요청을 보내면 서비스에서 자동으로 감지할 수 있어요.</p>
        <RouterLink :to="loggedIn ? '/app/convention' : '/convention'" class="btn guide">컨벤션 확인하러 가기</RouterLink>
      </div>
      <div class="visual">
        <div class="ktable">
          <div class="winbar" aria-hidden="true"><i></i><i></i><i></i></div>
          <div class="khead"><span>종류</span><span>내용</span><span>대기</span></div>
          <div v-for="r in kinds" :key="r.k" class="krow" :class="{ late: r.late }">
            <span class="kname"><i></i>{{ r.label }}</span><span class="kopen">{{ r.opens }}</span><span class="kwait">{{ r.wait }}</span>
          </div>
        </div>
      </div>
    </section>

    <!-- 알림 -->
    <section class="feature wrap flip">
      <div class="copy">
        <h2 class="display">응답 지연 알림</h2>
        <p class="desc">설정한 응답 대기 시간이 지나도록 처리되지 않은 요청은 Mattermost로 알림을 보내드려요.</p>
      </div>
      <div class="visual">
        <div class="win">
          <div class="winbar" aria-hidden="true"><i></i><i></i><i></i></div>
          <ol class="timeline">
            <li><time>15일 00:00</time><b>은아</b>가 MR !7 리뷰어로 <b>성현</b> 지정<span class="tag wait">대기</span></li>
            <li><time>+24시간</time>반응 없음 · 타이머가 울림<span class="tag gap">정체</span></li>
            <li><time>16일 00:00</time>성현에게 MM 알림<span class="tag note">알림</span></li>
            <li><time>16일 01:00</time>성현이 Approve · 항목 닫힘<span class="tag ok">해결</span></li>
          </ol>
        </div>
      </div>
    </section>

    <!-- 추천 -->
    <section class="feature wrap">
      <div class="copy">
        <h2 class="display">비슷한 요청 추천</h2>
        <p class="desc">현재 요청과 비슷한 과거 요청을 찾아드려요. 이전 해결 사례를 참고해 문제 해결의 실마리를 얻어보세요.</p>
      </div>
      <div class="visual">
        <div class="win">
          <div class="winbar" aria-hidden="true"><i></i><i></i><i></i></div>
          <div class="ask"><small>MR !7 코멘트</small><p><b>[질문]</b> 토큰 만료 처리는 어디에서 하나요?</p></div>
          <p class="vlabel">비슷한 요청 추천</p>
          <ul class="vlist">
            <li v-for="d in similar" :key="d.where"><small>{{ d.where }}</small><span>{{ d.title }}</span><span class="tag" :class="d.tag">{{ d.state }}</span></li>
          </ul>
        </div>
      </div>
    </section>

    <!-- 작성 -->
    <section class="feature wrap flip">
      <div class="copy">
        <h2 class="display">MR 메시지 작성<span class="ai">AI</span></h2>
        <p class="desc">쌓인 Push 내역의 커밋 메시지와 코드 변경 사항을 AI가 분석해 MR 메시지를 자동으로 작성해드려요.</p>
      </div>
      <div class="visual">
        <div class="win">
          <div class="winbar" aria-hidden="true"><i></i><i></i><i></i></div>
          <p class="vlabel">feature/12-login · 커밋 2개</p>
          <ul class="vlist">
            <li><span>feat: 로그인 화면 추가</span></li>
            <li><span>fix: 토큰 만료 시 다시 로그인</span></li>
          </ul>
          <p class="vlabel">AI 초안</p>
          <div class="draft">
            <b>feat: 로그인 기능 추가 (#12)</b>
            <p>로그인 화면을 추가했어요.<span class="tag wait">커밋</span></p>
            <p>토큰이 만료되면 다시 로그인하도록 했어요.<span class="tag wait">커밋</span></p>
            <p>로그인 기능 이슈를 해결해요.<span class="tag wait">이슈 #12</span></p>
          </div>
        </div>
      </div>
    </section>

    <!-- 마무리 -->
    <section class="closing dots">
      <h2 class="display">끊김 없는 협업,<br /><span class="brush">오늘 MR부터</span></h2>
      <div class="cta">
        <RouterLink v-if="!projects.length" :to="loggedIn ? '/app' : '/login?next=/app'" class="btn primary">프로젝트 선택</RouterLink>
        <div v-else class="projpick">
          <button class="btn primary" aria-haspopup="listbox" :aria-expanded="projMenu" @click="projMenu = !projMenu">
            프로젝트 선택 <ChevronDown :size="15" :stroke-width="1.75" />
          </button>
          <div v-if="projMenu" class="projmenu" role="listbox" aria-label="프로젝트 고르기">
            <RouterLink v-for="r in projects" :key="r.project_id" to="/app" role="option" @click="setProjectId(r.project_id)">
              <b>{{ r.name }}</b><small>{{ r.path }}</small>
            </RouterLink>
          </div>
        </div>
      </div>
    </section>

    <footer class="foot wrap">
      <span class="brand"><LogoMark :size="16" /><span>FlowLab</span></span>
      <span>SSAFY 16기 1학기 최종 관통 프로젝트</span>
      <span class="team">SSAFY 16기 대전캠퍼스 · 김성현 · 조은아</span>
    </footer>
  </div>
</template>

<style scoped>
.page { background: var(--bg); --z: .75; } /* 첫 화면 배율. 브라우저 100%에서 이 비율로 줄여 보여준다 (휴대폰은 아래에서 1) */
.sticky, .main, .feature, .closing, .foot { zoom: var(--z); } /* .intro·.track은 스크롤 거리를 재는 틀이라 뺀다. 이 안에서 vh·vw는 --z로 나눠 쓴다 */
.wrap { width: min(1180px, calc(100% - 48px)); margin-left: auto; margin-right: auto; }

/* ---- 스크롤 인트로 ---- */
.intro { position: relative; }
.track { height: 300vh; }
.main { position: sticky; top: 0; z-index: 1; background: var(--canvas); min-height: calc(100vh / var(--z));
  display: flex; flex-direction: column; padding-bottom: clamp(24px, 5vh, 56px); box-sizing: border-box; } /* 제목 + 카드 3개가 한 화면에 꽉 차게 */
.sticky { position: sticky; top: 0; height: calc(100vh / var(--z)); margin-bottom: calc(-100vh / var(--z)); /* 메인 화면이 같은 자리에 겹치게 */ overflow: hidden; display: flex; align-items: center; justify-content: center; }
.nav { position: absolute; top: 0; left: 0; right: 0; z-index: 3; display: grid; grid-template-columns: auto 1fr; align-items: center; padding: 18px 48px; }
.brand { display: inline-flex; align-items: center; gap: 10px; text-decoration: none; font-weight: 700; font-size: 19px; color: var(--head); letter-spacing: -0.03em; }
.right { display: flex; justify-content: flex-end; align-items: center; gap: 8px; }

.wave { position: absolute; inset: 0; width: 100%; height: 100%; }
.line { fill: none; stroke: url(#wg); stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round; stroke-dasharray: 1 1; }
.dot { fill: var(--head); transform-box: fill-box; transform-origin: center; transform: scale(0); }
.dot .halo { fill: none; stroke: var(--head); stroke-width: 1.2; opacity: .35; }
.dot.l { fill: #b98fb3; } .dot.l .halo { stroke: #b98fb3; }
.dot.r { fill: #6fa1a4; } .dot.r .halo { stroke: #6fa1a4; }
.wave.entered .dot { transform: scale(1); transition: transform .6s cubic-bezier(.2, 1.4, .4, 1); }
.wave.entered .dot.r { transition-delay: .15s; }
.wave.entered .halo { animation: ping 2.4s ease-out infinite; transform-box: fill-box; transform-origin: center; }
@keyframes ping { 0% { transform: scale(.6); opacity: .5; } 80%, 100% { transform: scale(1.9); opacity: 0; } }
/* 퍼지며 열리는 동안의 배경. 다 열리면 투명해진다 */
.sky { position: absolute; top: 0; left: 0; right: 0; height: calc(100vh / var(--z)); z-index: -1; overflow: hidden; pointer-events: none; background: linear-gradient(175deg, #fdfdfc 0%, #f7f5f0 55%, #f1efe8 100%); }
/* 색은 화면 끝까지 가지 않고 안쪽에서만 퍼진다: 가장자리(좌우 6~8%, 위아래 3~4%)에 닿기 전에 흰 바탕으로 사라진다 */
.sky { --fx: linear-gradient(90deg, transparent 6%, rgb(0 0 0 / .16) 10%, rgb(0 0 0 / .5) 16%, rgb(0 0 0 / .84) 22%, #000 27%, #000 71%, rgb(0 0 0 / .84) 76%, rgb(0 0 0 / .5) 82%, rgb(0 0 0 / .16) 88%, transparent 92%);
  --fy: linear-gradient(180deg, transparent 4%, rgb(0 0 0 / .16) 8%, rgb(0 0 0 / .5) 14%, rgb(0 0 0 / .84) 20%, #000 25%, #000 76%, rgb(0 0 0 / .84) 81%, rgb(0 0 0 / .5) 87%, rgb(0 0 0 / .16) 93%, transparent 97%);
  -webkit-mask-image: var(--fx), var(--fy); mask-image: var(--fx), var(--fy); -webkit-mask-composite: source-in; mask-composite: intersect; }
.sky i { position: absolute; border-radius: 50%; filter: blur(60px); opacity: .85; }
.sky .a { width: 48%; height: 60%; left: -8%; top: -12%; background: radial-gradient(circle, #f3dccf 0%, transparent 70%); animation: drift1 22s ease-in-out infinite alternate; }
.sky .b { width: 42%; height: 55%; right: -6%; top: -10%; background: radial-gradient(circle, #eef0ea 0%, transparent 70%); animation: drift2 26s ease-in-out infinite alternate; }
.sky .c { width: 55%; height: 60%; right: 5%; bottom: -25%; background: radial-gradient(circle, #dfe6dc 0%, transparent 70%); animation: drift1 30s ease-in-out infinite alternate-reverse; }
.sky .d { width: 45%; height: 50%; left: 12%; bottom: -20%; background: radial-gradient(circle, #f1e6da 0%, transparent 70%); animation: drift2 24s ease-in-out infinite alternate-reverse; }
@keyframes drift1 { to { transform: translate(6%, 8%) scale(1.08); } }
@keyframes drift2 { to { transform: translate(-7%, 5%) scale(.94); } }
.grain { position: absolute; inset: 0; opacity: .22; mix-blend-mode: multiply;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2' stitchTiles='stitch'/%3E%3CfeColorMatrix values='0 0 0 0 .5 0 0 0 0 .5 0 0 0 0 .5 0 0 0 .5 0'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E"); }
.hint { position: absolute; bottom: 34px; left: 0; right: 0; text-align: center; margin: 0; color: var(--faint); font: 13px var(--mono); letter-spacing: .04em; }
.hint span { display: inline-block; animation: bob 1.6s ease-in-out infinite; }
@keyframes bob { 50% { transform: translateY(4px); } }

/* ---- 히어로 ---- */
.hero { position: relative; flex: 1; display: flex; flex-direction: column; justify-content: center; text-align: center; padding: 56px 24px; overflow: hidden; } /* 남는 높이를 다 쓰고 제목은 그 가운데 */
.hero h1 { margin: 0; font-size: clamp(30px, calc(3.1vw / var(--z)), 44px); }
.hero h1 .name { display: block; margin-bottom: .34em; font-size: 2.3em; font-family: var(--logo); font-weight: 700; line-height: 1; letter-spacing: -.045em; }
.cta { display: flex; justify-content: center; gap: 10px; margin-top: 30px; }
.hero .cta { margin-top: 44px; }
.projpick { position: relative; }
.projmenu { position: absolute; top: calc(100% + 8px); left: 50%; transform: translateX(-50%); z-index: 20; width: 280px; padding: 6px;
  background: #fff; border: 1px solid var(--hair); border-radius: 14px; box-shadow: 0 12px 32px rgba(84, 82, 80, .14); text-align: left; }
.projmenu a { display: block; padding: 9px 10px; border-radius: 9px; color: var(--ink); text-decoration: none; }
.projmenu a:hover, .projmenu a:focus-visible { background: var(--hover); }
.projmenu b { display: block; font-size: 14.5px; font-weight: 500; }
.projmenu small { display: block; margin-top: 2px; font-size: 12.5px; color: var(--ink-3); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tile { position: absolute; display: flex; flex-direction: column; align-items: center; gap: .15em; padding: .85em 1.15em; min-width: 4.6em; font-size: clamp(16px, calc(1.55vw / var(--z)), 22px);
  background: #fff; border: 1px solid var(--line); border-radius: 18px; box-shadow: 0 10px 30px -12px rgba(84, 82, 80, .28);
  color: var(--head); animation: hover 6s ease-in-out infinite alternate; }
.tile b { font-weight: 700; letter-spacing: -0.02em; }
.tile small { font-size: .68em; color: var(--faint); }
.t1 { left: 15%; top: 38%; }
.t2 { left: 20%; top: 70%; animation-delay: -2s; transform: rotate(-4deg); }
.t3 { right: 12%; top: 18%; animation-delay: -1s; }
.t4 { right: 17%; top: 60%; animation-delay: -3s; }
.t5 { left: 26%; top: 12%; animation-delay: -4s; opacity: .8; }
@keyframes hover { to { translate: 0 -10px; } }

/* ---- 카드 3개 ---- */
.cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-top: 10px; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 28px; padding: 30px 28px 26px; display: flex; flex-direction: column; align-items: flex-start; }
.card .more { margin-top: auto; } /* 설명 줄 수가 달라도 바로가기 높이를 맞춘다 */
.card h3 { margin: 0; font-size: 24px; font-weight: 600; letter-spacing: -0.03em; color: var(--head); line-height: 1.15; }
.card p { margin: 14px 0 22px; color: var(--muted); line-height: 1.6; font-size: 15px; }
.more { color: var(--head); font-weight: 500; text-decoration: none; font-size: 15px; }
.more span { display: inline-block; margin-left: 4px; transition: transform .15s; }
.more:hover span { transform: translateX(3px); }
.more.off { color: var(--faint); }

/* ---- 기능 섹션 ---- */
.feature { display: grid; grid-template-columns: 1fr 1fr; gap: 56px; align-items: center; margin-top: 170px; }
.feature.flip .copy { order: 2; }
.feature .copy { align-self: start; padding-top: 28px; } /* 글 시작 위치: 옆 박스 윗단에서 이만큼 아래 */
.feature h2 { margin: 0; }
.desc { margin: 22px 0 0; max-width: 520px; line-height: 1.6; }
.visual { background: var(--card); border: 1px solid var(--line); border-radius: 28px; padding: 28px; min-height: 360px; display: flex; flex-direction: column; justify-content: center; }

.ktable { border: 1px solid var(--line); border-radius: 16px; overflow: hidden; background: #fff; box-shadow: 0 12px 30px -18px rgba(84, 82, 80, .3); }
.khead, .krow { display: grid; grid-template-columns: 110px 1fr 64px; gap: 12px; padding: 11px 16px; font-size: 14px; align-items: center; }
.khead { background: var(--soft); font: 11.5px var(--mono); letter-spacing: .06em; color: var(--faint); text-transform: uppercase; }
.krow { border-top: 1px solid var(--line); }
.kname { font-weight: 600; color: var(--head); display: flex; align-items: center; gap: 8px; }
.kname i { width: 7px; height: 7px; border-radius: 50%; background: var(--blue); }
.kopen { color: var(--muted); }
.kwait { font: 12.5px var(--mono); color: var(--head); text-align: right; }

.timeline { list-style: none; margin: 0; padding: 0 0 0 18px; border-left: 2px dashed var(--line-2); display: flex; flex-direction: column; gap: 22px; }
.timeline li { position: relative; font-size: 15px; color: var(--muted); line-height: 1.5; }
.timeline li::before { content: ''; position: absolute; left: -25px; top: 6px; width: 10px; height: 10px; border-radius: 50%; background: #fff; border: 2px solid var(--line-2); }
.timeline time { display: block; font: 12px var(--mono); color: var(--faint); margin-bottom: 2px; }
.timeline b { color: var(--text); }
.tag { margin-left: 8px; font-size: 11.5px; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: var(--soft); color: var(--head); }
.tag.wait { background: var(--wait-bg); color: var(--wait); }
.tag.gap { background: var(--gap-bg); color: var(--gap); }
.tag.ok { background: var(--ok-bg); color: var(--ok); }

/* ---- 마무리 ---- */
/* 끝까지 내리면 마무리 + 푸터가 한 화면에 들어오고 제목·버튼이 화면 한가운데 온다. --closing-gap: 한 화면보다 이만큼 짧게 (클수록 여백이 준다, 푸터 높이보다 작게) */
.page { --foot-h: 92px; --closing-gap: 80px; }
.closing { box-sizing: border-box; min-height: calc(100vh / var(--z) - var(--foot-h) - var(--closing-gap)); display: flex; flex-direction: column; justify-content: center;
  text-align: center; padding: calc(var(--foot-h) - var(--closing-gap) + 24px) 24px 24px; margin-top: 170px; border-top: 1px solid var(--line); }
.closing h2 { margin: 0; font-size: clamp(36px, calc(4.7vw / var(--z)), 62px); }
.foot { display: grid; grid-template-columns: 1fr auto 1fr; gap: 16px; align-items: center; box-sizing: border-box; min-height: var(--foot-h); padding: 28px 0 40px; border-top: 1px solid var(--line); color: var(--faint); font-size: 14px; }
.foot .brand { font-size: 15px; }
.foot .team { text-align: right; }

@media (max-width: 680px) {
  .page { --z: 1; }
  .nav { padding: 14px 18px; }
  .page { --foot-h: 160px; }
  .foot { grid-template-columns: 1fr; justify-items: center; gap: 8px; }
  .cards, .feature { grid-template-columns: 1fr; }
  .feature > *, .cards > * { min-width: 0; }
  .feature { margin-top: 110px; gap: 28px; }
  .visual { padding: 18px; min-height: 0; border-radius: 22px; }
  .feature.flip .copy { order: 0; }
  .feature .copy { padding-top: 0; }
  .hero { padding: 130px 24px 110px; }
  .hero h1 { font-size: clamp(20px, 7vw, 24px); } /* 휴대폰에서도 한 줄. 최대값은 데스크톱 최소값(30px × 0.75)과 비슷해야 크기가 튀지 않는다 */
}
/* 휴대폰: 제목이 폭을 다 쓰니까 네모 카드는 제목 위에 3개, 버튼 양옆에 2개 */
@media (max-width: 680px) {
  .tile { font-size: 13px; }
  .t5 { left: 6%; top: 6%; }
  .t1 { left: 40%; top: 5%; }
  .t3 { right: 6%; top: 8%; }
  .t2 { left: 7%; top: 72%; }
  .t4 { right: 7%; top: 74%; }
}
@media (prefers-reduced-motion: reduce) {
  .wave.entered .dot { transition: none; }
  .wave.entered .halo { animation: none; }
  .hint span, .tile, .sky i { animation: none; }
}

/* ==== Town 톤으로 맞춤 (앱 화면과 같은 규칙) ==== */
.page { background: var(--canvas); color: var(--ink); }
.page .dots { background-image: none; }
.hero h1, .feature h2, .closing h2 { font-family: var(--title); font-weight: var(--title-weight); color: var(--ink); letter-spacing: -0.025em; line-height: 1.15; }
.page .brush { white-space: normal; }
.page .brush::before { background: var(--mark-bg); opacity: 1; filter: none; transform: none; border-radius: 6px; top: .2em; bottom: .02em; left: -.08em; right: -.08em; }
/* 기능 섹션 글씨 크기는 여기서 조절 (데스크톱은 --z 배율 때문에 적은 값의 75%로 보인다) */
.feature h2 { font-size: clamp(30px, calc(3.3vw / var(--z)), 40px); font-weight: 730; } /* 큰 제목: 최소, 화면 폭 비례, 최대 */
.desc { color: var(--ink-2); font-size: 22px; } /* 제목 아래 설명 */
.feature h2 .ai { display: inline-block; margin-left: 18px; padding: 4px 8px; border-radius: 6px; background: #ececea; color: var(--ink-2); font-size: 16px; font-weight: 600; line-height: 1.2; letter-spacing: 0; vertical-align: middle; } /* 제목 옆 AI 표시 */
.guide { margin-top: 24px; }
.page .btn { border-radius: 999px; border: 1px solid var(--edge); background: #fff; color: var(--ink); font-weight: 450; box-shadow: none; padding: 12px 20px; }
.page .btn:hover { background: var(--hover); box-shadow: none; }
.page .btn.primary { background: var(--ink); border-color: var(--ink); color: rgba(255, 255, 255, .95); }
.page .btn.primary:hover { background: #33312f; }
.brand { font-family: var(--logo); font-weight: 700; color: var(--ink); font-size: 18px; }
.hint { font-family: var(--sans); color: var(--ink-3); letter-spacing: 0; }
.tile { background: #fff; border-color: var(--hair); color: var(--ink); border-radius: .9em; box-shadow: 0 8px 24px -16px rgba(28, 27, 27, .25); }
.tile b { font-weight: 500; }
.tile small { color: var(--ink-3); }
.card { background: #fff; border-color: var(--hair); border-radius: 16px; }
.card h3 { font-family: var(--title); font-weight: var(--title-weight); font-size: 26px; color: var(--ink); letter-spacing: -0.02em; }
.card p { color: var(--ink-2); font-size: 17px; text-wrap: balance; } /* 두 줄이 되면 줄 길이를 고르게 */
.more { color: var(--ink); }
.visual { background: var(--panel); border-color: var(--hair); border-radius: 16px; }
.win { background: #fff; overflow: hidden; }
.win, .ktable { border: 1px solid rgba(0, 0, 0, .14); border-radius: 12px; box-shadow: 0 18px 40px -16px rgba(28, 27, 27, .3); } /* 맥 창 모양 */
.winbar { display: flex; gap: 8px; padding: 12px 14px; background: #ececea; border-bottom: 1px solid rgba(0, 0, 0, .1); }
.winbar i { width: 12px; height: 12px; border-radius: 50%; background: #ff5f57; box-shadow: inset 0 0 0 .5px rgba(0, 0, 0, .15); }
.winbar i:nth-child(2) { background: #febc2e; }
.winbar i:nth-child(3) { background: #28c840; }
.khead { background: #fff; font: 13px var(--sans); letter-spacing: 0; text-transform: none; color: var(--ink-3); border-bottom: 1px solid var(--hair); }
.krow { border-top-color: var(--hair); }
.kname { font-weight: 500; color: var(--ink); }
.kname i { background: #28c840; }
.krow.late .kname i { background: #ff5f57; }
.kopen { color: var(--ink-2); }
.kwait { font-family: var(--sans); color: var(--ink); }
.khead span:last-child { text-align: right; }
.timeline { margin: 24px 24px 24px 28px; border-left: 1px solid var(--edge); }
.timeline li { color: var(--ink-2); }
.timeline li::before { left: -24px; border: 1px solid var(--ink-3); width: 9px; height: 9px; }
.timeline time { font-family: var(--sans); font-size: 13px; color: var(--ink-3); }
.timeline b { color: var(--ink); font-weight: 500; }
.tag { font-weight: 500; border-radius: 4px; }
.tag.wait { background: #fff; color: var(--ink-2); border: 1px solid var(--edge); }
.tag.gap { background: var(--mark-bg); color: var(--mark-ink); }
.win .tag.wait, .win .tag.note { background: #ececea; color: var(--ink-2); border: 0; }
.tag.ok { background: #e6ece3; color: #4f6b4a; }
/* 추천·작성 그림: 맥 창 안에서 감지 표와 같은 줄 간격·글자 크기 */
.vlabel { margin: 0; padding: 11px 16px; font-size: 13px; color: var(--ink-3); border-bottom: 1px solid var(--hair); }
.ask + .vlabel, .vlist + .vlabel { border-top: 1px solid var(--hair); }
.ask, .vlist, .draft { margin: 0; font-size: 14px; line-height: 1.5; color: var(--ink-2); }
.ask, .draft { padding: 14px 16px; }
.ask small, .vlist small { font-size: 13px; color: var(--ink-3); }
.ask p { margin: 4px 0 0; }
.ask b, .draft b { font-weight: 500; color: var(--ink); }
.draft p { margin: 8px 0 0; }
.vlist { list-style: none; padding: 0; overflow: hidden; }
.vlist li { display: flex; align-items: center; gap: 12px; padding: 11px 16px; }
.vlist li + li { border-top: 1px solid var(--hair); }
.vlist small { flex: 0 0 88px; }
.vlist .tag { margin-left: auto; flex-shrink: 0; }
.closing { border-top-color: var(--hair); }
.foot { border-top-color: var(--hair); color: var(--ink-3); }
</style>
