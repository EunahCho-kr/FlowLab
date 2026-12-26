<script setup>
// 처음 불러오는 동안은 회색 자리표시, 실패하면 이유 + [다시 시도]. 이미 데이터가 있으면 화면은 두고 위에 한 줄만 띄운다
import { computed } from 'vue'
const props = defineProps({
  error: { type: String, default: '' },
  hasData: { type: Boolean, default: false },
  rows: { type: Number, default: 4 },
})
defineEmits(['retry'])
// 5xx·네트워크 실패는 숫자 대신 무슨 일인지로 보여준다
const reason = computed(() => {
  const e = props.error
  if (/\(50[0234]\)|Failed to fetch|NetworkError/.test(e)) return '서버가 응답하지 않아요. 잠시 뒤 다시 시도해 주세요'
  return e
})
</script>

<template>
  <div v-if="error" class="err" :class="{ inline: hasData }" role="alert">
    <span>{{ hasData ? '새로 불러오지 못했어요. 보이는 내용은 마지막으로 받은 것이에요' : '불러오지 못했어요' }}<small> · {{ reason }}</small></span>
    <button class="app-btn" @click="$emit('retry')">다시 시도</button>
  </div>
  <div v-else-if="!hasData" class="sk" aria-busy="true" aria-label="불러오는 중">
    <i class="bar w30"></i>
    <i class="bar w60"></i>
    <i v-for="n in rows" :key="n" class="row"></i>
  </div>
</template>

<style scoped>
.err { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 14px 18px; border-radius: 16px;
  background: #fff; border: 1px solid var(--hair); color: var(--ink); font-size: 14.5px; margin-bottom: 20px; }
.err:not(.inline) { padding: 22px; }
.err > span::before { content: '알림'; margin-right: 10px; font-size: 12.5px; background: var(--mark-bg); color: var(--mark-ink); padding: 1px 6px; border-radius: 4px; }
.err small { color: var(--ink-3); }
.sk { display: flex; flex-direction: column; gap: 12px; }
.sk i { display: block; border-radius: 12px; background: linear-gradient(90deg, #f3f2ee 0%, #ebeae5 40%, #f3f2ee 80%);
  background-size: 200% 100%; animation: sh 1.2s linear infinite; }
.bar { height: 40px; width: 60%; } .w30 { width: 30%; height: 14px; } .w60 { margin-bottom: 18px; }
.row { height: 64px; }
@keyframes sh { from { background-position: 200% 0; } to { background-position: -200% 0; } }
@media (prefers-reduced-motion: reduce) { .sk i { animation: none; } }
</style>
