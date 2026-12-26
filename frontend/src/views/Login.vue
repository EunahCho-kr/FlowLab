<script setup>
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api.js'
import LogoMark from '../components/LogoMark.vue'

const router = useRouter()
const route = useRoute()
const username = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)

const nextPath = () => {
  const next = String(route.query.next || '')
  return next.startsWith('/') && !next.startsWith('//') ? next : '/' // 12/21: 로그인하면 첫 화면으로 (다른 화면에서 왔으면 그 화면으로)
}
// 이미 로그인된 상태로 /login에 오면(뒤로 가기 등) 폼을 다시 보여주지 않고 바로 넘긴다
const checking = ref(!api.useMock)
onMounted(async () => {
  if (api.useMock) return
  try { await api.me(); router.replace(nextPath()) } catch { checking.value = false }
})

async function submit() {
  busy.value = true
  error.value = ''
  try {
    await api.login(username.value, password.value)
    // 로그인 전에 열려던 화면(예: MM 알림 링크 /items/181)으로 돌아간다. 앱 안의 경로만 받는다
    router.replace(nextPath())
  } catch (e) {
    // 서버가 꺼져 있거나(5xx·연결 실패) 하면 숫자 대신 무슨 일인지로
    error.value = e.status >= 500 || /Failed to fetch|NetworkError/.test(e.message)
      ? '서버가 응답하지 않아요. 잠시 뒤 다시 시도해 주세요'
      : e.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="wrap">
    <form v-if="!checking" class="box" @submit.prevent="submit">
      <RouterLink to="/" class="logo"><LogoMark :size="22" /></RouterLink>
      <h1>로그인</h1>
      <label><span>GitLab 아이디</span><input v-model="username" autocomplete="username" required /></label>
      <label>비밀번호<input v-model="password" type="password" autocomplete="current-password" required /></label>
      <p v-if="error" class="err">{{ error }}</p>
      <button class="app-btn primary full" :disabled="busy">{{ busy ? '확인 중…' : '로그인' }}</button>
      <p v-if="api.useMock" class="hint">mock 모드라 아무 값이나 넣으면 들어가요</p>
    </form>
  </div>
</template>

<style scoped>
/* Town 톤 로그인: 미색 바탕, 가는 세리프 제목, 검정 알약 버튼 */
.wrap { zoom: var(--z); min-height: calc(100vh / var(--z)); display: grid; place-items: center; background: var(--canvas); padding: 24px; }
.box { width: 400px; max-width: 100%; display: flex; flex-direction: column; gap: 16px; }
.logo { align-self: flex-start; width: 40px; height: 40px; border-radius: 50%; display: grid; place-items: center; background: #fff; border: 1px solid var(--hair); }
h1 { margin: 10px 0 8px; font-family: var(--title); font-weight: var(--title-weight); font-size: 40px; letter-spacing: -0.02em; color: var(--ink); }
label small { color: var(--ink-3); font-size: 12.5px; }
label { display: flex; flex-direction: column; gap: 6px; font-size: 14px; color: var(--ink-2); }
input { font: inherit; font-size: 15px; color: var(--ink); height: 46px; padding: 0 14px; background: #fff; border: 1px solid var(--edge); border-radius: 10px; outline: none; }
input:focus { border-color: var(--ink); }
.err { margin: 0; color: var(--mark-ink); background: var(--mark-bg); padding: 8px 12px; border-radius: 8px; font-size: 13.5px; }
.full { height: 46px; margin-top: 6px; font-size: 15px; }
.hint { margin: 0; font-size: 13px; color: var(--ink-3); text-align: center; }
</style>
