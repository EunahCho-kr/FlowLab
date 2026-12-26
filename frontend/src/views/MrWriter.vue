<script setup>
// MR 메시지 작성 (/app/mr-writer, API 명세 4.5 · 화면 목업 v3 · 명세 F1308·F1310)
// ① 왼쪽에서 브랜치를 고르면 오른쪽에 쌓인 push(커밋·바뀐 파일) ② [MR 메시지 만들기]를 누르면 AI 초안과 근거.
// 고른 브랜치는 주소(?branch=)에 둔다. 새로고침하거나 링크로 들어와도 같은 브랜치가 열린다.
// 머지돼서 목록에서 빠진 브랜치면 주소에서도 지운다 (남은 첫 브랜치로, 없으면 빈 화면).
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api.js'
import { clock } from '../time.js'
import PageHero from '../components/PageHero.vue'
import LoadState from '../components/LoadState.vue'
import CommitList from '../components/CommitList.vue'
import FileChips from '../components/FileChips.vue'
import LineEditor from '../components/LineEditor.vue'
import { ArrowLeft, RotateCw, ExternalLink, Sparkles } from 'lucide-vue-next'

const route = useRoute()
const router = useRouter()
const now = ref(Date.now())

// ---------- 왼쪽: 내 브랜치 ----------
const branches = ref(null)
const listError = ref('')
async function loadBranches({ quiet = false } = {}) {
  if (!quiet) listError.value = ''
  try {
    const list = (await api.mrBranches()).branches
    branches.value = list
    listError.value = ''
    // 저장하지 않은 글이 있으면 목록에서 빠졌어도 그대로 둔다
    if (!list.some((b) => b.branch === sel.value) && !dirty.value) {
      router.replace({ query: list.length ? { branch: list[0].branch } : {} })
    }
  } catch (e) {
    if (!quiet) listError.value = e.message // 탭으로 돌아왔을 때 못 읽으면 지금 목록 그대로
  }
  now.value = Date.now()
}
onMounted(() => loadBranches())
const sel = computed(() => String(route.query.branch || ''))
const pick = (b) => router.replace({ query: { branch: b } })

// ---------- 오른쪽: push 목록 → 초안 ----------
const pushes = ref(null)
const pushError = ref('')
const draft = ref(null) // 저장된 마지막 초안 또는 방금 만든 초안
const step = ref('pushes') // pushes | draft
const title = ref('')
const body = ref('')
const making = ref(false)
const makeError = ref('')
const saving = ref(false) // [임시저장] 중
const saved = ref(false) // 방금 저장함

function setDraft(d) {
  draft.value = d
  title.value = d.title
  body.value = d.body
  saved.value = false
}

async function loadBranch(b) {
  pushes.value = null
  pushError.value = ''
  draft.value = null
  makeError.value = ''
  saved.value = false
  step.value = 'pushes'
  if (!b) return
  const [p, d] = await Promise.allSettled([api.mrPushes(b), api.mrDraft(b)])
  if (sel.value !== b) return // 기다리는 동안 다른 브랜치를 골랐으면 버린다
  if (p.status === 'fulfilled') pushes.value = p.value
  else pushError.value = p.reason.status === 404 ? '이 브랜치에 쌓인 push가 없어요.' : p.reason.message
  if (d.status === 'fulfilled') setDraft(d.value) // 404는 "아직 만든 초안 없음"
}
watch(sel, loadBranch, { immediate: true })

// GitLab에서 MR을 만들고 이 탭으로 돌아오면 버튼이 그 MR로 바뀌게 열린 MR만 다시 읽는다 (고치던 제목·본문은 그대로)
async function refreshOpenMr() {
  const b = sel.value
  if (!draft.value) return
  try {
    const d = await api.mrDraft(b)
    if (sel.value === b && draft.value) draft.value.open_mr = d.open_mr
  } catch { /* 못 읽으면 지금 버튼 그대로 */ }
}
// 그사이 머지된 브랜치가 빠지게 목록도 다시 읽는다
function onVisible() {
  if (document.visibilityState !== 'visible') return
  loadBranches({ quiet: true })
  refreshOpenMr()
}
onMounted(() => document.addEventListener('visibilitychange', onVisible))
onUnmounted(() => document.removeEventListener('visibilitychange', onVisible))

// AI가 늦거나 죽어도 이 버튼 아래 한 줄로만 알린다. 다른 화면은 AI와 상관없이 그대로 돈다
function aiError(e) {
  if (e.code?.startsWith('ai_') && e.message) return e.message // ai_unavailable·ai_error·ai_timeout: 서버 문장 그대로 (API 명세 1장)
  if (e.status === 504) return 'AI가 30초 안에 답하지 않았어요. 잠시 뒤 다시 눌러 주세요.'
  if (!e.status || e.status >= 500) return 'AI에 연결하지 못했어요. 잠시 뒤 다시 눌러 주세요.'
  return e.message
}
async function make() {
  if (dirty.value && !(await save())) return // 고친 내용을 먼저 저장해야 AI가 그걸 이어서 고쳐 쓴다
  making.value = true
  makeError.value = ''
  try {
    const b = sel.value
    const d = await api.makeMrDraft(b, !draft.value || offList.value ? undefined : issueIid.value)
    if (sel.value === b) {
      setDraft({ ...d, stale: false })
      loadIssues() // 그 사이 닫힌 이슈가 목록에 남지 않게
      step.value = 'draft'
    }
  } catch (e) {
    makeError.value = aiError(e)
  } finally {
    making.value = false
    now.value = Date.now()
  }
}

// [임시저장]: 고친 제목·본문을 이 브랜치의 초안으로 저장한다. 다시 열어도 그대로 나온다
const dirty = computed(() => !!draft.value && (title.value !== draft.value.title || body.value !== draft.value.body))
watch(dirty, (d) => { if (d) saved.value = false })
async function save() {
  const b = sel.value, t = title.value.trim(), text = body.value
  makeError.value = ''
  if (!t) { makeError.value = '제목을 적어 주세요.'; return false }
  saving.value = true
  try {
    const d = await api.saveMrDraft(b, t, text)
    if (sel.value !== b) return false
    if (title.value.trim() === t) title.value = d.title
    draft.value = d // 저장하는 동안 더 고친 글은 화면에 그대로 둔다
    saved.value = true
    return true
  } catch (e) {
    if (sel.value === b) makeError.value = `저장하지 못했어요. ${e.message}`
    return false
  } finally {
    saving.value = false
  }
}

// 관련 이슈: 열린 이슈 중에서 사람이 고르고, AI는 추천만 한다. 고른 값은 본문의 Closes 줄 그대로다
const openIssues = ref([])
async function loadIssues() {
  try { openIssues.value = (await api.mrIssues()).issues } catch { openIssues.value = [] }
}
onMounted(loadIssues)
const CLOSES = /^Closes #(\d*)[ \t]*$/m
const issueIid = computed(() => Number(body.value.match(CLOSES)?.[1]) || null)
const isOpen = (iid) => openIssues.value.some((i) => i.iid === iid)
// 본문의 Closes 번호가 열린 이슈가 아니다(닫혔거나 없는 번호). 목록을 못 읽었으면(빈 목록) 알 수 없으니 false
const offList = computed(() => !!issueIid.value && openIssues.value.length > 0 && !isOpen(issueIid.value))
// 저장된 초안의 추천이 그 뒤에 닫혔으면 안 보여 준다
const suggested = computed(() => { const s = draft.value?.suggested_issue; return s && isOpen(s.iid) ? s : null })
// iid가 ''이면 선택 안 함: 번호 없는 "Closes #"만 남기고, GitLab으로 넘길 때 그 줄을 뺀다
function pickIssue(iid) {
  const line = `Closes #${iid}`
  if (CLOSES.test(body.value)) body.value = body.value.replace(CLOSES, line)
  else if (/^## 관련 이슈[ \t]*$/m.test(body.value)) body.value = body.value.replace(/^## 관련 이슈[ \t]*$/m, (h) => `${h}\n${line}`)
  else body.value = `## 관련 이슈\n${line}\n\n${body.value}`
}

const finalBody = computed(() => body.value.replace(/^Closes #[ \t]*$\n?/m, ''))

// GitLab으로 넘기기: 새 MR은 주소에 제목·본문을 실으면 GitLab이 칸을 채워 준다.
// 이미 있는 MR의 수정 화면은 주소로 못 채우고, 너무 긴 주소는 GitLab이 거절(414)해서 이때는 본문을 복사해 둔다
const MAX_URL = 7500
const handoff = computed(() => {
  const d = draft.value
  if (!d) return null
  if (d.open_mr) return { url: `${d.open_mr.url}/edit`, copy: true, label: `본문 복사하고 MR !${d.open_mr.iid} 수정하기` }
  const withTitle = `${d.gitlab_new_mr_url}&merge_request[title]=${encodeURIComponent(title.value)}`
  const full = `${withTitle}&merge_request[description]=${encodeURIComponent(finalBody.value)}`
  return full.length <= MAX_URL ? { url: full, copy: false, label: 'GitLab에서 MR 만들기' }
    : { url: withTitle, copy: true, label: '본문 복사하고 MR 만들기' }
})

const copied = ref('')
async function copy(text, key) {
  try { await navigator.clipboard.writeText(text) } catch { /* 복사가 막혀도 내용은 화면에 있다 */ }
  copied.value = key
  setTimeout(() => { if (copied.value === key) copied.value = '' }, 2000)
}

// 근거 (#32): 문장마다 { section, text, refs: { commit: [...], file: [...], issue: ["#18"], mr: ["!12"], branch: [...] } }.
// 한 문장에 여러 종류가 같이 붙는다. 본문 칸(section)별로 묶고, 종류마다 이름을 붙여 보여 준다
// 관련 이슈는 사람이 고르는 칸이라 출처에 넣지 않는다
const SECTIONS = ['작업 내용', '리뷰 포인트']
const REF_KINDS = [['commit', '커밋'], ['file', '파일'], ['issue', '이슈'], ['mr', '지난 MR'], ['branch', '브랜치']]
// 그 문장이 지금 본문의 몇 번째 줄인지. 고쳐서 글자가 달라졌으면 같은 칸의 묶음 순서로 찾고, 개수까지 달라졌으면 모른다(null)
const bullets = computed(() => {
  let section = null
  return body.value.split('\n').flatMap((l, i) => {
    const h = l.match(/^#{1,3}\s+(.+?)\s*$/)
    if (h) section = h[1]
    return !h && l.startsWith('- ') ? [{ section, text: l.slice(2).trim(), n: i + 1 }] : []
  })
})
function lineOf(s) {
  const here = bullets.value.filter((b) => !s.section || b.section === s.section)
  const same = here.find((b) => b.text === s.text)
  if (same) return same.n
  const rows = draft.value.sources.filter((x) => x.section === s.section)
  return s.section && rows.length === here.length ? here[rows.indexOf(s)].n : null
}
const editor = ref(null)
const sourceGroups = computed(() => {
  const src = (draft.value?.sources || []).filter((s) => s.section !== '관련 이슈').map((s) => ({ ...s, line: lineOf(s) }))
  const groups = SECTIONS.map((name) => ({ name, rows: src.filter((s) => s.section === name) }))
  const other = src.filter((s) => !SECTIONS.includes(s.section)) // #32 전 초안은 section이 null
  return [...groups, { name: null, rows: other }].filter((g) => g.rows.length)
})
const refList = (s) => REF_KINDS.map(([k, label]) => ({ k, label, ids: s.refs?.[k] || [] })).filter((x) => x.ids.length)
// GitLab 주소는 [GitLab에서 MR 만들기] 주소에서 뗀다 (…/프로젝트/-/merge_requests/new?…)
const webUrl = computed(() => (draft.value?.gitlab_new_mr_url || '').split('/-/merge_requests/new')[0])
function refUrl(kind, id) {
  const w = webUrl.value
  if (!w) return null
  if (kind === 'commit') return `${w}/-/commit/${id}`
  if (kind === 'issue') return `${w}/-/issues/${id.replace('#', '')}`
  if (kind === 'mr') return `${w}/-/merge_requests/${id.replace('!', '')}`
  return null
}
// 검색(F1306)이 찾아 AI에 보낸 지난 MR 중 실제로 근거로 쓴 것
const cited = computed(() => new Set((draft.value?.sources || []).flatMap((s) => s.refs?.mr || [])))
</script>

<template>
  <section class="page">
    <PageHero title="MR 메시지 작성" />

    <LoadState :error="listError" :has-data="!!branches" :rows="2" @retry="loadBranches" />

    <div v-if="branches" class="grid">
      <!-- ① 내 브랜치 -->
      <aside class="card list" aria-labelledby="branch-list-title">
        <h3 id="branch-list-title" class="list-title">내 브랜치 <span class="count">{{ branches.length }}</span></h3>
        <p v-if="!branches.length" class="empty">아직 push가 쌓인 브랜치가 없어요. 이슈 번호로 시작하는 브랜치(feature/12-…)에 push하면 여기에 나타나요.</p>
        <button v-for="b in branches" :key="b.branch" type="button" class="br" :class="{ on: b.branch === sel }"
          :aria-current="b.branch === sel ? 'true' : undefined" @click="pick(b.branch)">
          <span class="name">{{ b.branch }}</span>
        </button>
      </aside>

      <!-- ② push 목록 / AI 초안 -->
      <div class="right">
        <p v-if="pushError" class="note">{{ pushError }}</p>

        <div v-else-if="pushes && step === 'pushes'" class="card pane">
          <h2 class="mono">{{ pushes.branch }}</h2>

          <h3>push {{ pushes.pushes.length }}건</h3>
          <ol class="pushes">
            <li v-for="p in pushes.pushes" :key="p.seq">
              <div class="when"><b>Push {{ p.seq }}</b><time class="num">{{ clock(p.pushed_at, now) }}</time></div>
              <div>
                <CommitList :commits="p.commits" />
                <div v-if="p.files.length" class="fline">
                  <span class="flabel">바뀐 파일</span>
                  <FileChips :files="p.files" />
                </div>
              </div>
            </li>
          </ol>

          <div v-if="draft" class="last">
            <span>마지막 초안 · {{ clock(draft.created_at, now) }}</span>
            <button type="button" class="app-btn sm" @click="step = 'draft'">초안 보기</button>
            <p v-if="draft.stale" class="stale">초안을 만든 뒤 push가 더 쌓였어요. 다시 만들면 새 push까지 반영해요.</p>
          </div>

          <div class="make">
            <button type="button" class="app-btn primary" :disabled="making" @click="make">
              <Sparkles :size="15" :stroke-width="1.5" />{{ making ? 'AI가 쓰는 중이에요' : draft ? '다시 만들기' : 'MR 메시지 만들기' }}
            </button>
          </div>
          <p v-if="making" class="hint">AI 응답을 기다리는 중이에요. 최대 30초까지 걸릴 수 있어요.</p>
          <p v-if="makeError" class="err" role="alert">{{ makeError }} 다른 화면은 그대로 쓸 수 있어요.</p>
        </div>

        <div v-else-if="draft && step === 'draft'" class="card pane">
          <div class="head">
            <h2 class="mono">{{ draft.branch }}</h2>
            <span class="tag ai num">AI 초안 · {{ clock(draft.created_at, now) }}</span>
          </div>
          <p v-if="draft.stale" class="stale">초안을 만든 뒤 push가 더 쌓였어요. [다시 만들기]를 누르면 새 push까지 반영해요.</p>
          <p class="say">AI가 쓴 초안이에요. 내용이 맞는지 확인하고, 체크리스트는 직접 체크하세요.</p>

          <label class="field"><span>제목</span><input v-model="title" type="text" /></label>
          <div class="field">
            <label for="mr-issue">관련 이슈</label>
            <select id="mr-issue" :value="isOpen(issueIid) ? issueIid : issueIid ? 'off' : ''" @change="pickIssue($event.target.value)">
              <option v-if="issueIid && !isOpen(issueIid)" value="off" disabled>열린 이슈를 골라 주세요</option>
              <option value="">선택 안 함</option>
              <option v-for="i in openIssues" :key="i.iid" :value="i.iid">#{{ i.iid }} {{ i.title }}{{ i.iid === suggested?.iid ? ' (AI 추천)' : '' }}</option>
            </select>
            <p v-if="offList" class="suggest">본문에 적힌 이슈 #{{ issueIid }}: 열린 이슈가 아니에요. 열린 이슈로 다시 고르거나 선택 안 함을 눌러 주세요.</p>
            <p v-else-if="!openIssues.length" class="suggest">열린 이슈가 없거나 목록을 불러오지 못했어요. 이슈 없이도 만들 수 있어요.</p>
            <p v-if="suggested" class="suggest">
              <Sparkles :size="13" :stroke-width="1.5" />AI 추천 #{{ suggested.iid }} {{ suggested.title }}
              <button v-if="suggested.iid !== issueIid" type="button" @click="pickIssue(suggested.iid)">이 이슈로 바꾸기</button>
            </p>
          </div>
          <div class="field"><span>본문</span><LineEditor ref="editor" v-model="body" label="본문" /></div>

          <div class="acts">
            <button type="button" class="app-btn" @click="step = 'pushes'"><ArrowLeft :size="15" :stroke-width="1.5" />push 목록</button>
            <button type="button" class="app-btn" :disabled="making || saving" @click="make"><RotateCw :size="14" :stroke-width="1.5" />{{ making ? 'AI가 쓰는 중이에요' : '다시 만들기' }}</button>
            <button type="button" class="app-btn" :disabled="!dirty || saving || making" @click="save">{{ saving ? '저장하는 중' : saved && !dirty ? '저장했어요' : '임시저장' }}</button>
            <span class="sp"></span>
            <button type="button" class="app-btn" @click="copy(title, 'title')">{{ copied === 'title' ? '복사했어요' : '제목 복사' }}</button>
            <button type="button" class="app-btn" @click="copy(finalBody, 'body')">{{ copied === 'body' ? '복사했어요' : '본문 복사' }}</button>
            <a :href="handoff.url" target="_blank" rel="noopener" class="app-btn primary" @click="handoff.copy && copy(finalBody, 'body')">{{ handoff.label }} <ExternalLink :size="14" :stroke-width="1.5" /></a>
          </div>
          <p v-if="makeError" class="err" role="alert">{{ makeError }} 다른 화면은 그대로 쓸 수 있어요.</p>

          <h3>MR 메시지 출처</h3>
          <p v-if="!sourceGroups.length" class="hint">근거로 표시된 문장이 없어요.</p>
          <div v-for="g in sourceGroups" :key="g.name || 'etc'" class="sgroup">
            <p v-if="g.name" class="sname">{{ g.name }}</p>
            <ul class="sources bylines">
              <li v-for="(s, i) in g.rows" :key="i">
                <button v-if="s.line" type="button" class="ln" :title="s.text" @click="editor.goTo(s.line)">{{ s.line }}번째 줄</button>
                <span v-else class="ln gone" :title="s.text">고친 줄</span>
                <span class="refs">
                  <span v-for="x in refList(s)" :key="x.k" class="kind">
                    <em>{{ x.label }}</em>
                    <template v-for="r in x.ids" :key="r">
                      <a v-if="refUrl(x.k, r)" :href="refUrl(x.k, r)" target="_blank" rel="noopener"><code>{{ r }}</code></a>
                      <code v-else>{{ r }}</code>
                    </template>
                  </span>
                </span>
              </li>
            </ul>
          </div>

          <template v-if="draft.past_mrs?.length">
            <h3>비슷한 MR 이력</h3>
            <ul class="sources">
              <li v-for="m in draft.past_mrs" :key="m.iid">
                <span class="t">!{{ m.iid }} {{ m.title }}</span>
                <span class="refs">
                  <em>{{ cited.has(`!${m.iid}`) ? '근거로 씀' : '참고만 함' }}</em>
                  <a v-if="m.url" :href="m.url" target="_blank" rel="noopener" class="ext">GitLab에서 보기 <ExternalLink :size="12" :stroke-width="1.5" /></a>
                </span>
              </li>
            </ul>
          </template>
        </div>

        <div v-else-if="sel" class="card pane sk" aria-busy="true" aria-label="불러오는 중"></div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.page { max-width: 1240px; }
.grid { display: grid; grid-template-columns: 360px minmax(0, 1fr); gap: 24px; align-items: start; }
.card { background: #fff; border: 1px solid var(--hair); border-radius: 16px; }
.list { padding: 8px; position: sticky; top: 24px; }
.list-title { margin: 8px 12px 10px; font-size: 16px; }
.list-title .count { margin-left: 4px; font-family: var(--body, inherit); font-size: 14px; font-weight: 400; color: var(--ink-2); }
.empty { margin: 4px 10px 12px; font-size: 14px; line-height: 1.6; color: var(--ink-2); }
.br { display: block; width: 100%; text-align: left; padding: 12px; border: 1px solid transparent; border-radius: 12px; background: none; color: var(--ink); }
.br:hover { background: var(--hover); }
.br.on { background: var(--panel); border-color: var(--edge); }
.name { font-family: var(--mono); font-size: 13.5px; word-break: break-all; }
.tag { font-size: 12px; padding: 0 8px; border-radius: 999px; border: 1px solid var(--edge); color: var(--ink-3); white-space: nowrap; }
.tag.ai { border-color: var(--to); color: var(--to); }
.right { min-width: 0; }
.pane { padding: 24px; }
.pane.sk { height: 320px; background: linear-gradient(90deg, #f3f2ee 0%, #ebeae5 40%, #f3f2ee 80%); background-size: 200% 100%; animation: sh 1.2s linear infinite; border: 0; }
@keyframes sh { from { background-position: 200% 0; } to { background-position: -200% 0; } }
@media (prefers-reduced-motion: reduce) { .pane.sk { animation: none; } }
h2 { margin: 0; font-size: 18px; font-weight: 500; word-break: break-all; }
h2.mono { font-family: var(--mono); }
h3 { margin: 28px 0 10px; font-family: var(--title); font-weight: var(--title-weight); font-size: 18px; letter-spacing: -0.01em; }
.hint { margin: 0 0 12px; font-size: 13.5px; color: var(--ink-3); }
.note { margin: 0; padding: 22px; font-size: 14.5px; color: var(--ink-2); background: #fff; border: 1px solid var(--hair); border-radius: 16px; }
.pushes { list-style: none; margin: 0; padding: 0; }
.pushes li { display: grid; grid-template-columns: 88px minmax(0, 1fr); gap: 12px; padding: 14px 0; border-top: 1px solid var(--hair); }
.when b { display: block; font-size: 14px; font-weight: 500; }
.when time { font-size: 12.5px; color: var(--ink-3); }
.fline { display: flex; align-items: flex-start; gap: 10px; margin-top: 12px; } /* 이름표 옆으로 파일 이름이 이어진다 */
.fline .files { flex: 1; min-width: 0; margin-top: 0; }
.flabel { flex: none; font-size: 12.5px; line-height: 22px; color: var(--ink-3); }
.refs code { font-family: var(--mono); font-size: 12px; padding: 1px 7px; border-radius: 6px; background: var(--panel); color: var(--ink-2); word-break: break-all; }
.last { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 18px; padding: 12px 14px; border-radius: 12px; background: var(--panel); font-size: 13.5px; color: var(--ink-2); }
.last span { flex: 1; }
.stale { flex-basis: 100%; margin: 0; padding: 10px 14px; border: 1px solid var(--hair); border-radius: 10px; background: #fff; color: var(--ink); font-size: 13.5px; }
.pane > .stale { margin-top: 14px; }
.make { display: flex; justify-content: flex-end; margin-top: 18px; }
.make + .hint { margin-top: 10px; }
.app-btn:disabled { opacity: .55; cursor: default; }
.app-btn.sm { height: 30px; font-size: 13px; }
.err { margin: 10px 0 0; padding: 10px 14px; border-radius: 10px; background: var(--mark-bg); color: var(--mark-ink); font-size: 13.5px; }
.head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; }
.say { margin: 14px 0 18px; font-size: 14px; color: var(--ink-2); }
.field { display: block; margin-bottom: 14px; }
.field > span, .field > label { display: block; margin-bottom: 6px; font-size: 13px; color: var(--ink-3); }
.field input, .field select { width: 100%; border: 1px solid var(--edge); border-radius: 10px; padding: 10px 12px; font: inherit; color: var(--ink); background: #fff; }
.field input { font-size: 15px; font-weight: 500; }
.field select { height: 42px; font-size: 14px; cursor: pointer; }
.suggest { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin: 8px 0 0; font-size: 13px; color: var(--ink-2); }
.suggest button { padding: 0 4px; border: 0; background: none; color: var(--ink); font-size: 13px; text-decoration: underline; text-underline-offset: 3px; }
.field input:focus, .field select:focus { outline: none; border-color: var(--ink-2); }
.acts { display: flex; flex-wrap: wrap; gap: 8px; }
.acts .sp { flex: 1; }
.sources { list-style: none; margin: 8px 0 0; padding: 0; }
.sources li { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 6px 16px; padding: 10px 0; border-top: 1px solid var(--hair); font-size: 14px; }
.bylines li { display: grid; grid-template-columns: 84px minmax(0, 1fr); align-items: baseline; }
.ln { padding: 0; border: 0; background: none; text-align: left; font-size: 14px; color: var(--ink); }
button.ln:hover { text-decoration: underline; text-underline-offset: 3px; }
.ln.gone { color: var(--ink-3); }
.refs { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.refs em { font-style: normal; font-size: 12px; color: var(--ink-3); }
.refs .kind { display: inline-flex; flex-wrap: wrap; gap: 4px; align-items: center; }
.refs a { text-decoration: none; }
.refs a code { color: var(--ink); }
.refs a:hover code { text-decoration: underline; }
.refs .ext { display: inline-flex; align-items: center; gap: 3px; font-size: 12.5px; color: var(--ink-2); }
.sgroup + .sgroup { margin-top: 10px; }
.sname { margin: 12px 0 0; font-size: 13px; color: var(--ink-3); }
@media (max-width: 944px) {
  .grid { grid-template-columns: 1fr; }
  .list { position: static; }
}
@media (max-width: 760px) {
  .pane { padding: 16px; }
  .pushes li { grid-template-columns: 1fr; gap: 4px; }
  .make { flex-direction: column; align-items: stretch; }
}
</style>
