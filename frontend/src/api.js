// 백엔드 호출은 전부 여기서 (API 명세 v0.4). VITE_USE_MOCK=true면 src/mock/db.js로 같은 모양을 돌려준다.
import { mockDb, ME_ID } from './mock/db.js'
import { groupOf } from './kinds.js'

const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true'

// 고른 프로젝트 (v0.4, ADR-002). 모든 요청에 X-Project-Id로 붙인다. 다음에 열 때도 쓰려고 localStorage에 둔다.
// 서버는 헤더가 없으면 기본 프로젝트를 쓰고, 내 프로젝트가 아니면 404를 준다 (API 명세 1장)
const PROJECT_KEY = 'sotong:project'
let projectId = Number(localStorage.getItem(PROJECT_KEY)) || null
export const savedProjectId = () => projectId
export function setProjectId(id) {
  projectId = id || null
  if (projectId) localStorage.setItem(PROJECT_KEY, String(projectId)); else localStorage.removeItem(PROJECT_KEY)
}

function csrfToken() {
  const m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)
  return m ? decodeURIComponent(m[1]) : ''
}

export class ApiError extends Error {
  constructor(status, body) {
    super(body?.error?.message || `요청 실패 (${status})`)
    this.status = status
    this.code = body?.error?.code
    this.details = body?.error?.details
  }
}

// 화면에 띄울 실패 문구. 5xx·연결 실패는 숫자 대신 무슨 일인지로, 그 밖(400·404 등)은 서버가 준 문장 그대로
export function errorText(e) {
  if (!e?.status || e.status >= 500) return '서버가 응답하지 않아요. 잠시 뒤 다시 열어 주세요.'
  return e.message
}

// ngrok 무료 도메인으로 열었을 때(발표) API 응답 대신 ngrok 경고 페이지가 오지 않게 한다. localhost에선 아무 일도 안 한다
const NGROK_SKIP = { 'ngrok-skip-browser-warning': '1' }

async function request(method, path, body) {
  if (method !== 'GET' && !csrfToken()) await fetch('/api/auth/csrf', { credentials: 'same-origin', headers: NGROK_SKIP })
  const res = await fetch(`/api${path}`, {
    method,
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      ...NGROK_SKIP,
      ...(method !== 'GET' ? { 'X-CSRFToken': csrfToken() } : {}),
      ...(projectId ? { 'X-Project-Id': String(projectId) } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (res.status === 204) return null
  const data = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(res.status, data)
  return data
}

const delay = (v) => new Promise((r) => setTimeout(() => r(structuredClone(v)), 120))
const fail = (status, message) => Promise.reject(new ApiError(status, { error: { message } }))

// ---------- mock: 서버가 하는 일을 흉내 ----------
const withGroup = (i) => ({ ...i, group: groupOf(i.kind).key })
const isRecipient = (i, id) => i.recipients.some((r) => r.member_id === id && !r.dismissed)
const order = (xs) => xs.sort((a, b) => (a.status === 'gap') !== (b.status === 'gap') ? (a.status === 'gap' ? -1 : 1)
  : Date.parse(a.changed_at) - Date.parse(b.changed_at))
function countBy(xs) {
  const c = { all: xs.length, review: 0, comment: 0, merge: 0, issue: 0 }
  xs.forEach((i) => (c[i.group] += 1))
  return c
}

export const api = {
  useMock: USE_MOCK,

  async me() {
    if (USE_MOCK) return delay({ member: mockDb.me() })
    return request('GET', '/me')
  },
  async login(username, password) {
    if (USE_MOCK) return delay({ member: mockDb.me() })
    await request('GET', '/auth/csrf')
    return request('POST', '/auth/login', { username, password })
  },
  async logout() {
    if (USE_MOCK) return null
    await request('GET', '/auth/csrf')
    return request('POST', '/auth/logout')
  },

  // 사이드바 프로젝트 드롭다운 (v0.4): { default_project_id, projects[{project_id, name, path, web_url, mm_channel_name}] }
  // 내가 팀원인 프로젝트만. 비밀 값은 없다
  async projects() {
    if (USE_MOCK) return delay(mockDb.projects())
    return request('GET', '/projects')
  },

  // 4.1 나의 현황: { counts{received,sent}, received[], sent[], recently_closed[] }. counts는 group과 상관없이 전체 기준
  async myItems(group) {
    if (USE_MOCK) {
      const all = mockDb.openItems().map(withGroup)
      const received = order(all.filter((i) => isRecipient(i, ME_ID)))
      const sent = order(all.filter((i) => i.actor.member_id === ME_ID))
      const pick = (xs) => (group ? xs.filter((i) => i.group === group) : xs)
      return delay({ counts: { received: countBy(received), sent: countBy(sent) },
        received: pick(received), sent: pick(sent), recently_closed: mockDb.recentlyClosed() })
    }
    return request('GET', `/me/items${group ? `?group=${group}` : ''}`)
  },

  // 4.2 팀 현황: { members[{member, counts{gap,waiting}, items[]}], member_counts{all, <id>} }
  async teamItems(memberId) {
    if (USE_MOCK) {
      const all = mockDb.openItems().map(withGroup)
      const rows = mockDb.members().map((m) => {
        const items = order(all.filter((i) => isRecipient(i, m.member_id)))
        const gap = items.filter((i) => i.status === 'gap').length
        return { member: m, counts: { gap, waiting: items.length - gap }, items }
      })
      const member_counts = { all: rows.reduce((s, r) => s + r.items.length, 0) }
      rows.forEach((r) => (member_counts[r.member.member_id] = r.items.length))
      return delay({ members: memberId ? rows.filter((r) => r.member.member_id === memberId) : rows, member_counts })
    }
    return request('GET', `/team/items${memberId ? `?member_id=${memberId}` : ''}`)
  },

  // 4.3 MVP 진행 막대
  async milestones() {
    if (USE_MOCK) return delay(mockDb.milestones())
    return request('GET', '/progress/milestones')
  },

  // 4.4 일정 캘린더 (month = 'YYYY-MM', 한국 기준)
  async schedules(month) {
    if (USE_MOCK) return delay({ schedules: mockDb.schedules.list(month) })
    return request('GET', `/schedules?month=${month}`)
  },
  async addSchedule(body) {
    if (USE_MOCK) return delay(mockDb.schedules.add(body))
    return request('POST', '/schedules', body)
  },
  async updateSchedule(id, body) {
    if (USE_MOCK) {
      const r = mockDb.schedules.put(id, body)
      return r.error ? fail(r.error, r.error === 403 ? '본인이 올린 일정만 고칠 수 있어요.' : '없는 일정이에요.') : delay(r)
    }
    return request('PUT', `/schedules/${id}`, body)
  },
  async deleteSchedule(id) {
    if (USE_MOCK) {
      const r = mockDb.schedules.del(id)
      return r.error ? fail(r.error, r.error === 403 ? '본인이 올린 일정만 지울 수 있어요.' : '없는 일정이에요.') : delay(null)
    }
    return request('DELETE', `/schedules/${id}`)
  },

  // 4.6 항목 상세: Item + detail{turn, close_conditions, close_note, thread, mr_comments, history}. 닫힌 항목도 열린다
  async item(id) {
    if (USE_MOCK) {
      const i = mockDb.openItems().find((x) => x.id === Number(id))
      if (i) return delay({ ...withGroup(i), detail: mockDb.detailOf(i) })
      const c = mockDb.closedItem(Number(id))
      return c ? delay(withGroup(c)) : fail(404, '항목을 찾을 수 없어요.')
    }
    return request('GET', `/items/${id}`)
  },

  // 4.7 설정
  async settings(name) { // members | thresholds | notifications | mr-writer
    if (USE_MOCK) return delay(name === 'members' ? { members: mockDb.settings.members } : mockDb.settings[name])
    return request('GET', `/settings/${name}`)
  },
  async saveSettings(name, body) {
    if (USE_MOCK) {
      if (name === 'members') mockDb.settings.members = body.members
      else Object.assign(mockDb.settings[name], body)
      return api.settings(name)
    }
    return request('PUT', `/settings/${name}`, body)
  },
  async connections() {
    if (USE_MOCK) return delay(mockDb.connections(projectId))
    return request('GET', '/settings/connections')
  },

  // ---------- MR 메시지 작성 (API 명세 4.5, 명세 F1308 AI 기능) ----------
  // 내 브랜치: { branches[{branch, push_count, commit_count, last_pushed_at, issue{iid,title}|null, mr{iid,draft}|null}] }
  async mrBranches() {
    if (USE_MOCK) return delay(mockDb.mrWriter.branches())
    return request('GET', '/mr-writer/branches')
  },
  // 열린 이슈 (관련 이슈 드롭다운): { issues[{iid, title}] }. GitLab을 못 읽으면 빈 목록
  async mrIssues() {
    if (USE_MOCK) return delay(mockDb.mrWriter.issues())
    return request('GET', '/mr-writer/issues')
  },
  // 1단계: { branch, issue, target_branch, commit_count, file_count, pushes[{seq, pushed_at, commits[{sha,message}], files[]}] }
  async mrPushes(branch) {
    if (USE_MOCK) { const p = mockDb.mrWriter.pushes(branch); return p ? delay(p) : fail(404, '이 브랜치에 쌓인 push가 없어요.') }
    return request('GET', `/mr-writer/branches/${encodeURIComponent(branch)}/pushes`)
  },
  // 마지막 초안 (LLM 안 부름). 없으면 404. { …초안, stale }
  async mrDraft(branch) {
    if (USE_MOCK) { const d = mockDb.mrWriter.draft(branch); return d ? delay(d) : fail(404, '이 브랜치로 만든 초안이 없어요.') }
    return request('GET', `/mr-writer/drafts?branch=${encodeURIComponent(branch)}`)
  },
  // 2단계 [MR 메시지 만들기]: { branch, target_branch, title, body, sources[{section, text, refs{commit,file,issue,mr,branch: []}}],
  //   past_mrs[{iid, title, url}], based_on_pushes, sent_diff, created_at, gitlab_new_mr_url, open_mr{iid, url}|null }  (#32)
  //   issueIid = 화면에서 고른 관련 이슈 (undefined면 브랜치 이름의 번호, null이면 선택 안 함). 응답 suggested_issue{iid,title}|null은 AI 추천
  async makeMrDraft(branch, issueIid) {
    if (USE_MOCK) { const d = mockDb.mrWriter.make(branch, issueIid); return d ? new Promise((r) => setTimeout(() => r(structuredClone(d)), 1200)) : fail(404, '이 브랜치에 쌓인 push가 없어요.') }
    return request('POST', '/mr-writer/drafts', { branch, issue_iid: issueIid })
  },
  // [임시저장]: 마지막 초안의 제목·본문을 고친 내용으로 바꾼다. { …초안, stale }
  async saveMrDraft(branch, title, body) {
    if (USE_MOCK) { const d = mockDb.mrWriter.save(branch, title, body); return d ? delay(d) : fail(404, '이 브랜치로 만든 초안이 없어요.') }
    return request('PATCH', '/mr-writer/drafts', { branch, title, body })
  },

  // ---------- 검색·추천·집계·파이프라인 상태 (insights, 12/18 명세 F1304~F1311) ----------
  // 현황 검색: { query, matched_docs, results[{item_id, kind, group, status, doc_kind, score, title_html, snippet_html}] }
  // *_html은 서버가 이스케이프하고 <mark>만 남긴 값이라 v-html로 넣어도 된다
  async search(q) {
    if (USE_MOCK) return delay(mockDb.search(q))
    return request('GET', `/search?q=${encodeURIComponent(q)}`)
  },
  // 비슷한 이전 논의: { doc_key, computed, can_self_resolve, similar[{rank, score, reasons[], doc{…url}, item_id, resolve_reply}] }
  async similar(itemId) {
    if (USE_MOCK) return delay(mockDb.similar(itemId))
    return request('GET', `/items/${itemId}/similar`)
  },
  // 팀 소통 일지: { start, end, kinds[], days[{day, computed, opened, resolved, dismissed, gaps, activity, by_kind}] }
  async dailyStats(days = 7) {
    if (USE_MOCK) return delay(mockDb.dailyStats(days))
    return request('GET', `/stats/daily?days=${days}`)
  },
  // 기간별 비교 (F1312): { days, current{start,end,computed_days,totals,daily[],check}, previous{…}, change{opened|resolved|dismissed|gaps|activity: {current,previous,diff,rate}} }
  //   check = { ok, aggregated, source, mismatch_days[{day, computed, aggregated, source}] } (집계 건수 vs 원본 events)
  async compareStats(days = 7) {
    if (USE_MOCK) return delay(mockDb.compareStats(days))
    return request('GET', `/stats/compare?days=${days}`)
  },
  // 검색창 자동완성 (F1314): { query, suggestions[] } 이 글자로 시작하는 제목·키워드
  async suggest(q) {
    if (USE_MOCK) return delay(mockDb.suggest(q))
    return request('GET', `/search/suggest?q=${encodeURIComponent(q)}`)
  },
  // 논의가 몰리는 파일: { end_day, files[{path, commits, code_comments, authors, score, daily[{day, commits, code_comments}]}] }
  async fileTrends(limit = 8) {
    if (USE_MOCK) return delay(mockDb.fileTrends(limit))
    return request('GET', `/stats/files?limit=${limit}`)
  },
  // 파이프라인 상태: { stages[{key, label, count, latest_at, day?}], latest_webhook_at, latest_backfill_at,
  //   embedding_missing, keywords_missing, search_matches_docs, runs[{stage, ok, source_count, written_count, message, finished_at, target_day}] }
  async pipelineStatus() {
    if (USE_MOCK) return delay(mockDb.pipelineStatus())
    return request('GET', '/pipeline/status')
  },
}
