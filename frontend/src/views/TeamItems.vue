<script setup>
// 팀 현황 (/app/team). 팀원 이름 필터 · 팀원별 "지금 ○○님 차례인 것"(API 4.2) · MVP 진행 막대(4.3) · 일정 캘린더(4.4)
// 12/21: 순서 = 팀원별 목록 → 팀 전체 진행 → 일정 → 논의가 몰리는 파일 → 지난 7일. 목록 정렬(최신순/오래된 순)
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api.js'
import { ROLE } from '../kinds.js'
import { asOf } from '../time.js'
import ItemRow from '../components/ItemRow.vue'
import ScheduleCalendar from '../components/ScheduleCalendar.vue'
import LoadState from '../components/LoadState.vue'
import PageHero from '../components/PageHero.vue'
import SearchBox from '../components/SearchBox.vue'
import { searchFilter } from '../search.js'
import TeamJournal from '../components/TeamJournal.vue'
import FileTrends from '../components/FileTrends.vue'
import { Users, User } from 'lucide-vue-next'

const props = defineProps({ me: { type: Object, default: null } })
const POLL_MS = 30_000
const data = ref(null)
const all = ref([]) // 칩 이름용: 필터와 상관없이 전체 팀원
const milestone = ref(null)
const pick = ref(null) // member_id | null(전체)
const error = ref('')
const now = ref(Date.now())
// 정렬: 나의 현황과 같은 기준 (항목이 생긴 시각). 주소에 둬서 상세에서 뒤로 와도 그대로
const route = useRoute()
const router = useRouter()
const SORTS = [{ key: 'new', label: '최신순' }, { key: 'old', label: '오래된 순' }]
const sort = ref(route.query.sort === 'old' ? 'old' : 'new')
watch(sort, (o) => router.replace({ query: { ...route.query, sort: o === 'new' ? undefined : o } }))
const openedMs = (i) => Date.parse(i.opened_at || i.changed_at) || 0
const sorted = (xs) => [...xs].sort((a, b) => (sort.value === 'new' ? openedMs(b) - openedMs(a) : openedMs(a) - openedMs(b)))

async function load() {
  try {
    const d = await api.teamItems(pick.value)
    if (!Array.isArray(d?.members) || !d?.member_counts) throw new Error('백엔드 응답 형식이 달라요 (API 명세 v0.3 응답이 필요해요)')
    data.value = d
    if (!pick.value) all.value = data.value.members.map((m) => m.member)
    error.value = ''
  } catch (e) { error.value = e.message }
  now.value = Date.now()
}
async function loadSide() {
  try {
    const m = await api.milestones()
    milestone.value = m.milestones.find((x) => x.id === m.primary_milestone_id) || null
  } catch { /* 마일스톤을 못 불러와도 목록은 그대로 보여 준다 */ }
}
let timer
onMounted(() => { load(); loadSide(); timer = setInterval(load, POLL_MS) })
onUnmounted(() => clearInterval(timer))
watch(pick, load)

const pct = computed(() => (milestone.value?.total_issues ? Math.round((milestone.value.closed_issues / milestone.value.total_issues) * 100) : 0))
const due = (s) => s && `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}`
const total = computed(() => data.value?.member_counts?.all ?? 0)
const gapAll = computed(() => (data.value ? data.value.members.reduce((n, c) => n + (c.counts?.gap || 0), 0) : 0))
// 현황 검색 (F1306): 팀원 칸마다 검색어가 들어간 항목만 남긴다
const search = ref({ q: '', matches: null, error: '' })
const shown = (items) => sorted(searchFilter(search.value)(items)) // 서버 검색 + 화면 글 (search.js), 정렬
const hits = computed(() => (data.value ? data.value.members.reduce((n, c) => n + shown(c.items).length, 0) : 0))
// Town의 눈금 줄: 40칸 중 진행률만큼 진하게
</script>

<template>
  <section class="page">
    <PageHero title="팀 현황" />

    <LoadState :error="error" :has-data="!!data" :rows="3" @retry="load" />

    <template v-if="data">
      <nav class="tabs">
        <button :class="{ on: pick === null }" @click="pick = null"><Users :size="17" :stroke-width="1.5" />전체 <span class="num">{{ data.member_counts.all }}</span></button>
        <button v-for="m in all" :key="m.member_id" :class="{ on: pick === m.member_id }" @click="pick = m.member_id">
          <User :size="17" :stroke-width="1.5" />{{ m.name }} <span class="num">{{ data.member_counts[m.member_id] ?? 0 }}</span>
        </button>
        <span class="sp"></span>
        <div class="sort" role="group" aria-label="정렬">
          <button v-for="o in SORTS" :key="o.key" :class="{ on: sort === o.key }" :aria-pressed="sort === o.key" @click="sort = o.key">{{ o.label }}</button>
        </div>
        <SearchBox placeholder="팀 전체에서 찾기" @update="search = $event" />
      </nav>
      <p v-if="search.matches" class="found">{{ search.error || (hits ? `"${search.q}" 검색 결과 ${hits}개예요.` : `"${search.q}" 검색 결과가 없어요. 닫힌 항목은 나의 현황의 최근 닫힘에서 찾아 주세요.`) }}</p>

      <div class="cols" :class="{ one: data.members.length === 1 }">
        <div v-for="col in data.members" :key="col.member.member_id" class="col">
          <div class="who">
            <span class="av" :class="col.member.member_id === me?.member_id ? 'to' : 'from'">{{ col.member.name.slice(0, 1) }}</span>
            <div>
              <b>{{ col.member.name }}</b><small>{{ col.member.roles.map((r) => ROLE[r] || r).join(', ') }}</small>
            </div>
          </div>
          <div class="card">
            <ItemRow v-for="i in shown(col.items)" :key="i.id" :item="i" side="team" :owner="col.member" :me-id="me?.member_id ?? null" :now="now" compact
                     :match="search.matches?.get(i.id) || null" :q="search.matches ? search.q : ''" />
            <p v-if="!shown(col.items).length" class="empty">{{ search.matches ? '검색어가 들어간 일이 없어요' : '지금 차례인 일이 없어요' }}</p>
          </div>
        </div>
      </div>
    </template>

    <section class="block">
      <div class="bh">
        <h2>팀 전체 진행</h2>
      </div>
      <template v-if="milestone">
        <div class="mt">
          <b>{{ milestone.title }}</b>
          <span class="num">마감 {{ due(milestone.due_date) }} · 이슈 {{ milestone.closed_issues }} / {{ milestone.total_issues }} 닫힘</span>
          <a :href="milestone.web_url" target="_blank" rel="noopener" class="app-btn sm">GitLab에서 보기</a>
        </div>
        <div class="prog" role="progressbar" :aria-valuenow="pct" aria-valuemin="0" aria-valuemax="100" :aria-label="`진행률 ${pct}%`">
          <div class="track"><div class="fill" :style="{ width: pct + '%' }"></div></div>
          <em class="num">{{ pct }}%</em>
        </div>
      </template>
      <p v-else class="note">"MVP"로 시작하는 열린 마일스톤이 없어요</p>
    </section>

    <ScheduleCalendar :me="me" />
    <FileTrends />
    <TeamJournal />
  </section>
</template>

<style scoped>
.page { max-width: 1680px; margin: 0 auto; --section-gap: 120px; } /* --section-gap: 팀 전체 진행·일정·지난 7일·파일 칸 사이 간격 */
.page > :deep(.hero) { margin-bottom: 48px; }
.tabs { display: flex; align-items: center; gap: 28px; border-bottom: 1px solid var(--hair); margin-bottom: 44px; }
.tabs button { display: flex; align-items: center; gap: 8px; height: 52px; padding: 0 2px; border: 0; border-bottom: 2px solid transparent; margin-bottom: -1px;
  background: none; font-size: 15px; color: var(--ink-3); }
.tabs button span { font-size: 13px; }
.tabs button:hover { color: var(--ink-2); }
.tabs button.on { color: var(--ink); border-bottom-color: var(--ink); }
.tabs .sp { margin-left: auto; }
/* 정렬은 팀원 탭보다 조용하게: 글자 버튼 두 개 (나의 현황과 같은 모양) */
.tabs .sort { display: flex; gap: 2px; }
.tabs .sort button { height: 30px; padding: 0 10px; border: 0; border-radius: 8px; margin: 0; font-size: 13px; color: var(--ink-3); }
.tabs .sort button:hover { background: var(--hover); color: var(--ink-3); }
.tabs .sort button.on { color: var(--ink); font-weight: 600; border: 0; }
.found { margin: -20px 0 24px; font-size: 14px; color: var(--ink-2); }
.cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 48px; }
.cols.one { grid-template-columns: minmax(0, 1fr); }
.col :deep(.row.compact) { padding: 18px 20px; }
.col { min-width: 0; }
.who { display: grid; grid-template-columns: 32px 1fr; gap: 12px; align-items: center; margin-bottom: 20px; }
.who b { font-size: 15px; font-weight: 500; }
.who small { margin-left: 8px; font-size: 12.5px; color: var(--ink-3); }
.av { width: 32px; height: 32px; border-radius: 50%; display: grid; place-items: center; font-size: 13px; font-weight: 500; color: #fff; }
.av.from { background: var(--from); } .av.to { background: var(--to); }
.card { background: #fff; border: 1px solid var(--hair); border-radius: 16px; overflow: hidden; }
.empty { margin: 0; padding: 22px 16px; font-size: 14px; color: var(--ink-3); }
.block { margin-top: var(--section-gap, 120px); }
.bh { display: flex; align-items: baseline; gap: 14px; margin-bottom: 28px; padding-bottom: 14px; border-bottom: 1px solid var(--hair); }
h2 { margin: 0; font-family: var(--title); font-weight: var(--title-weight); font-size: 28px; letter-spacing: -0.02em; color: var(--ink); }
.bh p { margin: 0; font-size: 14px; color: var(--ink-3); }
.mt { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; font-size: 14px; color: var(--ink-2); }
.mt b { font-size: 16px; font-weight: 500; color: var(--ink); }
.mt .app-btn { margin-left: auto; height: 32px; font-size: 13.5px; }
.prog { display: flex; align-items: center; gap: 20px; margin-top: 22px; }
.prog .track { flex: 1; height: 3px; border-radius: 999px; background: var(--edge); overflow: hidden; }
.prog .fill { height: 100%; border-radius: 999px; background: var(--ink); transition: width .5s ease; }
.prog em { min-width: 48px; text-align: right; font-style: normal; font-size: 15px; font-weight: 500; color: var(--ink); }
.note { margin: 0; font-size: 14px; color: var(--ink-3); }
@media (max-width: 860px) {
  .page { --section-gap: 88px; }
  .cols { grid-template-columns: 1fr; }
  .page > :deep(.hero) { margin-bottom: 28px; }
  .tabs { gap: 12px; overflow-x: auto; flex-wrap: wrap; } .tabs .sp { display: none; }
}
</style>
