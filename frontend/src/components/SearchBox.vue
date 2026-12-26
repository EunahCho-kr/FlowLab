<script setup>
// 현황 화면 검색창 (명세 F1306) + 자동완성 (F1314).
//   입력이 멈추면(0.3초) /api/search를 부르고, 걸린 항목을 부모에게 알린다.
//   emit('update', { q, matches: Map<item_id, {title_html, snippet_html}> | null, error })
//   matches가 null이면 검색 안 함(원래 목록), 빈 Map이면 걸린 게 없음
//   글자를 치는 동안(0.15초) /api/search/suggest로 제목·키워드 후보를 아래에 띄운다. ↑↓로 고르고 Enter, 마우스로 눌러도 된다
// 어디서든 / 키로 바로 검색, Esc는 후보가 열려 있으면 닫고 아니면 지우기
// 한글은 조합 중인 글자도 바로 반영한다 (v-model은 조합이 끝날 때까지 기다려서 마지막 글자가 늦게 들어간다)
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api } from '../api.js'
import { Search, X } from 'lucide-vue-next'

defineProps({ placeholder: { type: String, default: '제목·본문에서 찾기' } })
const emit = defineEmits(['update'])
const q = ref('')
const busy = ref(false)
const input = ref(null)
const uid = `sb-${Math.random().toString(36).slice(2, 8)}`
let timer
let seq = 0

async function run(raw) {
  const s = raw.trim()
  const my = ++seq
  if (!s) { busy.value = false; emit('update', { q: '', matches: null, error: '' }); return }
  busy.value = true
  try {
    const r = await api.search(s)
    if (my !== seq) return // 그 사이 더 새 검색어가 들어왔으면 버린다
    emit('update', { q: s, matches: new Map(r.results.map((x) => [x.item_id, x])), error: '' })
  } catch (e) {
    if (my !== seq) return
    emit('update', { q: s, matches: new Map(), error: e.status === 503 ? '검색 서버가 응답하지 않아요. 잠시 뒤 다시 찾아 주세요' : e.message })
  } finally {
    if (my === seq) busy.value = false
  }
}
let instant = false // 후보를 고르면 0.3초를 기다리지 않고 바로 찾는다
watch(q, (v) => { clearTimeout(timer); timer = setTimeout(() => run(v), instant ? 0 : 300); instant = false })

// ---------- 자동완성 ----------
const sugs = ref([])
const open = ref(false)
const active = ref(-1)
let stimer
let sseq = 0
async function loadSuggest(raw) {
  const s = raw.trim()
  const my = ++sseq
  if (!s) { sugs.value = []; return }
  try {
    const r = await api.suggest(s)
    if (my !== sseq) return
    // 지금 친 말과 똑같은 후보 하나뿐이면 띄울 필요가 없다
    sugs.value = r.suggestions.filter((x) => x !== s)
    active.value = -1
  } catch {
    if (my === sseq) sugs.value = [] // 자동완성은 없어도 검색은 된다
  }
}
function onInput(e) {
  q.value = e.target.value
  open.value = true
  clearTimeout(stimer)
  stimer = setTimeout(() => loadSuggest(q.value), 150)
}
const shown = computed(() => open.value && sugs.value.length > 0)
function pick(text) {
  instant = true
  q.value = text
  open.value = false
  sugs.value = []
}
function onKeydown(e) {
  if (e.isComposing) return // 한글 조합 중 Enter·화살표는 조합 확정용
  if (e.key === 'ArrowDown' && sugs.value.length) {
    e.preventDefault(); open.value = true; active.value = (active.value + 1) % sugs.value.length
  } else if (e.key === 'ArrowUp' && shown.value) {
    e.preventDefault(); active.value = active.value <= 0 ? sugs.value.length - 1 : active.value - 1
  } else if (e.key === 'Enter' && shown.value && active.value >= 0) {
    e.preventDefault(); pick(sugs.value[active.value])
  } else if (e.key === 'Escape') {
    if (shown.value) open.value = false
    else clear()
  }
}
// 후보에서 친 글자 부분만 굵게 (v-html 없이 나눠서 그린다)
const parts = (text) => {
  const s = q.value.trim()
  return text.toLowerCase().startsWith(s.toLowerCase()) ? [text.slice(0, s.length), text.slice(s.length)] : ['', text]
}

const clear = () => { q.value = ''; sugs.value = []; open.value = false; input.value?.focus() }

function onKey(e) {
  const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)
  if (e.key === '/' && !typing) { e.preventDefault(); input.value?.focus() }
}
onMounted(() => window.addEventListener('keydown', onKey))
onUnmounted(() => { window.removeEventListener('keydown', onKey); clearTimeout(timer); clearTimeout(stimer) })
</script>

<template>
  <div class="wrap">
    <label class="search" :class="{ busy, on: q }">
      <Search :size="16" :stroke-width="1.5" />
      <input ref="input" :value="q" type="search" :placeholder="placeholder" aria-label="항목 검색" autocomplete="off"
        role="combobox" aria-autocomplete="list" :aria-expanded="shown" :aria-controls="`${uid}-list`"
        :aria-activedescendant="shown && active >= 0 ? `${uid}-${active}` : undefined"
        @input="onInput" @keydown="onKeydown" @focus="open = true" @blur="open = false" />
      <kbd v-if="!q">/</kbd>
      <button v-else type="button" aria-label="검색어 지우기" @click="clear"><X :size="15" :stroke-width="1.5" /></button>
    </label>
    <ul v-show="shown" :id="`${uid}-list`" class="sugs" role="listbox" aria-label="검색어 후보">
      <li v-for="(s, i) in sugs" :id="`${uid}-${i}`" :key="s" role="option" :aria-selected="i === active" :class="{ on: i === active }"
        @mousedown.prevent="pick(s)" @mouseenter="active = i">
        <b>{{ parts(s)[0] }}</b>{{ parts(s)[1] }}
      </li>
    </ul>
  </div>
</template>

<style scoped>
.wrap { position: relative; }
.search { display: flex; align-items: center; gap: 8px; height: 36px; padding: 0 10px 0 12px; width: 260px; border: 1px solid var(--edge);
  border-radius: 999px; background: #fff; color: var(--ink-3); cursor: text; }
.search:focus-within, .search.on { border-color: var(--ink); color: var(--ink); }
.search input { flex: 1; min-width: 0; border: 0; outline: 0; background: none; font: inherit; font-size: 14px; color: var(--ink); }
.search input::-webkit-search-cancel-button { display: none; }
.search kbd { font-family: var(--mono); font-size: 11.5px; color: var(--ink-3); border: 1px solid var(--edge); border-radius: 5px; padding: 0 5px; }
.search button { display: grid; place-items: center; width: 22px; height: 22px; border: 0; border-radius: 50%; background: var(--panel); color: var(--ink-2); }
.search.busy svg:first-child { animation: pulse 1s ease-in-out infinite; }
@keyframes pulse { 50% { opacity: .35; } }
.sugs { position: absolute; z-index: 20; top: calc(100% + 6px); left: 0; right: 0; margin: 0; padding: 6px; list-style: none;
  background: #fff; border: 1px solid var(--edge); border-radius: 14px; box-shadow: 0 8px 24px rgba(28, 27, 27, .08); }
.sugs li { padding: 8px 10px; border-radius: 8px; font-size: 14px; color: var(--ink-2); cursor: pointer;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sugs li b { font-weight: 600; color: var(--ink); }
.sugs li.on { background: var(--hover); color: var(--ink); }
@media (prefers-reduced-motion: reduce) { .search.busy svg:first-child { animation: none; } }
@media (max-width: 860px) { .search { width: 100%; } }
</style>
