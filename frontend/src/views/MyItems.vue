<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api.js'
import { GROUPS } from '../kinds.js'
import { asOf, clock } from '../time.js'
import ItemRow from '../components/ItemRow.vue'
import { Inbox, Send, CircleCheck, PenLine } from 'lucide-vue-next'
import LoadState from '../components/LoadState.vue'
import PageHero from '../components/PageHero.vue'
import SearchBox from '../components/SearchBox.vue'
import { markHtml, searchFilter } from '../search.js'

const props = defineProps({ me: { type: Object, default: null } })

const POLL_MS = 30_000 // API 명세 1장: 화면은 30초마다 다시 부른다
const data = ref(null)
const error = ref('')
// 12/20: 보고 있던 탭을 주소에 둔다(?view=sent). 상세에서 뒤로 오면 그 탭으로 돌아온다
const route = useRoute()
const router = useRouter()
const VIEWS = ['received', 'sent', 'closed']
const startView = VIEWS.includes(route.query.view) ? route.query.view : 'received'
const tab = ref(startView === 'closed' ? 'received' : startView)
// 정렬: 항목이 생긴 시각 기준 최신순(기본) / 오래된 순. 정체도 따로 묶지 않고 정렬대로 (정체 표시로 구분된다)
const SORTS = [{ key: 'new', label: '최신순' }, { key: 'old', label: '오래된 순' }]
const sort = ref(route.query.sort === 'old' ? 'old' : 'new')
const group = ref('') // 종류 필터 4묶음. 서버에 ?group=으로 보낸다
const now = ref(Date.now())

async function load() {
  try {
    const d = await api.myItems(group.value)
    // v0.3 모양이 아니면(예: v0.2 백엔드) 화면을 그리다 멈추지 않게 여기서 막는다
    if (!d?.counts?.received || !d?.counts?.sent || !Array.isArray(d.received) || !Array.isArray(d.sent)) {
      throw new Error('백엔드 응답 형식이 달라요 (API 명세 v0.3 응답이 필요해요)')
    }
    d.recently_closed ||= []
    data.value = d
    error.value = ''
  } catch (e) {
    error.value = e.status === 401 ? '로그인이 필요해요' : e.message
  }
  now.value = Date.now()
}
let timer
onMounted(() => { load(); timer = setInterval(load, POLL_MS) })

// MR 메시지를 쓸 만한 내 브랜치 (MR이 없거나 Draft). 못 불러오면 배너만 안 보인다
const mwBranches = ref([])
onMounted(async () => {
  try { mwBranches.value = (await api.mrBranches()).branches.filter((b) => !b.mr || b.mr.draft) } catch { /* 배너는 없어도 된다 */ }
})
onUnmounted(() => clearInterval(timer))
watch(tab, () => { if (group.value) group.value = '' })
const view = ref(startView) // received | sent | closed (closed는 화면만 바꾼다)
watch(view, (v) => { if (v !== 'closed') tab.value = v })
watch([view, sort], ([v, o]) => {
  const query = { ...route.query, view: v === 'received' ? undefined : v, sort: o === 'new' ? undefined : o }
  router.replace({ query })
})
watch(group, load)

// 현황 검색 (F1306): 서버가 검색어가 들어간 항목 id를 주면, 지금 보는 목록을 그 id로 거른다.
const search = ref({ q: '', matches: null, error: '' })
const hit = (xs) => searchFilter(search.value)(xs)
const matchOf = (i) => search.value.matches?.get(i.id) || null
// 검색어가 다른 탭에만 있을 때 알려 주려고
const hitIn = (key) => (data.value && search.value.matches ? hit(data.value[key] || []).length : 0)

// counts는 group과 상관없이 항상 전체 기준 (탭 숫자 · 칩 숫자)
const counts = computed(() => data.value?.counts[tab.value] || { all: 0 })
const list = computed(() => hit(data.value?.[tab.value] || []))
const closedList = computed(() => hit(data.value?.recently_closed || []))
const gaps = (xs) => xs.filter((i) => i.status === 'gap').length
const openedMs = (i) => Date.parse(i.opened_at || i.changed_at) || 0
const sortedList = computed(() => [...list.value].sort((a, b) => (sort.value === 'new' ? openedMs(b) - openedMs(a) : openedMs(a) - openedMs(b))))
const recvGap = computed(() => data.value ? data.value.received.filter((i) => i.status === 'gap').length : 0)
// 목록 위 한 줄: 검색 결과 안내, 또는 목록이 비었을 때만
const intro = computed(() => {
  const n = list.value.length
  const s = search.value
  if (s.matches) {
    if (n) return `"${s.q}" 검색 결과 ${n}개예요.`
    if (s.error) return s.error
    const other = view.value === 'received' ? ['보낸 것', hitIn('sent')] : ['받은 것', hitIn('received')]
    return other[1] ? `여기에는 "${s.q}" 검색 결과가 없어요. ${other[0]}에 ${other[1]}개 있어요.` : `"${s.q}" 검색 결과가 없어요.`
  }
  return n ? '' : '지금은 알림이 없어요.'
})
</script>

<template>
  <section class="page">
    <PageHero title="나의 현황" />

    <LoadState :error="error" :has-data="!!data" @retry="load" />

    <RouterLink v-if="data && mwBranches.length" :to="{ path: '/app/mr-writer', query: { branch: mwBranches[0].branch } }" class="mwbar">
      <PenLine :size="16" :stroke-width="1.5" />
      <span class="t">MR 메시지를 쓸 브랜치가 {{ mwBranches.length }}개 있어요</span>
      <span class="go">MR 메시지 만들러 가기</span>
    </RouterLink>

    <template v-if="data">
      <nav class="tabs">
        <button :class="{ on: view === 'received' }" @click="view = 'received'"><Inbox :size="17" :stroke-width="1.5" />받은 것 <span class="num">{{ data.counts.received.all }}</span></button>
        <button :class="{ on: view === 'sent' }" @click="view = 'sent'"><Send :size="16" :stroke-width="1.5" />보낸 것 <span class="num">{{ data.counts.sent.all }}</span></button>
        <button :class="{ on: view === 'closed' }" @click="view = 'closed'"><CircleCheck :size="17" :stroke-width="1.5" />최근 닫힘 <span class="num">{{ data.recently_closed.length }}</span></button>
        <span class="sp"></span>
        <div v-if="view !== 'closed'" class="sort" role="group" aria-label="정렬">
          <button v-for="o in SORTS" :key="o.key" :class="{ on: sort === o.key }" :aria-pressed="sort === o.key" @click="sort = o.key">{{ o.label }}</button>
        </div>
        <SearchBox placeholder="받은 것·보낸 것에서 찾기" @update="search = $event" />
      </nav>

      <div class="thread">
        <template v-if="view !== 'closed'">
          <p v-if="intro" class="msg">{{ intro }}</p>
          <div v-if="list.length && !search.matches" class="filters">
            <button :class="{ on: group === '' }" @click="group = ''">전체</button>
            <button v-for="g in GROUPS" :key="g.key" :class="{ on: group === g.key }" :disabled="!counts[g.key]" @click="group = g.key">{{ g.label }} {{ counts[g.key] || 0 }}</button>
          </div>
          <div v-if="sortedList.length" class="card">
            <ItemRow v-for="i in sortedList" :key="i.id" :item="i" :side="tab" :me-id="me?.member_id ?? null" :now="now" :match="matchOf(i)" :q="search.matches ? search.q : ''" />
          </div>
        </template>

        <template v-else>
          <p v-if="search.matches" class="msg">{{ closedList.length ? `최근 닫힌 항목 중 "${search.q}" 검색 결과 ${closedList.length}개예요.` : `최근 닫힌 항목 중에는 "${search.q}" 검색 결과가 없어요.` }}</p>
          <p v-else-if="!data.recently_closed.length" class="msg">최근 24시간 동안 닫힌 일이 없어요.</p>
          <div v-if="closedList.length" class="card">
            <RouterLink v-for="c in closedList" :key="c.item_id" :to="`/app/items/${c.item_id}`" class="closed">
              <CircleCheck :size="20" :stroke-width="1.5" :class="c.status" />
              <!-- eslint-disable vue/no-v-html -- markHtml이 이스케이프한 값 -->
              <div><p class="l1" v-html="markHtml(c.closed_text, search.matches ? search.q : '')"></p><p class="l2" v-html="markHtml(c.title, search.matches ? search.q : '')"></p></div>
              <!-- eslint-enable vue/no-v-html -->
              <span class="num cc">{{ clock(c.resolved_at, now) }}</span>
            </RouterLink>
          </div>
        </template>
      </div>
    </template>
  </section>
</template>

<style scoped>
/* 본문 폭을 다 쓴다. 배너·탭·목록의 왼쪽·오른쪽 끝이 한 줄로 맞는다. 아주 넓은 모니터에서만 1680px로 멈추고 가운데 */
.page { max-width: 1680px; margin: 0 auto; }
.mwbar { display: flex; align-items: center; gap: 10px; margin-bottom: 24px; padding: 12px 16px; border: 1px solid var(--hair); border-radius: 14px; background: #fff;
  text-decoration: none; color: var(--ink-2); font-size: 14px; }
.mwbar:hover { background: #fbfbf9; }
.mwbar .t { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mwbar .go { color: var(--ink); white-space: nowrap; }
.tabs { display: flex; align-items: center; gap: 28px; border-bottom: 1px solid var(--hair); margin-bottom: 40px; }
.tabs button { display: flex; white-space: nowrap; flex-shrink: 0; align-items: center; gap: 8px; height: 52px; padding: 0 2px; border: 0; border-bottom: 2px solid transparent; margin-bottom: -1px;
  background: none; font-size: 15px; color: var(--ink-3); }
.tabs button span { font-size: 13px; }
.tabs button:hover { color: var(--ink-2); }
.tabs button.on { color: var(--ink); border-bottom-color: var(--ink); }
.tabs .sp { margin-left: auto; }
/* 정렬은 탭보다 조용하게: 글자 버튼 두 개 (팀 현황과 같은 모양) */
.tabs .sort { display: flex; gap: 2px; }
.tabs .sort button { height: 30px; padding: 0 10px; border: 0; border-radius: 8px; margin: 0; font-size: 13px; color: var(--ink-3); }
.tabs .sort button:hover { background: var(--hover); color: var(--ink-3); }
.tabs .sort button.on { color: var(--ink); font-weight: 600; border: 0; }
.msg { margin: 0 0 20px; font-size: 14.5px; color: var(--ink-2); }
.filters { display: flex; flex-wrap: wrap; gap: 10px; margin: 0 0 20px; }
.filters button { height: 34px; padding: 0 15px; border: 1px solid var(--edge); border-radius: 999px; background: #fff; font-size: 13px; color: var(--ink-2); }
.filters button:hover:not(:disabled) { background: var(--hover); }
.filters button.on { background: var(--ink); border-color: var(--ink); color: #fff; }
.filters button:disabled { opacity: .4; cursor: default; }
.card { background: #fff; border: 1px solid var(--hair); border-radius: 16px; overflow: hidden; }
.card + .card { margin-top: 12px; }
.closed { display: grid; grid-template-columns: 32px minmax(0, 1fr) auto; gap: 18px; align-items: center; padding: 20px 22px; text-decoration: none; }
.closed + .closed { border-top: 1px solid var(--hair); }
.closed:hover { background: #fbfbf9; }
.closed :deep(mark) { background: var(--mark-bg); color: var(--mark-ink); padding: 0 2px; border-radius: 3px; }
.closed svg { justify-self: center; color: var(--sage); } .closed svg.dismissed { color: var(--ink-3); }
.closed .l1 { margin: 0; font-size: 15px; font-weight: 500; color: var(--ink); }
.closed .l2 { margin: 6px 0 0; font-size: 13.5px; color: var(--ink-2); }
.cc { font-size: 13px; color: var(--ink-3); }
/* 줄이 길어지니 시간·버튼 자리를 고정해 줄마다 세로로 맞춘다 */
@media (min-width: 861px) {
  .thread :deep(.row) { grid-template-columns: 32px minmax(0, 1fr) auto 128px; gap: 20px; padding: 22px 24px; }
  .closed { padding: 22px 24px; }
}
@media (max-width: 860px) {
  h1 { font-size: 32px; }
  .tabs { gap: 12px; overflow-x: auto; flex-wrap: wrap; } .tabs .sp { display: none; }
}
</style>
