<script setup>
import LogoMark from '../components/LogoMark.vue'
</script>

<template>
  <div class="wrap">
    <div class="box">
      <LogoMark :size="26" />
      <h1>없는 페이지예요</h1>
      <p>주소가 바뀌었거나 잘못 들어온 것 같아요.</p>
      <div class="acts">
        <RouterLink to="/app" class="app-btn primary">나의 현황으로</RouterLink>
        <RouterLink to="/" class="app-btn">처음 화면</RouterLink>
      </div>
    </div>
  </div>
</template>

<style scoped>
.wrap { zoom: var(--z); min-height: calc(100vh / var(--z)); display: grid; place-items: center; background: var(--canvas); }
.box { text-align: center; display: flex; flex-direction: column; align-items: center; gap: 10px; }
h1 { margin: 16px 0 0; font-family: var(--title); font-weight: var(--title-weight); font-size: 40px; letter-spacing: -0.02em; color: var(--ink); }
p { margin: 0 0 14px; color: var(--ink-2); }
.acts { display: flex; gap: 8px; }
</style>
