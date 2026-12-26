<script setup>
// 일정 캘린더 (API 4.4). 팀이 직접 등록하는 일정. 보기·추가는 누구나, 수정·삭제는 등록한 사람만(can_edit).
// 날짜·시간은 한국 기준 문자열(YYYY-MM-DD, HH:MM) 그대로 주고받는다.
// 12/22: 추가·수정·보기를 달력 위 폼 대신 "일정 상세" 창(가운데 뜨는 카드)으로. 시간은 시작~끝(end_time 선택).
// 12/22: 날짜도 시작~끝(end_date 선택)으로 여러 날 일정. 달력에는 걸친 날마다 보여 준다.
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { api } from '../api.js'

defineProps({ me: { type: Object, default: null } })

const kstToday = () => new Date(Date.now() + 9 * 3_600_000).toISOString().slice(0, 10)
const today = kstToday()
const month = ref(today.slice(0, 7))
const list = ref([])
const error = ref('')
const form = ref(null) // { id?, date, end_date, time, end_time, title, type, memo, can_edit, created_by? }
const busy = ref(false)

async function load() {
  try { list.value = (await api.schedules(month.value)).schedules; error.value = '' } catch (e) { error.value = e.message }
}
watch(month, load, { immediate: true })

function shift(n) {
  const [y, m] = month.value.split('-').map(Number)
  const d = new Date(Date.UTC(y, m - 1 + n, 1))
  month.value = d.toISOString().slice(0, 7)
  close()
}
const title = computed(() => { const [y, m] = month.value.split('-'); return `${y}년 ${Number(m)}월` })

const nextDay = (d) => { const [y, m, n] = d.split('-').map(Number); return new Date(Date.UTC(y, m - 1, n + 1)).toISOString().slice(0, 10) }
// 일요일 시작 6주 칸
const cells = computed(() => {
  const [y, m] = month.value.split('-').map(Number)
  const first = new Date(Date.UTC(y, m - 1, 1))
  const start = new Date(first.getTime() - first.getUTCDay() * 86_400_000)
  const byDate = {}
  // 여러 날 일정은 시작~끝 날짜마다 넣는다. 이어지는 날은 more로 표시 (시간 대신 앞에 …)
  list.value.forEach((s) => {
    for (let d = s.date; d <= (s.end_date || s.date); d = nextDay(d)) (byDate[d] ||= []).push(d === s.date ? s : { ...s, more: true })
  })
  // 여러 날 일정을 위에, 그다음 시간순
  const rank = (s) => `${s.end_date ? 0 : 1}${s.more ? '' : s.time || ''}`
  Object.values(byDate).forEach((xs) => xs.sort((a, b) => (rank(a) < rank(b) ? -1 : 1)))
  const weeks = Math.ceil((first.getUTCDay() + new Date(Date.UTC(y, m, 0)).getUTCDate()) / 7)
  return Array.from({ length: weeks * 7 }, (_, k) => {
    const date = new Date(start.getTime() + k * 86_400_000).toISOString().slice(0, 10)
    return { date, day: Number(date.slice(8)), inMonth: date.startsWith(month.value), items: byDate[date] || [] }
  })
})

const titleInput = ref(null)
let lastFocus = null
function open(f) {
  lastFocus = document.activeElement
  form.value = f
  error.value = ''
  nextTick(() => titleInput.value?.focus())
}
function add(date) {
  const day = date || (today.startsWith(month.value) ? today : `${month.value}-01`)
  open({ date: day, end_date: day, time: '10:00', end_time: '11:00', title: '', type: 'event', memo: '', can_edit: true })
}
function edit(s) {
  open({ ...s, end_date: s.end_date || s.date, time: s.time || '', end_time: s.end_time || '', memo: s.memo || '' })
}
function close() {
  form.value = null
  error.value = ''
  nextTick(() => lastFocus?.focus?.())
}
// 시작 날짜를 끝 날짜보다 뒤로 옮기면 끝 날짜도 따라 옮긴다
watch(() => form.value?.date, (d) => {
  const f = form.value
  if (f && d && (!f.end_date || f.end_date < d)) f.end_date = d
})
const multi = (f) => f.end_date && f.end_date > f.date
// 시작을 끝보다 뒤로 옮기면 끝을 한 시간 뒤로 따라 옮긴다 (하루짜리만)
const plusHour = (t) => { const [h, m] = t.split(':').map(Number); return h >= 23 ? '' : `${String(h + 1).padStart(2, '0')}:${String(m).padStart(2, '0')}` }
watch(() => form.value?.time, (t) => {
  const f = form.value
  if (f && t && f.end_time && f.end_time <= t && !multi(f)) f.end_time = plusHour(t)
})
const timeText = (s) => (s.time ? (s.end_time ? `${s.time} – ${s.end_time}` : s.time) : '종일')
function onKey(e) { if (e.key === 'Escape' && form.value) close() }
watch(form, (f) => (f ? document.addEventListener('keydown', onKey) : document.removeEventListener('keydown', onKey)))
onUnmounted(() => document.removeEventListener('keydown', onKey))
const dayText = (date, withYear) => {
  const [y, m, d] = date.split('-').map(Number)
  const wd = '일월화수목금토'[new Date(Date.UTC(y, m - 1, d)).getUTCDay()]
  return `${withYear ? `${y}년 ` : ''}${m}월 ${d}일 (${wd})`
}
const whenText = (f) => {
  if (!multi(f)) return `${dayText(f.date, true)} · ${timeText(f)}`
  // 여러 날: 12월 18일 (금) 15:00 ~ 12월 20일 (일) 10:00
  return `${dayText(f.date, true)}${f.time ? ` ${f.time}` : ''} ~ ${dayText(f.end_date)}${f.end_time ? ` ${f.end_time}` : ''}`
}
async function save() {
  const f = form.value
  if (!f.title.trim()) { error.value = '일정명을 적어 주세요'; return }
  if (!f.time) { error.value = '시작 시간을 정해 주세요'; return }
  if (f.end_date && f.end_date < f.date) { error.value = '끝나는 날짜는 시작 날짜와 같거나 뒤여야 해요'; return }
  if (f.end_time && f.end_time <= f.time && !multi(f)) { error.value = '끝나는 시간은 시작 시간보다 뒤여야 해요'; return }
  const body = { date: f.date, end_date: multi(f) ? f.end_date : null, time: f.time || null, end_time: f.end_time || null, title: f.title.trim(), type: f.type, memo: f.memo.trim() || null }
  busy.value = true
  try {
    if (f.id) await api.updateSchedule(f.id, body); else await api.addSchedule(body)
    close()
    if (!body.date.startsWith(month.value)) month.value = body.date.slice(0, 7); else await load()
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
async function remove() {
  busy.value = true
  try { await api.deleteSchedule(form.value.id); close(); await load() } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>

<template>
  <div class="cal">
    <div class="top">
      <div class="tl">
        <h2>일정</h2>
      </div>
      <div class="nav">
        <button class="ic" aria-label="이전 달" @click="shift(-1)">‹</button>
        <b class="num">{{ title }}</b>
        <button class="ic" aria-label="다음 달" @click="shift(1)">›</button>
        <button class="app-btn primary" @click="add()">+ 일정 추가</button>
      </div>
    </div>

    <!-- 일정 상세: 가운데 뜨는 카드. 바깥을 누르거나 Esc로 닫는다 -->
    <Teleport to="body">
      <Transition name="pop">
        <div v-if="form" class="scrim" @mousedown.self="close">
          <form class="sheet" role="dialog" aria-modal="true" :aria-label="form.id ? '일정 상세' : '일정 추가'" @submit.prevent="save">
            <header class="sh">
              <h3>{{ form.id ? '일정 상세' : '일정 추가' }}</h3>
              <button type="button" class="x" aria-label="닫기" @click="close"><X :size="18" :stroke-width="1.75" /></button>
            </header>

            <template v-if="form.can_edit">
              <label class="f">
                <span class="lb">일정명</span>
                <input ref="titleInput" v-model="form.title" maxlength="100" placeholder="일정명을 입력하세요" />
              </label>

              <div class="f">
                <span class="lb">일시</span>
                <div class="when">
                  <input v-model="form.date" type="date" required aria-label="시작 날짜" />
                  <span class="tilde" aria-hidden="true">~</span>
                  <input v-model="form.end_date" type="date" :min="form.date" aria-label="끝나는 날짜" />
                </div>
                <div class="when">
                  <input v-model="form.time" type="time" required aria-label="시작 시간" />
                  <span class="tilde" aria-hidden="true">~</span>
                  <input v-model="form.end_time" type="time" :min="multi(form) ? undefined : form.time" aria-label="끝나는 시간 (선택)" />
                </div>
              </div>

              <div class="f">
                <span class="lb">종류</span>
                <div class="kinds" role="radiogroup" aria-label="종류">
                  <button type="button" role="radio" :aria-checked="form.type === 'event'" :class="['k', 'event', { on: form.type === 'event' }]" @click="form.type = 'event'"><i></i>일정</button>
                  <button type="button" role="radio" :aria-checked="form.type === 'deadline'" :class="['k', 'deadline', { on: form.type === 'deadline' }]" @click="form.type = 'deadline'"><i></i>마감</button>
                </div>
              </div>

              <label class="f">
                <span class="lb">상세내용</span>
                <textarea v-model="form.memo" maxlength="500" rows="4" placeholder="메모를 남겨 주세요 (선택)"></textarea>
              </label>

              <p v-if="form.created_by" class="by">{{ form.created_by.name }}님이 등록</p>
              <p v-if="error" class="error">{{ error }}</p>

              <footer class="sf">
                <button v-if="form.id" type="button" class="app-btn del" :disabled="busy" @click="remove">삭제</button>
                <span class="sp"></span>
                <button type="button" class="app-btn" @click="close">취소</button>
                <button class="app-btn primary" :disabled="busy">{{ form.id ? '저장' : '추가' }}</button>
              </footer>
            </template>

            <template v-else>
              <p class="vt">{{ form.title }}</p>
              <p class="vw"><span :class="['dot', form.type]"></span>{{ whenText(form) }} · {{ form.type === 'deadline' ? '마감' : '일정' }}</p>
              <p v-if="form.memo" class="vm">{{ form.memo }}</p>
              <p class="by">{{ form.created_by?.name }}님이 등록 · 등록한 사람만 고칠 수 있어요</p>
              <footer class="sf"><span class="sp"></span><button type="button" class="app-btn primary" @click="close">닫기</button></footer>
            </template>
          </form>
        </div>
      </Transition>
    </Teleport>
    <p v-if="error && !form" class="error">{{ error }}</p>

    <div class="grid">
      <span v-for="w in ['일', '월', '화', '수', '목', '금', '토']" :key="w" class="wd">{{ w }}</span>
      <div v-for="c in cells" :key="c.date" class="cell" :class="{ out: !c.inMonth, today: c.date === today }" @dblclick="add(c.date)">
        <span class="d">{{ c.day }}</span>
        <button v-for="s in c.items" :key="s.id" type="button" class="ev" :class="[s.type, { more: s.more }]" :title="`${whenText(s)} ${s.title}`" @click="edit(s)">
          <b v-if="s.more">…</b><b v-else-if="s.time">{{ s.time }}</b>{{ s.title }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 레퍼런스: Cal.com 예약 달력(회색 칸 · 검정 선택) + Town 톤 */
.cal { margin-top: var(--section-gap, 120px); }
.top { display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; padding-bottom: 14px; border-bottom: 1px solid var(--hair); margin-bottom: 28px; }
.tl { display: flex; align-items: baseline; gap: 14px; }
.top h2 { margin: 0; font-family: var(--title); font-weight: var(--title-weight); font-size: 28px; letter-spacing: -0.02em; color: var(--ink); }
.top p { margin: 0; font-size: 14px; color: var(--ink-3); }
.nav { display: flex; align-items: center; gap: 6px; }
.nav b { font-size: 15px; font-weight: 500; min-width: 92px; text-align: center; }
.ic { width: 32px; height: 32px; border-radius: 50%; border: 1px solid var(--edge); background: #fff; font-size: 16px; color: var(--ink-2); }
.ic:hover { background: var(--hover); }
.nav .app-btn { margin-left: 8px; }
.del { color: var(--mark-ink); }

/* ---- 일정 상세 창 ---- */
.scrim { position: fixed; inset: 0; z-index: 50; display: grid; place-items: center; padding: 20px; background: rgba(28, 27, 27, .28); }
.sheet { width: min(420px, 100%); max-height: calc(100vh - 40px); overflow: auto; display: flex; flex-direction: column; gap: 16px;
  padding: 20px 20px 18px; border-radius: 18px; background: #fff; box-shadow: 0 24px 60px -20px rgba(28, 27, 27, .35), 0 0 0 1px var(--hair); }
.sh { display: flex; align-items: center; justify-content: space-between; }
.sh h3 { margin: 0; font-size: 17px; font-weight: 600; color: var(--ink); }
.x { width: 32px; height: 32px; border-radius: 8px; border: 0; background: transparent; color: var(--ink-3); display: grid; place-items: center; }
.x:hover { background: var(--hover); color: var(--ink); }
.f { display: flex; flex-direction: column; gap: 7px; }
.lb { font-size: 13px; font-weight: 500; color: var(--ink-2); }
.sheet input:not([type="checkbox"]), .sheet textarea { font: inherit; font-size: 14.5px; padding: 0 12px; border: 1px solid var(--edge); border-radius: 10px; background: #fff; color: var(--ink); }
.sheet input:not([type="checkbox"]) { height: 42px; }
.sheet textarea { padding: 10px 12px; resize: vertical; min-height: 96px; line-height: 1.6; }
.sheet input:focus, .sheet textarea:focus { outline: none; border-color: var(--ink); box-shadow: 0 0 0 3px rgba(28, 27, 27, .06); }
.sheet input::placeholder, .sheet textarea::placeholder { color: var(--ink-3); }
.when { display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 8px; }
.tilde { color: var(--ink-3); font-size: 14px; }
.kinds { display: flex; gap: 8px; }
.k { display: inline-flex; align-items: center; gap: 8px; height: 38px; padding: 0 14px; border-radius: 10px; border: 1px solid var(--edge); background: #fff; color: var(--ink-2); font-size: 14px; }
.k i, .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--ink-3); display: inline-block; }
.k.deadline i, .dot.deadline { background: var(--mark-ink); }
.k.on { border-color: var(--ink); color: var(--ink); box-shadow: 0 0 0 1px var(--ink); }
.by { margin: -4px 0 0; font-size: 12.5px; color: var(--ink-3); }
.sheet .error { margin: -6px 0 0; }
.sf { display: flex; align-items: center; gap: 8px; padding-top: 4px; }
.sf .sp { flex: 1; }
.sf .app-btn { min-width: 72px; justify-content: center; }
.vt { margin: 0; font-size: 19px; font-weight: 600; color: var(--ink); }
.vw { margin: -6px 0 0; display: flex; align-items: center; gap: 8px; font-size: 14px; color: var(--ink-2); }
.vm { margin: 0; padding: 12px 14px; border-radius: 10px; background: var(--panel); font-size: 14px; line-height: 1.65; color: var(--ink); white-space: pre-wrap; }
.pop-enter-active, .pop-leave-active { transition: opacity .16s ease; }
.pop-enter-active .sheet, .pop-leave-active .sheet { transition: transform .16s ease; }
.pop-enter-from, .pop-leave-to { opacity: 0; }
.pop-enter-from .sheet { transform: translateY(8px) scale(.98); }
@media (prefers-reduced-motion: reduce) { .pop-enter-active, .pop-leave-active, .pop-enter-active .sheet { transition: none; } }
.error { color: var(--mark-ink); font-size: 13.5px; }
.grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; }
.wd { text-align: center; font-size: 13px; color: var(--ink-3); padding: 4px 0 8px; }
.cell { min-height: 96px; padding: 8px; border-radius: 10px; background: #f3f2ee; display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.cell.out { background: transparent; }
.cell.out .d { color: var(--ink-3); }
.d { font-size: 14px; font-weight: 500; color: var(--ink); }
.cell.today { background: #fff; box-shadow: inset 0 0 0 1px var(--edge); }
.cell.today .d { color: var(--ink); font-weight: 600; }
.ev { border: 0; text-align: left; font-size: 12px; padding: 3px 7px; border-radius: 6px; background: #fff; color: var(--ink);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ev b { font-weight: 500; margin-right: 4px; color: var(--ink-3); }
.ev.deadline { background: var(--mark-bg); color: var(--mark-ink); }
.cell.today .ev:not(.deadline) { background: #f3f2ee; } /* 오늘 칸은 바탕이 흰색이라 일정 상자를 옆 칸 베이지로 (12/22) */
.ev.more { opacity: .75; } /* 여러 날 일정의 이어지는 날 */
@media (max-width: 760px) { .cell { min-height: 64px; padding: 5px; } .top { flex-direction: column; align-items: flex-start; } }
</style>
