<script setup>
// 논의가 몰리는 파일 (명세 F1307): HDFS의 최근 7일 파티션을 Spark가 읽어 계산한 결과.
// 커밋과 코드 줄 코멘트가 몰린 파일 순서, 오른쪽 작은 막대는 날짜별(7일) 추이
import { computed, onMounted, ref } from 'vue'
import { api, errorText } from '../api.js'

const data = ref(null)
const error = ref('')
onMounted(async () => {
  try { data.value = await api.fileTrends(8) } catch (e) { error.value = errorText(e) }
})
const files = computed(() => data.value?.files || [])
const peak = computed(() => Math.max(1, ...files.value.flatMap((f) => f.daily.map((d) => d.commits + d.code_comments))))
const bar = (d) => `${Math.max(6, Math.round(((d.commits + d.code_comments) / peak.value) * 100))}%`
// 긴 경로는 앞을 줄이고 파일 이름은 남긴다
const short = (p) => (p.length <= 42 ? p : `…${p.slice(-41)}`)
</script>

<template>
  <section class="block">
    <div class="bh">
      <h2>논의가 몰리는 파일</h2>
    </div>
    <p v-if="error" class="note">{{ error }}</p>
    <p v-else-if="data && !files.length" class="note">아직 계산된 결과가 없어요. 매일 새벽 0시 30분에 계산해요.</p>
    <ol v-else-if="files.length" class="card">
      <li v-for="(f, i) in files" :key="f.path">
        <span class="rk num">{{ i + 1 }}</span>
        <div class="p">
          <b class="mono" :title="f.path">{{ short(f.path) }}</b>
          <small class="num">커밋 {{ f.commits }} · 코드 코멘트 {{ f.code_comments }} · {{ f.authors }}명</small>
        </div>
        <span class="spark" :aria-label="`날짜별 ${f.daily.map((d) => d.commits + d.code_comments).join(', ')}`">
          <i v-for="d in f.daily" :key="d.day" :class="{ z: !(d.commits + d.code_comments) }" :style="{ height: bar(d) }" :title="`${d.day} 커밋 ${d.commits} · 코멘트 ${d.code_comments}`"></i>
        </span>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.block { margin-top: var(--section-gap, 120px); }
.bh { display: flex; align-items: baseline; gap: 14px; flex-wrap: wrap; margin-bottom: 28px; padding-bottom: 14px; border-bottom: 1px solid var(--hair); }
h2 { margin: 0; font-family: var(--title); font-weight: var(--title-weight); font-size: 28px; letter-spacing: -0.02em; color: var(--ink); }
.bh p, .note { margin: 0; font-size: 14px; color: var(--ink-3); }
.card { list-style: none; margin: 0; padding: 0; background: #fff; border: 1px solid var(--hair); border-radius: 16px; overflow: hidden; }
li { display: grid; grid-template-columns: 28px minmax(0, 1fr) 96px; gap: 14px; align-items: center; padding: 12px 16px; }
li + li { border-top: 1px solid var(--hair); }
.rk { font-size: 13px; color: var(--ink-3); text-align: right; }
.p { min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.p b { font-weight: 500; font-size: 13.5px; color: var(--ink); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mono { font-family: var(--mono); }
.p small { font-size: 12.5px; color: var(--ink-3); }
.spark { display: flex; align-items: flex-end; gap: 3px; height: 26px; }
.spark i { flex: 1; border-radius: 2px; background: var(--ink); }
.spark i.z { background: var(--edge); }
</style>
