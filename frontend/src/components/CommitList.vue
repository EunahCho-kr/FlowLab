<script setup>
// push 하나의 커밋 (MR 메시지 작성). 최신 순으로 3개만 보여 주고, 더 있으면 [… 외 N개]를 눌러 모두 펼친다
import { computed, ref, watch } from 'vue'

const MAX = 3
const props = defineProps({ commits: { type: Array, required: true } }) // 서버는 오래된 순으로 준다
const open = ref(false)
watch(() => props.commits, () => { open.value = false })
const latest = computed(() => [...props.commits].reverse())
const shown = computed(() => (open.value ? latest.value : latest.value.slice(0, MAX)))
const hidden = computed(() => latest.value.length - MAX)
</script>

<template>
  <div>
    <p v-for="c in shown" :key="c.sha" class="commit"><code>{{ c.sha }}</code><span>{{ c.message }}</span></p>
    <button v-if="hidden > 0" type="button" class="more num" :aria-expanded="open"
      :aria-label="open ? '커밋 목록 접기' : `커밋 ${hidden}개 더 보기`" @click="open = !open">{{ open ? '접기' : `… 외 ${hidden}개` }}</button>
  </div>
</template>

<style scoped>
.commit { display: flex; gap: 10px; align-items: baseline; margin: 0 0 4px; font-size: 14px; color: var(--ink); }
.commit code { flex: none; font-family: var(--mono); font-size: 12.5px; color: var(--ink-3); }
.commit span { min-width: 0; overflow-wrap: anywhere; }
.more { height: 22px; margin-left: -8px; padding: 0 8px; border: 0; border-radius: 6px; background: none; color: var(--ink-2); font-size: 12.5px; line-height: 22px; cursor: pointer; }
.more:hover { background: var(--hover); color: var(--ink); }
</style>
