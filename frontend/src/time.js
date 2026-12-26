// 서버 시각은 UTC(Z). 화면은 한국 시간과 "N시간째"로 보여준다.
const MIN = 60_000

export function elapsed(iso, now = Date.now()) {
  const m = Math.max(0, Math.floor((now - Date.parse(iso)) / MIN))
  if (m < 1) return '방금'
  if (m < 60) return `${m}분`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}시간`
  return `${Math.floor(h / 24)}일 ${h % 24}시간`
}

// "N시간째". 1분 안이면 그냥 "방금" ("방금째"가 되지 않게)
export function since(iso, now = Date.now()) {
  const e = elapsed(iso, now)
  return e === '방금' ? e : `${e}째`
}

export function untilDue(iso, now = Date.now()) {
  const m = Math.ceil((Date.parse(iso) - now) / MIN)
  if (m <= 0) return null
  if (m < 60) return `${m}분 뒤`
  const h = Math.floor(m / 60)
  return h < 24 ? `${h}시간 뒤` : `${Math.floor(h / 24)}일 뒤`
}

export function kst(iso) {
  return new Date(iso).toLocaleString('ko-KR', {
    timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
  })
}

// 메타 줄 시각: 오늘 "10:05", 어제 "어제 15:40", 내일 "내일 09:00", 그 전 "12월 12일 09:00" (한국 시간)
export function clock(iso, now = Date.now()) {
  const day = (t) => new Date(t).toLocaleDateString('ko-KR', { timeZone: 'Asia/Seoul' })
  const hm = new Date(iso).toLocaleTimeString('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hour12: false })
  if (day(iso) === day(now)) return hm
  if (day(iso) === day(now - 86_400_000)) return `어제 ${hm}`
  if (day(iso) === day(now + 86_400_000)) return `내일 ${hm}`
  const md = new Date(iso).toLocaleDateString('ko-KR', { timeZone: 'Asia/Seoul', month: 'long', day: 'numeric' })
  return `${md} ${hm}`
}

// 화면 상단 "12월 14일 14:05 기준"
export function asOf(now = Date.now()) {
  const d = new Date(now)
  const md = d.toLocaleDateString('ko-KR', { timeZone: 'Asia/Seoul', month: 'long', day: 'numeric' })
  const hm = d.toLocaleTimeString('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hour12: false })
  return `${md} ${hm}`
}
