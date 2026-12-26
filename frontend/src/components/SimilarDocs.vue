<script setup>
// 항목 상세 "비슷한 요청 추천" (명세 F1305). Airflow가 매시간 미리 계산한 추천을 순위대로 보여 준다.
// 질문한 사람이 보고 있으면 [이 논의로 해결]: 답글 문구("해결했어요 (참고: 링크)")를 복사하고 이 항목의 GitLab 스레드를 연다.
// 닫는 건 여전히 GitLab 답글이다 (판정규칙 v2.2, 대시보드 버튼으로는 안 닫는다)
import { computed, ref, watch } from 'vue'
import { api, errorText } from '../api.js'
import { COMMENT_PREFIX } from '../kinds.js'
import { clock } from '../time.js'
import { ExternalLink } from 'lucide-vue-next'

const props = defineProps({ item: { type: Object, required: true }, now: { type: Number, required: true } })
const data = ref(null)
const error = ref('')
const copied = ref(null)
const MAX = 3 // 연관 높은 순(rank)으로 먼저 보여 줄 개수. 나머지는 접어 둔다
const open = ref(false)

async function load() {
  data.value = null; error.value = ''; copied.value = null; open.value = false
  try { data.value = await api.similar(props.item.id) } catch (e) { error.value = errorText(e) }
}
watch(() => props.item.id, load, { immediate: true })

const list = computed(() => data.value?.similar || [])
const shown = computed(() => (open.value ? list.value : list.value.slice(0, MAX)))
const STATE = { resolved: '해결됨', open: '열림', opened: '열림', merged: '머지됨', closed: '닫힘' }
const KIND = { thread: '코멘트 스레드', mr: 'MR', issue: '이슈', mm: 'MM 메시지' }
const where = (d) => [KIND[d.kind], d.mr_iid ? `!${d.mr_iid}` : d.issue_iid ? `#${d.issue_iid}` : ''].filter(Boolean).join(' ')

async function resolveWith(rec) {
  try { await navigator.clipboard.writeText(rec.resolve_reply) } catch { /* 복사가 막혀도 문구는 화면에 보인다 */ }
  copied.value = rec.rank
  if (props.item.target?.url) window.open(props.item.target.url, '_blank', 'noopener')
}
</script>

<template>
  <h2>비슷한 요청 추천</h2>
  <p v-if="error" class="note">{{ error }}</p>
  <p v-else-if="data && !data.computed" class="note">아직 비슷한 요청을 찾지 못했어요. 매시 20분에 다시 찾아요.</p>
  <template v-else-if="list.length">
    <p v-if="data.can_self_resolve" class="note">여기서 답을 찾았다면, 질문한 사람이 그 코멘트에 "해결했어요" 답글을 달아도 닫혀요.</p>
    <div class="card">
      <div v-for="r in shown" :key="r.rank" class="rec">
        <div class="top">
          <span class="where">{{ where(r.doc) }}<template v-if="r.doc.prefix"> · {{ COMMENT_PREFIX[r.doc.prefix] }}</template></span>
          <span class="st" :class="r.doc.state">{{ STATE[r.doc.state] || r.doc.state }}</span>
          <time class="num">{{ clock(r.doc.created_at, now) }}</time>
        </div>
        <p class="title">{{ r.doc.title }}</p>
        <p class="why"><span v-for="w in r.reasons" :key="w">{{ w }}</span></p>
        <div class="acts">
          <a v-if="r.doc.url" :href="r.doc.url" target="_blank" rel="noopener" class="app-btn sm">GitLab에서 보기 <ExternalLink :size="13" :stroke-width="1.5" /></a>
          <RouterLink v-if="r.item_id" :to="`/app/items/${r.item_id}`" class="app-btn sm">항목 열기</RouterLink>
          <button v-if="r.resolve_reply" type="button" class="app-btn sm primary" @click="resolveWith(r)">이 논의로 해결</button>
        </div>
        <p v-if="copied === r.rank" class="copied">답글 문구를 복사했어요. 열린 GitLab 스레드에 붙여 넣고 올리면 이 항목이 닫혀요.<code>{{ r.resolve_reply }}</code></p>
      </div>
      <button v-if="list.length > MAX" type="button" class="more num" :aria-expanded="open" @click="open = !open">{{ open ? '접기' : `${list.length - MAX}개 더 보기` }}</button>
    </div>
  </template>
  <p v-else-if="data" class="note">추천할 비슷한 요청이 없어요.</p>
</template>

<style scoped>
h2 { margin: 40px 0 14px; font-family: var(--title); font-weight: var(--title-weight); font-size: 24px; letter-spacing: -0.02em; }
.note { margin: 0 0 12px; font-size: 14px; color: var(--ink-3); }
.card { background: #fff; border: 1px solid var(--hair); border-radius: 16px; overflow: hidden; }
.rec { padding: 16px; }
.rec + .rec { border-top: 1px solid var(--hair); }
.top { display: flex; align-items: center; gap: 10px; font-size: 13px; color: var(--ink-2); }
.top time { margin-left: auto; color: var(--ink-3); }
.st { font-size: 12.5px; padding: 0 8px; border-radius: 999px; border: 1px solid var(--edge); color: var(--ink-2); }
.st.resolved, .st.merged { border-color: var(--sage); color: var(--sage); }
.title { margin: 6px 0 0; font-size: 15px; font-weight: 500; color: var(--ink); }
.why { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 0; }
.why span { font-size: 12.5px; padding: 1px 8px; border-radius: 999px; background: var(--panel); color: var(--ink-2); }
.acts { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.app-btn.sm { height: 32px; font-size: 13.5px; padding: 0 14px; }
.copied { margin: 12px 0 0; padding: 12px 14px; border-radius: 12px; background: var(--mark-bg); color: var(--mark-ink); font-size: 13.5px; line-height: 1.6; }
.more { display: block; width: 100%; height: 44px; border: 0; border-top: 1px solid var(--hair); background: none; font-size: 13.5px; color: var(--ink-2); cursor: pointer; }
.more:hover { background: #fbfbf9; color: var(--ink); }
.copied code { display: block; margin-top: 6px; font-family: var(--mono); font-size: 12.5px; word-break: break-all; }
</style>
