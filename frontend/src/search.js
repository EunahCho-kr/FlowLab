// 현황 검색 공통 (나의 현황 · 팀 현황).
// 서버 검색(ES)은 MR·이슈 원문만 본다. 화면에 보이는 글(종류 문장·제목·브랜치·번호·이름)에 검색어가 있어도 걸리게 하고,
// 걸린 단어는 화면에서 바로 <mark>로 강조한다.

const KIND_WORDS = { review: '리뷰 리뷰어 지정', comment: '코멘트 댓글', issue_comment: '이슈 코멘트 댓글', merge: '머지 승인', issue: '이슈 담당자 지정' }
const squash = (t) => String(t || '').replace(/\s+/g, '').toLowerCase()
const esc = (t) => String(t ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
const escRe = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
const words = (q) => String(q || '').split(/\s+/).filter(Boolean)

function screenText(i) {
  return squash([
    KIND_WORDS[i.kind], i.title, i.closed_text, i.target?.branch,
    i.target?.mr_iid && `MR !${i.target.mr_iid}`, i.target?.issue_iid && `#${i.target.issue_iid}`,
    i.actor?.name && `${i.actor.name}님`, ...(i.recipients || []).map((r) => `${r.name}님`),
  ].filter(Boolean).join(' '))
}

// 검색어 단어가 전부 들어 있어야 (서버 검색의 operator and와 같게). 띄어쓰기·대소문자 무시
export const onScreen = (i, q) => { const ws = words(q); return ws.length > 0 && ws.every((w) => screenText(i).includes(squash(w))) }

// 서버가 준 id에 있거나 화면 글에 있으면 남긴다. matches가 null이면(검색 안 함) 그대로
export const searchFilter = (search) => (xs) => (search.matches
  ? xs.filter((i) => search.matches.has(i.id ?? i.item_id) || onScreen(i, search.q))
  : xs)

// 글자를 이스케이프하고 검색어 단어만 <mark>로 감싼다 (v-html에 넣어도 안전)
export function markHtml(text, q) {
  const ws = words(q)
  if (!ws.length) return esc(text)
  const re = new RegExp(`(${ws.map(escRe).join('|')})`, 'gi')
  return String(text ?? '').split(re).map((p, k) => (k % 2 ? `<mark>${esc(p)}</mark>` : esc(p))).join('')
}
