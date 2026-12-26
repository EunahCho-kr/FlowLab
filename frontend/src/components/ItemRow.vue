<script setup>
// 항목 한 줄 (레퍼런스: Town 앱 화면의 카드 줄).
//   [넘긴 사람 아바타] 굵은 한 줄: 누가 무엇을 했나 / 회색 둘째 줄: 어떤 MR·이슈인가
//   오른쪽: 기다린 시간(정체면 표시) + 알약 버튼(정체면 검정). 줄을 누르면 상세
//   side = received(내 차례) | sent(내가 보낸 것) | team(팀 현황: owner의 차례)
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { kindOf, COMMENT_PREFIX } from '../kinds.js'
import { since } from '../time.js'
import { markHtml } from '../search.js'

const props = defineProps({
  item: { type: Object, required: true },
  side: { type: String, required: true },
  meId: { type: Number, default: null },
  owner: { type: Object, default: null },
  now: { type: Number, required: true },
  compact: { type: Boolean, default: false },
  // 현황 검색에 걸렸으면 { title_html, snippet_html }: 검색어가 강조된 제목(둘째 줄)과 본문 조각(셋째 줄). 서버가 이스케이프한 값
  match: { type: Object, default: null },
  // 검색어: 첫째·둘째 줄에서 이 단어들을 강조한다 (화면 글로 걸렸든 원문으로 걸렸든)
  q: { type: String, default: '' },
})
const router = useRouter()
const k = computed(() => kindOf(props.item.kind))
const isGap = computed(() => props.item.status === 'gap')
const pending = computed(() => props.item.recipients.filter((r) => !r.dismissed))
const names = computed(() => pending.value.map((r) => r.name).join(', '))
const mine = computed(() => props.side === 'received' || (props.side === 'team' && props.owner?.member_id === props.meId))
const pf = computed(() => (['comment', 'issue_comment'].includes(props.item.kind) && props.item.subtype ? `[${COMMENT_PREFIX[props.item.subtype]}] ` : ''))
const actor = computed(() => (props.item.actor.member_id === props.meId ? '내가' : `${props.item.actor.name}님이`))
// 받는 쪽 이름: 받은 것은 "나를", 보낸 것은 "○○님을", 팀 현황은 그 칸 주인
const target = computed(() => {
  if (props.side === 'received') return { obj: '나를', who: '나' }
  if (props.side === 'sent') return { obj: `${names.value}님을`, who: `${names.value}님` }
  const o = props.owner
  return o?.member_id === props.meId ? { obj: '나를', who: '나' } : { obj: `${o?.name}님을`, who: `${o?.name}님` }
})
const LINE = {
  review: (a, t) => `${a} ${t.obj} 리뷰어로 지정했어요`,
  comment: (a, t, p) => `${a} ${t.who}에게 ${p}코멘트를 남겼어요`,
  issue_comment: (a, t, p) => `${a} ${t.who}에게 이슈 ${p}코멘트를 남겼어요`,
  merge: (a, t) => (t.who === '나' ? '승인했어요. 이제 머지할 차례예요' : `${t.who}이 승인했어요. 머지를 기다려요`),
  issue: (a, t) => `${a} ${t.obj} 담당자로 지정했어요`,
}
const line = computed(() => {
  const m = LINE[props.item.kind]
  return m ? m(actor.value, target.value, pf.value) : props.item.title
})
const sub = computed(() => [props.item.title, props.item.target?.branch].filter(Boolean).join(' · '))
const snippet = computed(() => (props.match?.snippet_html?.includes('<mark>') ? props.match.snippet_html : null))
const face = computed(() => (props.side === 'sent' ? pending.value[0] : props.item.actor))
const faceMe = computed(() => face.value?.member_id === props.meId)
const go = computed(() => (mine.value ? props.item.go_text || k.value.go : 'GitLab에서 보기'))
const open = () => router.push(`/app/items/${props.item.id}`)
</script>

<template>
  <div class="row" :class="{ compact }" role="link" tabindex="0" @click="open" @keydown.enter="open">
    <span class="av" :class="faceMe ? 'to' : 'from'">{{ face?.name?.slice(0, 1) || '?' }}</span>
    <div class="t">
      <!-- eslint-disable vue/no-v-html -- markHtml이 이스케이프하고 <mark>만 넣은 값 -->
      <p class="l1" v-html="markHtml(line, q)"></p>
      <p class="l2" v-html="markHtml(sub, q)"></p>
      <!-- eslint-enable vue/no-v-html -->
      <!-- eslint-disable-next-line vue/no-v-html -- 서버가 이스케이프하고 <mark>만 남긴 값 -->
      <p v-if="snippet" class="l3" v-html="snippet"></p>
    </div>
    <div class="meta">
      <span v-if="isGap" class="mark">정체</span>
      <span class="num el">{{ since(item.changed_at, now) }}</span>
    </div>
    <a v-if="item.target?.url && !compact" :href="item.target.url" target="_blank" rel="noopener" class="app-btn sm"
       :class="{ primary: mine && isGap }" @click.stop>{{ go }}</a>
  </div>
</template>

<style scoped>
.row { display: grid; grid-template-columns: 32px minmax(0, 1fr) auto auto; gap: 18px; align-items: center; padding: 20px 22px; cursor: pointer; }
.row + .row { border-top: 1px solid var(--hair); }
.row.compact { grid-template-columns: 28px minmax(0, 1fr) auto; gap: 14px; padding: 14px 16px; }
.row:hover { background: #fbfbf9; }
.av { width: 32px; height: 32px; border-radius: 50%; display: grid; place-items: center; font-size: 13px; font-weight: 500; color: #fff; }
.compact .av { width: 28px; height: 28px; }
.av.from { background: var(--from); } .av.to { background: var(--to); }
.t { min-width: 0; }
.l1 { margin: 0; font-size: 15px; font-weight: 500; color: var(--ink); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; letter-spacing: -0.01em; }
.l2 { margin: 6px 0 0; font-size: 13.5px; color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.l3 { margin: 6px 0 0; font-size: 13.5px; line-height: 1.55; color: var(--ink-2); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.l1 :deep(mark), .l2 :deep(mark), .l3 :deep(mark) { background: var(--mark-bg); color: var(--mark-ink); padding: 0 2px; border-radius: 3px; }
.meta { display: flex; align-items: center; gap: 12px; font-size: 13px; white-space: nowrap; }
.el { color: var(--ink-3); }
.mark { font-size: 12.5px; }
.app-btn.sm { height: 32px; font-size: 13.5px; padding: 0 14px; }
@media (max-width: 760px) {
  .row { grid-template-columns: 32px minmax(0, 1fr); row-gap: 8px; }
  .meta { grid-column: 2; }
  .app-btn.sm { display: none; }
}
</style>
