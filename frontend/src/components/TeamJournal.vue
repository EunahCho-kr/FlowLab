<script setup>
// 팀 소통 일지 (명세 F1304): 어제까지 7일, 서울 날짜. Airflow가 매일 00:30에 Spark로 집계한 daily_stats를 읽는다.
// 꺾은선 세 개(12/22): 열린 요청(검정) · 해결(세이지) · 정체(빨강). 계산 안 된 날은 점을 안 찍고 선을 끊는다, 날짜는 흐리게.
// 이름은 아래 범례로 보여 주고, 날짜에 마우스를 올리면 그날 세 값을 보여 준다
// 기간별 비교 (F1312): 그 앞 7일과 합계를 비교하고, 기간 집계 건수가 원본 이벤트 건수와 맞는지 대조 결과를 보여 준다
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, errorText } from '../api.js'

const N = 7
const data = ref(null)
const error = ref('')
onMounted(async () => {
  try { data.value = await api.compareStats(N) } catch (e) { error.value = errorText(e) }
})
const days = computed(() => data.value?.current.daily || [])
const WD = ['일', '월', '화', '수', '목', '금', '토']
const label = (s) => `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}`
const wd = (s) => WD[new Date(`${s}T12:00:00Z`).getUTCDay()]  // 날짜만 보면 되니 정오 UTC로 요일을 구한다
const sum = (k) => days.value.reduce((a, d) => a + d[k], 0)

// ---- 꺾은선 그래프 (SVG, 폭은 상자 크기를 따라간다)
const SERIES = [
  { key: 'opened', name: '열린 요청', color: 'var(--ink)' },
  { key: 'resolved', name: '해결', color: 'var(--sage)' },
  { key: 'gaps', name: '정체', color: 'var(--red)' },
]
const box = ref(null)
const W = ref(700)
const H = 200
const PAD = { top: 16, right: 8, bottom: 34, left: 8 }  // 아래는 날짜
// 그래프 상자는 데이터를 받은 뒤에 생기므로 생길 때 크기를 잰다
const ro = new ResizeObserver(([e]) => { W.value = Math.max(320, e.contentRect.width) })
watch(box, (el, old) => { if (old) ro.unobserve(old); if (el) ro.observe(el) })
onBeforeUnmount(() => ro.disconnect())
const plotW = computed(() => W.value - PAD.left - PAD.right)
const plotH = H - PAD.top - PAD.bottom
const step = computed(() => plotW.value / Math.max(1, days.value.length))
const x = (i) => PAD.left + step.value * (i + 0.5)
const max = computed(() => Math.max(1, ...days.value.filter((d) => d.computed).flatMap((d) => SERIES.map((s) => d[s.key]))))
const y = (n) => PAD.top + plotH - (n / max.value) * plotH
// 계산된 날끼리만 잇는다. 계산 안 된 날에서 선이 끊긴다
const path = (key) => {
  let out = ''
  let open = false
  days.value.forEach((d, i) => {
    if (!d.computed) { open = false; return }
    out += `${open ? 'L' : 'M'}${x(i).toFixed(1)},${y(d[key]).toFixed(1)}`
    open = true
  })
  return out
}
const hover = ref(null)  // 마우스를 올린 날 index
const tip = computed(() => (hover.value === null ? null : days.value[hover.value]))
const anyComputed = computed(() => days.value.some((d) => d.computed))

// 지난 기간과 비교. 정체는 줄어야 좋은 숫자라 화살표 뜻을 따로 적지 않고 숫자만 보여 준다
const METRICS = [['opened', '열린 요청'], ['resolved', '해결'], ['gaps', '정체'], ['activity', '이벤트']]
const signed = (n) => (n > 0 ? `+${n}` : n < 0 ? `−${Math.abs(n)}` : '±0')
const range = (p) => `${label(p.start)}~${label(p.end)}`
const checks = computed(() => (data.value ? [['이번', data.value.current], ['그 전', data.value.previous]] : []))
const allOk = computed(() => checks.value.every(([, p]) => p.check.ok))
const bad = computed(() => checks.value.flatMap(([, p]) => p.check.mismatch_days))
</script>

<template>
  <section class="block">
    <div class="bh">
      <h2>지난 7일</h2>
    </div>
    <p v-if="error" class="note">{{ error }}</p>
    <template v-else-if="data">
      <p v-if="!anyComputed" class="note">아직 계산된 날이 없어요. 하루가 지나면 여기에 쌓여요.</p>
      <template v-else>
        <div ref="box" class="chart">
          <svg :width="W" :height="H" role="img"
            :aria-label="`지난 7일 열린 요청 ${sum('opened')}건, 해결 ${sum('resolved')}건, 정체 ${sum('gaps')}건`"
            @mouseleave="hover = null">
            <line :x1="PAD.left" :x2="W - PAD.right" :y1="y(0)" :y2="y(0)" class="base" />
            <line :x1="PAD.left" :x2="W - PAD.right" :y1="y(max)" :y2="y(max)" class="grid" />
            <text :x="PAD.left" :y="y(max) - 5" class="ax num">{{ max }}</text>
            <line v-if="hover !== null" :x1="x(hover)" :x2="x(hover)" :y1="PAD.top" :y2="y(0)" class="guide" />
            <path v-for="s in SERIES" :key="s.key" :d="path(s.key)" :stroke="s.color" class="ln" />
            <template v-for="(d, i) in days" :key="d.day">
              <template v-if="d.computed">
                <circle v-for="s in SERIES" :key="s.key" :cx="x(i)" :cy="y(d[s.key])" :r="hover === i ? 5 : 4" :fill="s.color" class="pt" />
              </template>
              <text :x="x(i)" :y="H - 12" class="day num" :class="{ off: !d.computed }" text-anchor="middle">{{ label(d.day) }} {{ wd(d.day) }}</text>
              <rect :x="x(i) - step / 2" :y="0" :width="step" :height="H" class="hit" @mouseenter="hover = i" />
            </template>
          </svg>
          <div v-if="tip" class="tip" :class="{ flip: hover >= days.length - 2 }" :style="{ left: `${x(hover)}px` }" role="status">
            <b class="num">{{ label(tip.day) }} {{ wd(tip.day) }}</b>
            <template v-if="tip.computed">
              <span v-for="s in SERIES" :key="s.key"><i :style="{ background: s.color }"></i>{{ s.name }} <b class="num">{{ tip[s.key] }}</b></span>
            </template>
            <span v-else>아직 집계 안 됨</span>
          </div>
        </div>
        <p class="legend"><span v-for="s in SERIES" :key="s.key"><i :style="{ background: s.color }"></i>{{ s.name }}</span></p>

        <div class="cmp">
          <p class="ch">그 전 7일({{ range(data.previous) }})과 비교</p>
          <dl>
            <div v-for="[k, name] in METRICS" :key="k">
              <dt>{{ name }}</dt>
              <dd><b class="num">{{ data.change[k].current }}</b><span class="d num" :class="{ up: data.change[k].diff > 0, down: data.change[k].diff < 0 }">{{ signed(data.change[k].diff) }}</span></dd>
              <small class="num">그 전 {{ data.change[k].previous }}<template v-if="data.change[k].rate !== null"> · {{ data.change[k].rate > 0 ? '+' : '' }}{{ data.change[k].rate }}%</template></small>
            </div>
          </dl>
          <p v-if="allOk" class="chk">집계 건수가 원본 이벤트 건수와 맞아요 · 이번 {{ data.current.check.source }}건, 그 전 {{ data.previous.check.source }}건</p>
          <p v-else class="chk bad">원본과 집계가 다른 날이 있어요. 그 날짜는 다시 집계해야 해요:
            <span v-for="m in bad" :key="m.day" class="num">{{ label(m.day) }} 원본 {{ m.source }} · 집계 {{ m.computed ? m.aggregated : '없음' }}</span></p>
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped>
.block { margin-top: var(--section-gap, 120px); }
.bh { display: flex; align-items: baseline; gap: 14px; flex-wrap: wrap; margin-bottom: 28px; padding-bottom: 14px; border-bottom: 1px solid var(--hair); }
h2 { margin: 0; font-family: var(--title); font-weight: var(--title-weight); font-size: 28px; letter-spacing: -0.02em; color: var(--ink); }
.bh p, .note { margin: 0; font-size: 14px; color: var(--ink-3); }
.chart { position: relative; width: 100%; }
.chart svg { display: block; overflow: visible; }
.base { stroke: var(--edge); stroke-width: 1; }
.grid { stroke: var(--hair); stroke-width: 1; stroke-dasharray: 2 4; }
.guide { stroke: var(--edge); stroke-width: 1; }
.ax { font-size: 11.5px; fill: var(--ink-3); }
.ln { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.pt { stroke: var(--canvas); stroke-width: 2; }  /* 겹친 점 사이 바탕색 테두리 */
.day { font-size: 12.5px; fill: var(--ink-2); }
.day.off { fill: var(--ink-3); opacity: .5; }
.hit { fill: transparent; }
.tip { position: absolute; top: 0; transform: translateX(12px); display: flex; flex-direction: column; gap: 3px; padding: 8px 10px; pointer-events: none;
  background: #fff; border: 1px solid var(--edge); border-radius: 10px; box-shadow: 0 4px 14px rgba(0, 0, 0, .06); font-size: 12.5px; color: var(--ink-2); white-space: nowrap; }
.tip.flip { transform: translateX(calc(-100% - 12px)); }  /* 끝 쪽 날짜는 선 왼쪽에 */
.tip > b { color: var(--ink); font-weight: 500; }
.tip span { display: flex; align-items: center; gap: 6px; }
.tip span b { margin-left: auto; padding-left: 10px; color: var(--ink); font-weight: 500; }
.tip i, .legend i { display: inline-block; width: 12px; height: 2px; border-radius: 1px; }
.legend { display: flex; gap: 18px; margin: 10px 0 0; font-size: 13px; color: var(--ink-3); }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
.cmp { margin-top: 28px; padding-top: 18px; border-top: 1px solid var(--hair); }
.ch { margin: 0 0 12px; font-size: 13.5px; color: var(--ink-3); }
.cmp dl { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: 0; }
.cmp dl > div { padding: 14px 16px; border: 1px solid var(--hair); border-radius: 14px; background: #fff; }
.cmp dt { font-size: 13px; color: var(--ink-2); }
.cmp dd { display: flex; align-items: baseline; gap: 8px; margin: 4px 0 2px; }
.cmp dd b { font-size: 26px; font-weight: 600; color: var(--ink); letter-spacing: -0.02em; }
.cmp .d { font-size: 13.5px; color: var(--ink-3); }
.cmp .d.up, .cmp .d.down { color: var(--ink); }
.cmp small { font-size: 12.5px; color: var(--ink-3); }
.chk { margin: 12px 0 0; font-size: 13px; color: var(--sage); }
.chk.bad { color: var(--ink-3); }  /* 원본과 집계가 다른 날은 회색 글씨로 (12/22) */
.chk.bad span { margin-left: 8px; }
@media (max-width: 760px) { .cmp dl { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
