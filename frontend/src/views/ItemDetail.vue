<script setup>
// 항목 상세 (/app/items/:id, API 4.6). MM 알림 링크(/items/{id})도 여기로 온다. 닫힌 항목도 열린다.
// 화면에서 항목을 바꾸는 버튼은 없다. 닫는 건 GitLab에서 한다.
import { computed, inject, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api.js'
import { kindOf, prefixOf, COMMENT_PREFIX, STATUS } from '../kinds.js'
import { clock, untilDue, since } from '../time.js'
import { setTitle } from '../router.js'
import LoadState from '../components/LoadState.vue'
import SimilarDocs from '../components/SimilarDocs.vue'
import { ArrowLeft } from 'lucide-vue-next'

const props = defineProps({ me: { type: Object, default: null } })
const route = useRoute()
const router = useRouter()
// 12/20: 나의 현황에서 왔으면 브라우저 뒤로가기처럼 돌아가 보던 탭(?view=)을 살린다. MM 알림 링크로 바로 왔으면 /app
function goBack() {
  const back = window.history.state?.back
  if (typeof back === 'string' && back.startsWith('/app') && !back.startsWith('/app/items')) router.back()
  else router.push('/app')
}
const project = inject('project', null)
const item = ref(null)
const error = ref('')
const now = ref(Date.now())

async function load() {
  error.value = ''
  try {
    item.value = await api.item(route.params.id)
    setTitle(name.value)
    // MM 알림 링크로 다른 프로젝트 항목을 열면 드롭다운을 그 프로젝트로 맞춘다 (v0.4. 본문이 한 번 다시 그려진다)
    const pid = item.value.project_id
    if (project && pid && pid !== project.projectId.value) project.selectProject(pid, { stay: true })
  } catch (e) {
    error.value = e.status === 404 ? '없는 항목이에요. 링크가 잘못됐거나 지워진 항목이에요' : e.message
  }
  now.value = Date.now()
}
watch(() => route.params.id, load, { immediate: true })

// 큰 제목은 항목 이름: "MR !28 [제안] 코멘트", "MR !7 리뷰 요청", "이슈 #18 처리"
const TAIL = { review: '리뷰 요청', comment: '코멘트', issue_comment: '코멘트', merge: '머지 대기', issue: '처리' }
const name = computed(() => {
  const i = item.value
  const t = i?.target || {}
  const onIssue = ['issue', 'issue_comment'].includes(i?.kind)
  const no = onIssue ? t.issue_iid : t.mr_iid
  if (!no || !TAIL[i.kind]) return i?.title || ''
  return `${onIssue ? `이슈 #${no}` : `MR !${no}`} ${prefixOf(i)}${TAIL[i.kind]}`
})
// 제목 아래 한 줄: MR·이슈의 원래 제목(번호 뺌). 바로 아래 댓글에 같은 글이 있으면 안 보여 준다
const about = computed(() => {
  const t = (item.value?.title || '').replace(/^(MR\s*)?[!#]\d+\s*(—\s*)?/, '').trim()
  return name.value === item.value?.title || (d.value.thread?.notes || []).some((n) => n.body.includes(t)) ? '' : t
})
const k = computed(() => item.value && kindOf(item.value.kind))
// GitLab 댓글 원문은 마크다운이라 ~ * _ 같은 글자 앞에 \가 붙어 온다(\~). 화면에서는 \를 뗀다
const plain = (t) => (t || '').replace(/\\([\\`*_{}\[\]()#+\-.!~|>])/g, '$1')
const d = computed(() => item.value?.detail || {})
const open = computed(() => ['waiting', 'gap'].includes(item.value?.status))
const mine = computed(() => open.value && props.me && item.value.recipients.some((r) => r.member_id === props.me.member_id && !r.dismissed))
const goText = computed(() => (mine.value ? `GitLab에서 ${item.value.go_text || k.value.go}` : 'GitLab에서 보기'))
const statusText = computed(() => {
  const i = item.value
  if (i.status === 'gap') return `정체 · ${since(i.gap_at, now.value)}`
  if (i.status === 'waiting') return `대기 · ${since(i.changed_at, now.value)}`
  return STATUS[i.status]
})
const initial = (n) => n.slice(0, 1)
const meId = computed(() => props.me?.member_id)
const isMe = (m) => meId.value && m.member_id === meId.value
const leftCount = computed(() => (d.value.mr_comments || []).filter((c) => ['waiting', 'gap'].includes(c.status)).length)
</script>

<template>
  <section v-if="item" class="detail">
    <RouterLink to="/app" class="back" @click.prevent="goBack"><ArrowLeft :size="16" :stroke-width="1.5" />나의 현황</RouterLink>

    <!-- 제목은 왼쪽, GitLab 가는 버튼은 오른쪽 (12/22) -->
    <header class="hero">
      <div class="ttl">
        <p class="kind">
          <span v-if="item.status === 'gap'" class="mark">{{ statusText }}</span><span v-else class="st">{{ statusText }}</span></p>
        <h1>{{ name }}</h1>
        <p v-if="about" class="about">{{ about }}</p>
      </div>
      <div class="acts">
        <a v-if="item.target.url" :href="item.target.url" target="_blank" rel="noopener" class="app-btn" :class="{ primary: mine }">{{ goText }}</a>
      </div>
    </header>
    <p v-if="error" class="error">{{ error }}</p>

    <!-- 위에서 아래로 한 줄: 댓글 → 항목 정보 → 이 MR의 코멘트 → 비슷한 요청 추천 → 이력 -->
    <div class="layout">
      <div class="main">
        <div v-if="d.thread" class="card thread">
          <!-- 몇 번째 줄인지는 안 보여 준다: GitLab으로 가면 그 코멘트 자리로 바로 간다 (12/22) -->
          <p v-if="d.thread.position" class="pos">{{ d.thread.position.file }}</p>
          <div v-for="(n, i) in d.thread.notes" :key="i" class="note" :class="{ done: n.resolved_mark }">
            <span class="av" :class="isMe(n.author) ? 'to' : 'from'">{{ initial(n.author.name) }}</span>
            <div><b>{{ n.author.name }}</b><time class="num">{{ clock(n.at, now) }}</time><p>{{ plain(n.body) }}</p></div>
          </div>
        </div>

        <div v-if="item.summary.length && !d.thread" class="card thread">
          <div class="note">
            <span class="av from">{{ initial(item.actor.name) }}</span>
            <div><b>{{ item.actor.name }}</b><time class="num">{{ clock(item.changed_at, now) }}</time><p v-for="(t, i) in item.summary" :key="i">{{ t }}</p></div>
          </div>
        </div>

        <!-- 항목 정보 + 닫히는 조건: 한 상자 안에서 좌우로 -->
        <section class="props" aria-label="항목 정보">
          <div>
          <h3>항목 정보</h3>
          <dl>
            <dt>종류</dt><dd>{{ k.label }}</dd>
            <dt>상태</dt><dd><span v-if="item.status === 'gap'" class="mark">정체</span><template v-else>{{ STATUS[item.status] }}</template></dd>
            <template v-for="t in d.turn?.now || []" :key="'n' + t.member.member_id">
              <dt>받은 사람</dt>
              <dd><span class="mini" :class="isMe(t.member) ? 'to' : 'from'">{{ initial(t.member.name) }}</span>{{ t.member.name }}</dd>
            </template>
            <template v-for="t in d.turn?.waiting || []" :key="'w' + t.member.member_id">
              <dt>보낸 사람</dt>
              <dd><span class="mini" :class="isMe(t.member) ? 'to' : 'from'">{{ initial(t.member.name) }}</span>{{ t.member.name }}</dd>
            </template>
            <template v-if="item.target.branch"><dt>브랜치</dt><dd class="mono">{{ item.target.branch }}</dd></template>
            <dt>발생 시점</dt><dd class="num">{{ clock(item.changed_at, now) }}</dd>
            <template v-if="open"><dt>{{ item.status === 'gap' ? '정체 시점' : '정체까지' }}</dt><dd class="num">{{ item.status === 'gap' ? clock(item.gap_at, now) : (untilDue(item.due_at, now) || '곧') }}</dd></template>
            <template v-if="!open && item.resolved_at"><dt>닫힌 때</dt><dd class="num">{{ clock(item.resolved_at, now) }}</dd></template>
          </dl>
          </div>

          <div v-if="d.close_conditions?.length">
            <h3>닫히는 조건</h3>
            <ul class="conds">
              <li v-for="(c, i) in d.close_conditions" :key="i" :class="{ met: c.met }">
                <i></i><span>{{ c.text }}</span><em class="num">{{ c.met ? clock(c.at, now) : '' }}</em>
              </li>
            </ul>
          </div>
        </section>

        <!-- 이 MR의 머리말 코멘트 모아보기: 항목 정보 바로 밑 (12/22). 누르면 그 코멘트 항목으로 -->
        <section v-if="d.mr_comments?.length" class="mrcs" aria-label="이 MR의 코멘트">
          <h2>이 MR의 코멘트<small class="num">{{ d.mr_comments.length }}개 · 남음 {{ leftCount }}</small></h2>
          <div class="card">
            <component :is="c.is_this ? 'div' : 'RouterLink'" v-for="c in d.mr_comments" :key="c.item_id" :to="c.is_this ? undefined : `/app/items/${c.item_id}`" class="mrc" :class="{ this: c.is_this }">
              <span class="pf">{{ COMMENT_PREFIX[c.prefix] }}</span>
              <span class="t">{{ c.text }}<small v-if="c.is_this"> · 지금 보는 항목</small></span>
              <span v-if="c.status === 'resolved'" class="ok num">해결 {{ clock(c.resolved_at, now) }}</span>
              <span v-else-if="c.status === 'dismissed'" class="left">닫힘</span>
              <span v-else class="left">남음</span>
            </component>
          </div>
        </section>

        <SimilarDocs :item="item" :now="now" />

        <h2>처리 이력</h2>
        <ol class="hist">
          <li v-for="(h, i) in d.history || []" :key="i" :class="h.type"><time class="num">{{ clock(h.at, now) }}</time><span>{{ h.text }}</span></li>
          <li v-if="item.status === 'waiting'" class="future"><time class="num">{{ clock(item.due_at, now) }}</time><span>그때까지 안 닫히면 정체, 팀 채널에 알림 한 번</span></li>
        </ol>
      </div>
    </div>
  </section>
  <section v-else>
    <RouterLink to="/app" class="back" @click.prevent="goBack"><ArrowLeft :size="16" :stroke-width="1.5" />나의 현황</RouterLink>
    <div style="margin-top: 28px"><LoadState :error="error" :rows="3" @retry="load" /></div>
  </section>
</template>

<style scoped>
.detail { max-width: 1080px; margin: 0 auto; }
.back { display: inline-flex; align-items: center; gap: 6px; font-size: 14px; color: var(--ink-3); text-decoration: none; }
.back:hover { color: var(--ink); }
.hero { display: flex; align-items: flex-end; justify-content: space-between; gap: 16px 24px; flex-wrap: wrap; margin: 28px 0 40px; }
.ttl { min-width: 0; }
.kind { display: flex; align-items: center; gap: 10px; margin: 0; font-size: 14px; color: var(--ink-2); }
.kind .mark { font-size: 13px; }
.kind .st { font-size: 13px; color: var(--ink-3); }
h1 { margin: 10px 0 0; font-family: var(--title); font-weight: var(--title-weight); font-size: 40px; line-height: 1.2; letter-spacing: -0.02em; color: var(--ink); }
.about { margin: 10px 0 0; font-size: 16px; color: var(--ink-2); }
.acts { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; flex: none; }
.error { color: var(--mark-ink); }
.card { background: #fff; border: 1px solid var(--hair); border-radius: 16px; overflow: hidden; }
.thread .pos { margin: 0; padding: 10px 16px; font-family: var(--mono); font-size: 12.5px; color: var(--ink-2); background: var(--panel); border-bottom: 1px solid var(--hair); }
.note { display: grid; grid-template-columns: 32px 1fr; gap: 12px; padding: 16px; }
.note + .note { border-top: 1px solid var(--hair); }
.note b { font-size: 14.5px; font-weight: 500; }
.note time { margin-left: 8px; font-size: 12.5px; color: var(--ink-3); }
.note p { margin: 4px 0 0; font-size: 14.5px; line-height: 1.65; color: var(--ink); white-space: pre-wrap; }
.av { width: 32px; height: 32px; border-radius: 50%; display: grid; place-items: center; font-size: 13px; font-weight: 500; color: #fff; }
.av.from, .mini.from { background: var(--from); } .av.to, .mini.to { background: var(--to); }
.main > :deep(h2:first-child) { margin-top: 0; }
h2 { margin: 40px 0 14px; font-family: var(--title); font-weight: var(--title-weight); font-size: 24px; letter-spacing: -0.02em; }
.mrcs h2 { margin-top: 32px; display: flex; align-items: baseline; gap: 10px; }
.mrcs h2 small { font-family: var(--sans); font-size: 13.5px; font-weight: 400; letter-spacing: 0; color: var(--ink-3); }
.mrc { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 12px; align-items: center; padding: 13px 16px; text-decoration: none; color: var(--ink); font-size: 14.5px; }
.mrc + .mrc { border-top: 1px solid var(--hair); }
a.mrc:hover { background: #fbfbf9; }
.mrc.this { background: var(--panel); }
.mrc .pf { font-size: 12.5px; color: var(--ink-2); border: 1px solid var(--edge); border-radius: 999px; padding: 1px 8px; }
.mrc .t { min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mrc small { color: var(--ink-3); }
.mrc .ok { font-size: 13px; color: var(--sage); }
.mrc .left { font-size: 13px; color: var(--ink-3); }
.hist { list-style: none; margin: 0 0 0 4px; padding: 0; border-left: 1px solid var(--edge); }
.hist li { position: relative; display: grid; grid-template-columns: 124px 1fr; gap: 12px; padding: 8px 0 8px 20px; font-size: 14px; color: var(--ink); }
.hist li::before { content: ''; position: absolute; left: -4px; top: 15px; width: 7px; height: 7px; border-radius: 50%; background: var(--ink); }
.hist li.future { color: var(--ink-3); } .hist li.future::before { background: #fff; border: 1px solid var(--ink-3); }
.hist li.gap::before, .hist li.notified::before { background: var(--mark-strong); }
.hist time { font-size: 13px; color: var(--ink-3); white-space: nowrap; } /* 날짜·시간을 한 줄로 */
.props { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 28px 48px; padding: 24px; background: #fff; border: 1px solid var(--hair); border-radius: 16px; }
.main > * + .props { margin-top: 24px; }
h3 { margin: 0 0 14px; padding-bottom: 12px; border-bottom: 1px solid var(--hair); font-size: 15.5px; font-weight: 600; color: var(--ink); }
dl { display: grid; grid-template-columns: 88px 1fr; gap: 10px 12px; margin: 0; font-size: 14px; }
dt { color: var(--ink-3); }
dd { margin: 0; color: var(--ink); display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
dd.mono { font-family: var(--mono); font-size: 12.5px; word-break: break-all; }
.mini { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; font-size: 10.5px; font-weight: 500; color: #fff; }
.conds { list-style: none; margin: 0; padding: 0; }
.conds li { display: grid; grid-template-columns: 14px 1fr auto; gap: 8px; align-items: center; padding: 7px 0; font-size: 14px; color: var(--ink-2); }
.conds li + li { border-top: 1px solid var(--hair); }
.conds i { width: 12px; height: 12px; border-radius: 50%; border: 1px solid var(--ink-3); }
.conds li.met { color: var(--ink); } .conds li.met i { background: var(--sage); border-color: var(--sage); }
.conds em { font-style: normal; font-size: 12.5px; color: var(--ink-3); }
@media (max-width: 860px) {
  h1 { font-size: 30px; }
}
</style>
