<script setup>
defineProps({ size: { type: Number, default: 22 } })
// 로고: 양쪽 두 점을 잇는 음파 (랜딩 인트로와 같은 모양)
let seq = 0
const gid = `lm-${Math.random().toString(36).slice(2, 7)}-${seq++}`
const L = 3.5, R = 27.5, MID = 11, AMP = 8.5, N = 60
const d = Array.from({ length: N + 1 }, (_, i) => {
  const t = i / N
  const env = Math.pow(Math.sin(Math.PI * t), 1.4)
  const y = MID - AMP * env * Math.sin(2 * Math.PI * 3 * t)
  return `${i ? 'L' : 'M'}${(L + (R - L) * t).toFixed(2)} ${y.toFixed(2)}`
}).join(' ')
</script>

<template>
  <svg :width="size * 1.4" :height="size" viewBox="0 0 31 22" aria-hidden="true">
    <defs>
      <linearGradient :id="gid" gradientUnits="userSpaceOnUse" :x1="L" :x2="R" y1="0" y2="0">
        <stop offset="0" stop-color="#b98fb3" /><stop offset=".5" stop-color="#545250" /><stop offset="1" stop-color="#6fa1a4" />
      </linearGradient>
    </defs>
    <path :d="d" fill="none" :stroke="`url(#${gid})`" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
    <circle :cx="L" :cy="MID" r="2.6" fill="#b98fb3" />
    <circle :cx="R" :cy="MID" r="2.6" fill="#6fa1a4" />
  </svg>
</template>
