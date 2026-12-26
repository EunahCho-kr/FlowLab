<script setup>
// 줄 번호가 보이는 본문 칸 (MR 메시지 작성). 긴 줄은 접히고, 번호는 접힌 줄의 첫 줄에만 붙는다.
// 뒤에 같은 글을 줄마다 깔아(mirror) 높이와 번호 자리를 잡고, 그 위에 투명한 textarea를 겹친다. 글꼴·여백이 둘 다 같아야 한다
import { computed, nextTick, ref } from 'vue'

const body = defineModel({ type: String, required: true })
defineProps({ label: { type: String, required: true } })
const lines = computed(() => body.value.split('\n'))
const input = ref(null)
const mirror = ref(null)

// n번째 줄(1부터)을 골라 화면 가운데로
async function goTo(n) {
  await nextTick()
  const start = lines.value.slice(0, n - 1).reduce((sum, l) => sum + l.length + 1, 0)
  input.value.focus({ preventScroll: true })
  input.value.setSelectionRange(start, start + lines.value[n - 1].length)
  mirror.value.children[n - 1]?.scrollIntoView({ block: 'center' })
}
defineExpose({ goTo })
</script>

<template>
  <div class="editor" :style="{ '--digits': String(lines.length).length }">
    <div ref="mirror" class="mirror" aria-hidden="true">
      <div v-for="(l, i) in lines" :key="i" class="line" :data-n="i + 1"><span>{{ l || '\u200b' }}</span></div>
    </div>
    <textarea ref="input" v-model="body" :aria-label="label" spellcheck="false"></textarea>
  </div>
</template>

<style scoped>
.editor { --gutter: calc(var(--digits) * 1ch + 28px); position: relative; border: 1px solid var(--edge); border-radius: 10px; overflow: hidden;
  background: linear-gradient(90deg, var(--panel) var(--gutter), #fff var(--gutter)); font-size: 14px; line-height: 1.75; }
.editor:focus-within { border-color: var(--ink-2); }
.mirror { min-height: 240px; padding: 10px 0; }
.line { position: relative; }
.line::before { content: attr(data-n); position: absolute; left: 0; top: 0; width: calc(var(--gutter) - 12px); text-align: right;
  font-family: var(--mono); font-size: 12px; line-height: 24.5px; color: var(--ink-3); }
.line span { visibility: hidden; }
.line, textarea { padding-left: calc(var(--gutter) + 12px); padding-right: 12px; white-space: pre-wrap; word-break: keep-all; overflow-wrap: anywhere;
  letter-spacing: normal; text-wrap: wrap; tab-size: 4; }
textarea { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; padding-top: 10px; padding-bottom: 10px; border: 0; outline: none; resize: none;
  overflow: hidden; background: none; color: var(--ink); font: inherit; }
</style>
