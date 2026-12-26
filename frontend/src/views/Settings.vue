<script setup>
// 설정 (/app/settings, API 4.7). 연결 상태(읽기) · 팀원·계정 연결 · 감지 기준(대기 시간 4칸) · 알림 · MR 메시지 작성 · 파이프라인 상태
import { onMounted, ref } from 'vue'
import { api } from '../api.js'
import PageHero from '../components/PageHero.vue'
import PipelineStatus from '../components/PipelineStatus.vue'
import { ROLE } from '../kinds.js'
import { clock } from '../time.js'

// 연결·팀원·알림은 고른 프로젝트 기준(알림은 12/22부터), 감지 기준·MR 메시지 작성은 모든 프로젝트 공통 (API 명세 4.7)
const conn = ref(null)
const members = ref([])
const waits = ref([]) // [{ key, label, value, unit }]
const noti = ref(null)
const mw = ref(null) // MR 메시지 작성 설정. 바꿀 수 있는 건 send_code_diff 하나
const msg = ref({}) // 섹션별 저장 결과
const now = Date.now()

const WAITS = [
  { key: 'review_wait_minutes', label: '리뷰 대기 시간' },
  { key: 'comment_wait_minutes', label: '코멘트 답변 대기 시간' },
  { key: 'merge_wait_minutes', label: '머지 대기 시간' },
  { key: 'issue_wait_minutes', label: '이슈 처리 대기 시간' },
]
// 분 단위 값을 "24 시간"처럼 보여주고, 시연용으로 분 단위도 고를 수 있게
const toRow = (w, min) => (min % 60 === 0 ? { ...w, value: min / 60, unit: 'h' } : { ...w, value: min, unit: 'm' })

onMounted(async () => {
  const [c, m, t, n, w] = await Promise.allSettled([api.connections(), api.settings('members'), api.settings('thresholds'), api.settings('notifications'), api.settings('mr-writer')])
  if (c.status === 'fulfilled') conn.value = c.value
  if (m.status === 'fulfilled') members.value = m.value.members.filter((x) => x.is_active).map((x) => ({ ...x }))
  if (t.status === 'fulfilled') waits.value = WAITS.map((w) => toRow(w, t.value[w.key]))
  if (n.status === 'fulfilled') noti.value = { ...n.value }
  if (w.status === 'fulfilled') mw.value = { ...w.value }
})

async function save(section, fn) {
  msg.value = { ...msg.value, [section]: { text: '저장 중…' } }
  try { await fn(); msg.value = { ...msg.value, [section]: { text: '저장했어요', ok: true } } } catch (e) {
    const details = e.details ? ` (${Object.values(e.details).flat().join(' ')})` : ''
    msg.value = { ...msg.value, [section]: { text: e.message + details } }
  }
}
const saveMembers = () => save('members', () => api.saveSettings('members', { members: members.value }))
const saveWaits = () => save('waits', () => {
  const body = {}
  for (const w of waits.value) {
    const min = Math.round(Number(w.value) * (w.unit === 'h' ? 60 : 1))
    if (!(min >= 1 && min <= 10080)) throw new Error(`${w.label}은 1분 ~ 7일 사이로 정해 주세요`)
    body[w.key] = min
  }
  return api.saveSettings('thresholds', body)
})
const saveNoti = () => save('noti', () => api.saveSettings('notifications', noti.value))
const saveMw = () => save('mw', () => api.saveSettings('mr-writer', { send_code_diff: mw.value.send_code_diff }))
</script>

<template>
  <section class="page">
    <PageHero title="설정" />

    <div class="panel">
      <h2>연결 상태</h2>
      <div v-if="conn" class="conn">
        <div><b>GitLab 레포</b><span class="mono">{{ conn.gitlab?.project_path }}</span>
          <em :class="{ bad: !conn.gitlab?.ok }">{{ conn.gitlab?.ok ? '웹훅 정상' : '24시간 넘게 이벤트 없음' }}<template v-if="conn.gitlab?.last_event_at"> · 마지막 이벤트 {{ clock(conn.gitlab.last_event_at, now) }}</template></em></div>
        <div><b>Mattermost 채널</b><span class="mono">{{ conn.mattermost?.channel_name ? `#${conn.mattermost.channel_name}` : '채널 이름 없음' }}</span>
          <em :class="{ bad: !conn.mattermost?.ok }">{{ conn.mattermost?.ok ? '수신·발송 정상' : '24시간 넘게 메시지 없음' }}<template v-if="conn.mattermost?.last_event_at"> · 마지막 메시지 {{ clock(conn.mattermost.last_event_at, now) }}</template></em></div>
        <div :class="{ off: !conn.ai }"><b>AI (MR 메시지 작성)</b><span>SSAFY GMS</span><em>{{ conn.ai ? `연결됨 · 이번 주 토큰 ${conn.ai.tokens_this_week.toLocaleString()}개` : '연결 안 함' }}</em></div>
      </div>
    </div>

    <div class="panel">
      <h2>팀원 · 계정 연결</h2>
      <table>
        <thead><tr><th>이름</th><th>역할</th><th>GitLab</th><th>Mattermost</th></tr></thead>
        <tbody>
          <tr v-for="m in members" :key="m.member_id">
            <td><b>{{ m.name }}</b></td>
            <td>{{ m.roles.map((r) => ROLE[r] || r).join(' · ') }}</td>
            <td><input v-model.trim="m.gitlab_username" class="mono" placeholder="GitLab 아이디" /></td>
            <td><input v-model.trim="m.mm_username" class="mono" placeholder="MM 아이디" /></td>
          </tr>
        </tbody>
      </table>
      <div class="save"><button class="app-btn primary" @click="saveMembers">저장</button><span :class="{ ok: msg.members?.ok }">{{ msg.members?.text }}</span></div>
    </div>

    <!-- 순서: 알림(프로젝트별) → 감지 기준 → MR 메시지 작성 (12/22) -->
    <div v-if="noti" class="panel">
      <h2>알림</h2>
      <label class="tg"><div><b>정체되면 MM에 알림</b></div><input v-model="noti.gap_alert_enabled" type="checkbox" /></label>
      <label class="tg"><div><b>요청한 사람 cc</b></div><input v-model="noti.cc_actor" type="checkbox" /></label>
      <label class="tg"><div><b>해결되면 한 줄 알림</b></div><input v-model="noti.close_alert_enabled" type="checkbox" /></label>
      <div class="tg"><div><b>조용한 시간</b></div>
        <div class="num"><input v-model="noti.quiet_start" type="time" /> ~ <input v-model="noti.quiet_end" type="time" /></div></div>
      <div class="save"><button class="app-btn primary" @click="saveNoti">저장</button><span :class="{ ok: msg.noti?.ok }">{{ msg.noti?.text }}</span></div>
    </div>

    <div class="panel">
      <h2>감지 기준 <span class="common">모든 프로젝트 공통</span></h2>
      <div v-for="w in waits" :key="w.key" class="wait">
        <div><b>{{ w.label }}</b></div>
        <div class="num">
          <input v-model="w.value" type="number" min="1" step="1" />
          <select v-model="w.unit"><option value="h">시간</option><option value="m">분</option></select>
        </div>
      </div>
      <div class="save">
        <button class="app-btn primary" @click="saveWaits">저장</button>
        <span :class="{ ok: msg.waits?.ok }">{{ msg.waits?.text }}</span>
      </div>
    </div>

    <div v-if="mw" class="panel">
      <h2>MR 메시지 작성 <span class="common">모든 프로젝트 공통</span></h2>
      <div class="tg fixed"><div><b>MR 템플릿</b></div><span class="mono">{{ mw.template_path }}</span></div>
      <label class="tg"><div><b>코드 diff도 보내기</b></div><input v-model="mw.send_code_diff" type="checkbox" /></label>
      <div class="warn" :class="{ on: mw.send_code_diff }" role="note">
        <b>⚠ 켜면 소스 코드가 외부 AI(SSAFY GMS)로 그대로 전달돼요.</b>
        <span>.env·키·인증서 파일은 빼고, 키·비밀번호처럼 보이는 값은 가려서 보내지만 모든 비밀을 걸러낸다고 장담할 수는 없어요. 외부로 보내도 되는 코드인지 팀과 확인하고 켜 주세요.</span>
      </div>
      <div class="save"><button class="app-btn primary" @click="saveMw">저장</button><span :class="{ ok: msg.mw?.ok }">{{ msg.mw?.text }}</span></div>
    </div>

    <PipelineStatus />
  </section>
</template>

<style scoped>
/* Town 톤: 가는 세리프 제목 + 얇은 선으로 나눈 설정 목록 */
.page { max-width: 1120px; }
.panel { padding: 28px 0; border-top: 1px solid var(--hair); }
.panel h2 { margin: 0 0 16px; font-family: var(--title); font-weight: var(--title-weight); font-size: 24px; letter-spacing: -0.02em; color: var(--ink); }
.common { display: inline-block; vertical-align: middle; font-family: var(--sans); font-weight: 400; letter-spacing: 0; margin-left: 6px; padding: 1px 8px; border: 1px solid var(--edge); border-radius: 999px; font-size: 12px; color: var(--ink-2); white-space: nowrap; }
.conn { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 16px; }
.conn > div { display: flex; flex-direction: column; gap: 4px; background: #fff; border: 1px solid var(--hair); border-radius: 16px; padding: 16px; font-size: 14px; min-width: 0; }
.conn b { font-weight: 500; color: var(--ink); }
.conn span { color: var(--ink-2); overflow: hidden; text-overflow: ellipsis; }
.conn em { font-style: normal; font-size: 13px; color: var(--ink-2); margin-top: 4px; }
.conn em::before { content: ''; display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: var(--sage); margin-right: 6px; vertical-align: 2px; }
.conn em.bad::before { background: var(--mark-strong); }
.conn .off { opacity: .6; }
.conn .off em::before { background: var(--ink-3); }
.mono { font-family: var(--mono); font-size: 13px; }
table { width: 100%; border-collapse: collapse; font-size: 14.5px; background: #fff; border: 1px solid var(--hair); border-radius: 16px; overflow: hidden; }
th { text-align: left; font-weight: 400; color: var(--ink-3); font-size: 13px; padding: 12px 14px; border-bottom: 1px solid var(--hair); }
td { padding: 10px 14px; border-bottom: 1px solid var(--hair); color: var(--ink); }
tr:last-child td { border-bottom: 0; }
td b { font-weight: 500; }
td:nth-child(-n+2), th { white-space: nowrap; }
input, select { font: inherit; font-size: 14px; height: 38px; padding: 0 12px; border: 1px solid var(--edge); border-radius: 8px; background: var(--canvas); color: var(--ink); }
input:focus, select:focus { outline: none; border-color: var(--ink); background: #fff; }
td input { width: 100%; }
.wait, .tg { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 14px 0; border-bottom: 1px solid var(--hair); }
.wait b, .tg b { display: block; font-size: 15px; font-weight: 500; color: var(--ink); }
.wait .num { display: flex; gap: 6px; }
.wait .num input { width: 88px; text-align: right; }
.tg .num { display: flex; align-items: center; gap: 6px; color: var(--ink-3); }
.tg { cursor: pointer; }
.tg input[type=checkbox] { appearance: none; width: 40px; height: 24px; padding: 0; border-radius: 999px; border: 0; background: var(--edge); position: relative; cursor: pointer; flex: none; transition: background .15s; }
.tg input[type=checkbox]::after { content: ''; position: absolute; top: 3px; left: 3px; width: 18px; height: 18px; border-radius: 50%; background: #fff; transition: transform .15s; }
.tg input[type=checkbox]:checked { background: var(--ink); }
.tg input[type=checkbox]:checked::after { transform: translateX(16px); }
/* 저장 버튼은 오른쪽 끝, 저장 결과 문구는 그 왼쪽 (12/22) */
.save { display: flex; flex-direction: row-reverse; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 18px; font-size: 13.5px; color: var(--mark-ink); }
.save .ok { color: var(--sage); }
.tg.fixed { cursor: default; }
.tg.fixed > span { font-size: 14px; color: var(--ink-2); text-align: right; }
.warn { margin-top: 12px; padding: 14px 16px; border-radius: 12px; border: 1px solid var(--hair); background: #fff; font-size: 13.5px; line-height: 1.6; color: var(--ink-2); }
.warn b { display: block; font-weight: 500; color: var(--ink); margin-bottom: 2px; }
.warn.on { background: var(--mark-bg); border-color: transparent; color: var(--mark-ink); }
.warn.on b { color: var(--mark-ink); }
@media (max-width: 760px) {
  .conn { grid-template-columns: 1fr; }
  table { display: block; overflow-x: auto; }
}
</style>
