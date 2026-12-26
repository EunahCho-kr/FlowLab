<script setup>
import { computed, onErrorCaptured, onMounted, onUnmounted, provide, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, savedProjectId, setProjectId } from '../api.js'
import LogoMark from '../components/LogoMark.vue'
import { ROLE } from '../kinds.js'
import { Inbox, Users, PenLine, Settings, LogOut, ChevronsUpDown, Check, BookOpen, Handshake } from 'lucide-vue-next'

const router = useRouter()
const route = useRoute()
const me = ref(null)
provide('me', me)

// 사이드 메뉴 숫자: 받은 것 전체 개수. 30초마다
const badge = ref(null)
async function loadBadge() {
  try {
    const d = await api.myItems('')
    badge.value = { all: d.counts.received.all }
  } catch { /* 메뉴 숫자는 없어도 된다 */ }
}
let bt
onUnmounted(() => clearInterval(bt))

// ---- 프로젝트 (v0.4, ADR-002) ----
// 사이드바 이름을 누르면 내가 팀원인 프로젝트 목록이 열린다. 고르면 모든 API가 그 프로젝트 기준이 되고,
// 본문(RouterView)을 key로 새로 그려서 화면마다 데이터를 다시 부른다
const projects = ref(null) // [{ project_id, name, path, web_url, mm_channel_name }]
const projectId = ref(null)
const ready = ref(false) // 프로젝트를 정한 뒤에 본문을 그린다 (저장된 옛 프로젝트로 먼저 부르지 않게)
const menuOpen = ref(false)
const current = computed(() => projects.value?.find((p) => p.project_id === projectId.value) || null)

// 역할은 프로젝트마다 달라서(API 명세 v0.4 2장) 프로젝트를 바꾸면 내 정보도 다시 부른다
async function reloadMe() {
  try { me.value = (await api.me()).member } catch { /* 옛 값 그대로 */ }
}

async function loadProjects() {
  try {
    const d = await api.projects()
    projects.value = d.projects
    const saved = savedProjectId()
    const pick = d.projects.some((p) => p.project_id === saved) ? saved : d.default_project_id
    setProjectId(pick)
    projectId.value = pick
    if (pick !== saved) reloadMe() // 처음 /api/me는 저장돼 있던 옛 프로젝트로 불렀다
  } catch {
    projects.value = [] // 목록을 못 불러와도 서버 기본 프로젝트로 화면은 연다
  }
  ready.value = true
}

function selectProject(id, { stay = false } = {}) {
  menuOpen.value = false
  if (!id || id === projectId.value) return
  setProjectId(id)
  projectId.value = id
  // 항목 상세는 그 항목의 프로젝트 화면이라 목록으로 돌아간다 (알림 링크로 맞출 때는 stay)
  if (!stay && route.path.startsWith('/app/items')) router.push('/app')
  loadBadge()
  reloadMe()
}
provide('project', { projects, projectId, current, selectProject })

function closeMenu(e) { if (!e.target.closest?.('.projsel')) menuOpen.value = false }
function onKey(e) { if (e.key === 'Escape') menuOpen.value = false }
onMounted(() => { document.addEventListener('click', closeMenu); document.addEventListener('keydown', onKey) })
onUnmounted(() => { document.removeEventListener('click', closeMenu); document.removeEventListener('keydown', onKey) })

onMounted(async () => {
  try {
    me.value = (await api.me()).member
  } catch (e) {
    if (e.status === 401 || e.status === 403) {
      router.replace({ path: '/login', query: { next: route.fullPath } })
      return
    }
  }
  await loadProjects()
  loadBadge()
  bt = setInterval(loadBadge, 30_000)
})

// 화면 하나가 그리다 에러가 나도 전체가 하얗게 비지 않게: 본문 자리에 한 줄 띄운다
const crash = ref('')
onErrorCaptured((e) => { crash.value = e?.message || String(e); console.error(e); return false })
watch(() => route.fullPath, () => (crash.value = ''))

async function logout() {
  await api.logout().catch(() => {})
  router.replace('/login')
}

const ICON = { inbox: Inbox, team: Users, pen: PenLine, gear: Settings, book: BookOpen, hands: Handshake }
// 사이드 메뉴 (화면 목업 v3)
const nav = [
  { to: '/app', label: '나의 현황', exact: true, icon: 'inbox' },
  { to: '/app/team', label: '팀 현황', icon: 'team' },
  { to: '/app/mr-writer', label: 'MR 메시지 작성', icon: 'pen' },
  { to: '/app/settings', label: '설정', icon: 'gear' },
  { to: '/app/guide', label: '가이드', icon: 'book' }, // 12/21: 사용법. 로그인 없이 보는 /guide와 같은 화면
  { to: '/app/convention', label: '팀 협업 컨벤션', icon: 'hands' }, // 로그인 없이 보는 /convention과 같은 내용
]
const active = (n) => (n.exact ? route.path === n.to || route.path.startsWith('/app/items') : route.path.startsWith(n.to))
</script>

<template>
  <div class="shell">
    <aside class="side">
      <div class="ws">
        <RouterLink to="/" class="home" title="소개 화면">
          <LogoMark :size="16" />
          <b>FlowLab</b>
        </RouterLink>
        <div class="projsel">
          <button class="proj" :class="{ on: menuOpen }" aria-haspopup="listbox" :aria-expanded="menuOpen"
            :title="current ? `${current.path} · 프로젝트 바꾸기` : '프로젝트'" @click="menuOpen = !menuOpen">
            <span>{{ current?.name || (projects && !projects.length ? '프로젝트 없음' : '…') }}</span>
            <ChevronsUpDown :size="13" :stroke-width="1.5" />
          </button>
          <div v-if="menuOpen" class="menu" role="listbox" aria-label="프로젝트">
            <p class="lab">내 프로젝트</p>
            <button v-for="p in projects" :key="p.project_id" role="option" :aria-selected="p.project_id === projectId"
              class="opt" :class="{ sel: p.project_id === projectId }" @click="selectProject(p.project_id)">
              <span class="txt"><b>{{ p.name }}</b><small v-if="p.mm_channel_name">MM : {{ p.mm_channel_name }}</small></span>
              <Check v-if="p.project_id === projectId" :size="15" :stroke-width="1.75" class="chk" />
            </button>
            <p v-if="!projects?.length" class="empty">참여 중인 프로젝트가 없어요.</p>
          </div>
        </div>
      </div>
      <nav>
        <template v-for="n in nav" :key="n.label">
          <RouterLink v-if="n.to" :to="n.to" class="link" :class="{ on: active(n) }">
            <component :is="ICON[n.icon]" :size="19" :stroke-width="1.5" :class="['ni', n.icon]" />
            {{ n.label }}
            <span v-if="n.icon === 'inbox' && badge" class="cnt">
              <span class="num">{{ badge.all }}</span>
            </span>
          </RouterLink>
          <span v-else class="link off" title="12/21 확장 기능으로 열려요">
            <component :is="ICON[n.icon]" :size="19" :stroke-width="1.5" :class="['ni', n.icon]" />
            {{ n.label }}<em>12/21</em>
          </span>
        </template>
      </nav>
      <div class="foot">
        <span v-if="api.useMock" class="mock">예시 데이터</span>
        <div v-if="me" class="me">
          <span class="avatar">{{ me.name.slice(0, 1) }}</span>
          <div><b>{{ me.name }}</b><small>{{ me.roles.map((r) => ROLE[r] || r).join(', ') }}</small></div>
          <button class="out" title="로그아웃" @click="logout">
            <LogOut :size="16" :stroke-width="1.5" /><span>로그아웃</span>
          </button>
        </div>
      </div>
    </aside>
    <main class="main">
      <p v-if="crash" class="crash">이 화면을 그리지 못했어요: {{ crash }}</p>
      <div v-else-if="ready && projects && !projects.length && !api.useMock && !['/app/guide', '/app/convention'].includes(route.path)" class="noproj">
        <h2>참여 중인 프로젝트가 없어요</h2>
        <p>관리자가 레포와 Mattermost 채널을 프로젝트로 등록하고 나를 팀원으로 넣으면 여기서 고를 수 있어요.</p>
      </div>
      <RouterView v-else-if="ready" :key="projectId || 'default'" :me="me" />
    </main>
  </div>
</template>

<style scoped>
/* Town 앱 화면의 왼쪽 메뉴: 흰 바탕, 회색 글씨, 선택은 옅은 회색 칸, 아이콘 선 1.5 */
.shell { zoom: var(--z); display: grid; grid-template-columns: 248px 1fr; min-height: calc(100vh / var(--z)); background: var(--canvas); color: var(--ink); }
.side { background: var(--canvas); border-right: 1px solid var(--hair); padding: 20px 14px; display: flex; flex-direction: column; position: sticky; top: 0; height: calc(100vh / var(--z)); }
.ws { position: relative; display: flex; align-items: center; gap: 4px; height: 36px; margin-bottom: 22px; }
.home { display: flex; align-items: center; gap: 10px; height: 36px; padding: 0 10px; border-radius: 8px; text-decoration: none; color: inherit; min-width: 0; }
.home:hover { background: var(--hover); }
.ws b { font-family: var(--logo); font-size: 15px; font-weight: 700; letter-spacing: -0.03em; white-space: nowrap; }
/* 프로젝트 고르기 (v0.4) */
/* 메뉴는 .projsel이 아니라 .ws(사이드바 너비) 기준으로 띄운다. 버튼 오른쪽에 맞추면 메뉴(264px)가 사이드바(220px)보다 넓어 왼쪽이 화면 밖으로 잘렸다 */
.projsel { position: static; margin-left: auto; min-width: 0; }
.proj { display: inline-flex; align-items: center; gap: 4px; max-width: 120px; height: 30px; padding: 0 6px 0 8px; border: 0; border-radius: 8px;
  background: none; font-size: 12.5px; color: var(--ink-3); }
.proj span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.proj:hover, .proj.on { background: var(--hover); color: var(--ink-2); }
.menu { position: absolute; top: calc(100% + 6px); left: -6px; right: auto; z-index: 20; width: 264px; padding: 6px; background: #fff;
  border: 1px solid var(--edge); border-radius: 12px; box-shadow: 0 12px 32px rgba(41, 39, 36, .12); }
.menu .lab { margin: 4px 8px 6px; font-size: 12px; color: var(--ink-3); }
.opt { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px; border: 0; border-radius: 8px; background: none; text-align: left; color: var(--ink); }
.opt:hover { background: var(--hover); }
.opt .txt { min-width: 0; flex: 1; }
.opt b { display: block; font-size: 14px; font-weight: 500; }
.opt small { display: block; margin-top: 2px; font-size: 12px; color: var(--ink-3); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.opt .chk { flex: none; color: var(--ink-2); }
.menu .empty { margin: 6px 8px; font-size: 13px; color: var(--ink-2); }
.noproj { max-width: 520px; padding: 28px 0; }
.noproj h2 { margin: 0 0 8px; font-size: 22px; font-family: var(--title); font-weight: var(--title-weight); }
.noproj p { margin: 0; color: var(--ink-2); line-height: 1.6; }
nav { display: flex; flex-direction: column; gap: 2px; }
.link { display: flex; align-items: center; gap: 10px; height: 38px; padding: 0 10px; border-radius: 8px; font-size: 15px; text-decoration: none; color: var(--ink-3); }
.link:hover { color: var(--ink-2); }
.link.on { background: var(--hover); color: var(--ink); }
.ni { flex: none; }
.cnt { margin-left: auto; display: flex; align-items: center; gap: 6px; font-size: 13px; color: var(--ink-3); }
.link.off { cursor: default; opacity: .7; }
.link.off:hover { color: var(--ink-3); }
.link em { margin-left: auto; font-style: normal; font-size: 12px; }
.foot { margin-top: auto; display: flex; flex-direction: column; gap: 8px; }
.mock { align-self: flex-start; margin-left: 10px; font-size: 12px; color: var(--ink-3); }
.me { display: flex; align-items: center; gap: 10px; padding: 12px 10px 4px; border-top: 1px solid var(--hair); }
.me b { display: block; font-size: 14px; font-weight: 500; }
.me small { display: block; color: var(--ink-3); font-size: 12.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.me > div { min-width: 0; overflow: hidden; }
.avatar { flex: none; width: 32px; height: 32px; border-radius: 50%; display: grid; place-items: center; background: var(--to); color: #fff; font-weight: 500; font-size: 13px; }
.out { margin-left: auto; border: 1px solid var(--edge); background: #fff; color: var(--ink-2); height: 30px; padding: 0 10px; border-radius: 999px; display: inline-flex; align-items: center; gap: 5px; font-size: 12.5px; }
.out:hover { background: var(--hover); color: var(--ink); }
@media (max-width: 760px) { .out span { display: none; } .out { border: 0; padding: 0 6px; } }
.main { padding: 64px 56px 96px; min-width: 0; }
.crash { color: var(--mark-ink); background: var(--mark-bg); padding: 12px 16px; border-radius: 8px; font-size: 14px; }
@media (max-width: 760px) {
  .shell { grid-template-columns: 1fr; grid-template-rows: auto 1fr; }
  .side { position: sticky; top: 0; z-index: 5; height: auto; flex-direction: row; align-items: center; gap: 4px; padding: 6px 8px;
    border-right: 0; border-bottom: 1px solid var(--hair); overflow-x: auto; }
  .ws { margin: 0; flex: none; } .ws b { display: none; }
  .menu { left: 0; right: auto; position: fixed; top: 52px; }
  nav { flex-direction: row; flex: none; }
  .link { white-space: nowrap; height: 34px; } .ni { display: none; }
  .link.off { display: none; }
  .foot { margin: 0 0 0 auto; flex: none; }
  .mock, .me div { display: none; }
  .me { border: 0; padding: 0; }
  .main { padding: 28px 16px 56px; }
}
</style>
