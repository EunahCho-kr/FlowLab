<script setup>
// 화면 머리 (나의 현황 · 팀 현황 · MR 메시지 작성 · 설정 공통). 제목 크기와 아래 간격을 한 곳에서 맞춘다
defineProps({ title: { type: String, required: true } })
</script>

<template>
  <header class="hero"><h1>{{ title }}</h1></header>
</template>

<style scoped>
.hero { margin-bottom: 32px; }
h1 { margin: 0; font-family: var(--title); font-weight: var(--title-weight); font-size: 44px; line-height: 1.18; letter-spacing: -0.02em; color: var(--ink); }
@media (max-width: 760px) { .hero { margin-bottom: 24px; } h1 { font-size: 32px; } }
</style>
