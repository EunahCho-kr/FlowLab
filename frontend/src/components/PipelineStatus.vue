<script setup>
// 파이프라인 상태 (명세 F1311): 수집 → 논의 문서 → 검색 색인 → 추천 → HDFS 단계별 건수와 최신 시각,
// 가공이 빈 건수, 단계별 마지막 실행(pipeline_runs)
import { onMounted, ref } from 'vue'
import { api } from '../api.js'
import { clock } from '../time.js'
import { ArrowRight } from 'lucide-vue-next'

const data = ref(null)
const error = ref('')
const now = ref(Date.now())
async function load() {
  error.value = ''
  try { data.value = await api.pipelineStatus() } catch (e) { error.value = e.message }
  now.value = Date.now()
}
onMounted(load)

const STAGE = { collect: '주기 수집', hdfs_load: 'HDFS 적재', daily_report: '팀 소통 일지', file_trends: '파일 추이',
  search_index: '검색 색인', recommend: '추천 계산', embed_retry: '임베딩 다시 만들기' }
const n = (v) => (v === null || v === undefined ? '확인 안 됨' : v.toLocaleString('ko-KR'))
</script>

<template>
  <div class="panel">
    <div class="head">
      <h2>파이프라인 상태</h2>
      <button class="app-btn sm" @click="load">다시 보기</button>
    </div>
    <p v-if="error" class="bad">{{ error }}</p>
    <template v-else-if="data">
      <ol class="flow">
        <template v-for="(s, i) in data.stages" :key="s.key">
          <li>
            <small>{{ s.label }}</small>
            <b class="num">{{ n(s.count) }}</b>
            <em class="num">{{ s.day ? `${s.day} · ` : '' }}{{ s.latest_at ? clock(s.latest_at, now) : '아직 없음' }}</em>
          </li>
          <li v-if="i < data.stages.length - 1" class="arrow"><ArrowRight :size="16" :stroke-width="1.5" /></li>
        </template>
      </ol>
      <dl class="facts">
        <dt>웹훅 마지막 수신</dt><dd class="num">{{ data.latest_webhook_at ? clock(data.latest_webhook_at, now) : '없음' }}</dd>
        <dt>주기 수집 마지막</dt><dd class="num">{{ data.latest_backfill_at ? clock(data.latest_backfill_at, now) : '아직 메운 것 없음' }}</dd>
        <dt>임베딩이 빈 문서</dt><dd class="num">{{ data.embedding_missing }}개</dd>
        <dt>검색 색인 대조</dt><dd :class="{ bad: data.search_matches_docs === false }">{{ data.search_matches_docs === null ? '검색 서버 확인 안 됨' : data.search_matches_docs ? '원본과 건수가 같아요' : '원본과 건수가 달라요' }}</dd>
      </dl>
      <table v-if="data.runs.length">
        <thead><tr><th>단계</th><th>마지막 실행</th><th>결과</th><th>내용</th></tr></thead>
        <tbody>
          <tr v-for="r in data.runs" :key="r.stage">
            <td>{{ STAGE[r.stage] || r.stage }}</td>
            <td class="num">{{ clock(r.finished_at, now) }}</td>
            <td><span class="ok" :class="{ no: !r.ok }">{{ r.ok ? '정상' : '실패' }}</span></td>
            <!-- 프로젝트별 줄이 아직 없는 단계(임베딩 재시도 등)는 모든 프로젝트 합계 줄이다 -->
            <td class="msg"><span v-if="r.project_id == null" class="all">전체</span>{{ r.message }}</td>
          </tr>
        </tbody>
      </table>
    </template>
  </div>
</template>

<style scoped>
.panel { padding: 28px 0; border-top: 1px solid var(--hair); }
.head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 16px; }
.head h2 { margin: 0; font-family: var(--title); font-weight: var(--title-weight); font-size: 24px; letter-spacing: -0.02em; color: var(--ink); }
.app-btn.sm { height: 32px; font-size: 13.5px; padding: 0 14px; }
.msg .all { margin-right: 6px; padding: 1px 6px; border-radius: 6px; background: var(--hover); font-size: 12px; color: var(--ink-3); }
.bad { color: var(--mark-ink); }
.flow { list-style: none; margin: 0; padding: 0; display: flex; align-items: stretch; gap: 8px; overflow-x: auto; }
.flow li:not(.arrow) { flex: 1 1 0; min-width: 132px; display: flex; flex-direction: column; gap: 4px; padding: 14px 16px; background: #fff;
  border: 1px solid var(--hair); border-radius: 16px; }
.flow small { font-size: 13px; color: var(--ink-2); }
.flow b { font-size: 26px; font-weight: 600; color: var(--ink); letter-spacing: -0.02em; }
.flow em { font-style: normal; font-size: 12.5px; color: var(--ink-3); }
.arrow { flex: 0 0 auto; display: flex; align-items: center; justify-content: center; width: 28px; color: var(--ink-3); }
.facts { display: grid; grid-template-columns: 140px 1fr; gap: 10px 16px; margin: 20px 0; font-size: 14px; }
.facts dt { color: var(--ink-3); }
.facts dd { margin: 0; color: var(--ink); }
table { width: 100%; border-collapse: collapse; font-size: 14px; background: #fff; border: 1px solid var(--hair); border-radius: 16px; overflow: hidden; }
th { text-align: left; font-weight: 400; color: var(--ink-3); font-size: 13px; padding: 10px 14px; border-bottom: 1px solid var(--hair); }
td { padding: 10px 14px; border-bottom: 1px solid var(--hair); color: var(--ink); white-space: nowrap; }
tr:last-child td { border-bottom: 0; }
td.msg { white-space: normal; color: var(--ink-2); font-size: 13px; }
.ok { font-size: 12.5px; padding: 1px 8px; border-radius: 999px; border: 1px solid var(--sage); color: var(--sage); }
.ok.no { border-color: var(--mark-strong); color: var(--mark-ink); background: var(--mark-bg); }
@media (max-width: 760px) { table { display: block; overflow-x: auto; } }
</style>
