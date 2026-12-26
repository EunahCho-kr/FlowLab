<script setup>
// 바뀐 파일 목록 (MR 메시지 작성). 한 줄만 보여 주고, 넘치면 [… 외 N개]를 눌러 모두 펼친다
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'

const props = defineProps({ files: { type: Array, required: true } })
const box = ref(null)
const open = ref(false)
const hidden = ref(0) // 첫 줄에 못 들어간 파일 수

function measure() {
  if (open.value || !box.value) return
  const chips = [...box.value.children]
  hidden.value = chips.filter((c) => c.offsetTop > chips[0].offsetTop).length
}
async function toggle() {
  open.value = !open.value
  await nextTick()
  measure()
}
let ro
onMounted(() => { ro = new ResizeObserver(measure); ro.observe(box.value) })
onUnmounted(() => ro?.disconnect())
watch(() => props.files, async () => { open.value = false; await nextTick(); measure() })
</script>

<template>
  <div class="files" :class="{ open }">
    <div ref="box" class="chips"><code v-for="f in files" :key="f" :title="f">{{ f }}</code></div>
    <button v-if="open || hidden" type="button" class="more num" :aria-expanded="open"
      :aria-label="open ? '파일 목록 접기' : `파일 ${hidden}개 더 보기`" @click="toggle">{{ open ? '접기' : `… 외 ${hidden}개` }}</button>
  </div>
</template>

<style scoped>
.files { display: flex; align-items: flex-start; gap: 8px; margin-top: 6px; }
.chips { flex: 1; min-width: 0; display: flex; flex-wrap: wrap; gap: 6px; height: 22px; overflow: hidden; }
.chips code { max-width: 100%; height: 22px; box-sizing: border-box; padding: 0 7px; border-radius: 6px; background: var(--panel); color: var(--ink-2);
  font-family: var(--mono); font-size: 12px; line-height: 22px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.more { flex: none; height: 22px; padding: 0 8px; border: 0; border-radius: 6px; background: none; color: var(--ink-2); font-size: 12.5px; line-height: 22px; cursor: pointer; }
.more:hover { background: var(--hover); color: var(--ink); }
.files.open { flex-direction: column; }
.files.open .chips { flex: none; width: 100%; height: auto; }
.files.open .chips code { height: auto; white-space: normal; word-break: break-all; }
.files.open .more { margin-left: -8px; }
</style>
