// mock 데이터 (API 명세 v0.3 응답 예시를 바탕으로). VITE_USE_MOCK=true일 때만 쓴다.
// 시각은 "지금"에서 몇 시간 전/후로 만들어서, 언제 열어도 "N시간째"가 같게 보인다.
// 일정·설정은 메모리에서 바뀐다 (새로고침하면 처음으로).

const H = 3_600_000
const at = (hoursAgo) => new Date(Date.now() - hoursAgo * H).toISOString().replace(/\.\d+Z$/, 'Z')
const URL = 'https://lab.ssafy.com/tjdgus1947/final-pjt/-'

export const ME_ID = 1
const M = {
  1: { member_id: 1, name: '성현', roles: ['frontend', 'data'], mm_username: 'tjdgus1947' },
  2: { member_id: 2, name: '은아', roles: ['backend'], mm_username: 'dmsdk702' },
}
const rc = (id, reason, dismissed = false) => ({ ...M[id], reason, dismissed })
const mrT = (iid, br, issue) => ({ mr_iid: iid, issue_iid: issue, branch: br, url: `${URL}/merge_requests/${iid}` })
const isT = (iid) => ({ mr_iid: null, issue_iid: iid, branch: null, url: `${URL}/issues/${iid}` })

// 열린 항목 (받는 사람 기준으로 받은 것 / actor 기준으로 보낸 것이 나뉜다)
function openItems() {
  const item = (o) => ({ subtype: null, summary: [], gap_at: null, resolved_at: null, resolution: null, ...o })
  const wait = { review: 24, comment: 24, issue_comment: 24, merge: 24, issue: 72 }
  const mk = (o, hoursAgo) => {
    const due = hoursAgo - wait[o.kind]
    return item({ ...o, changed_at: at(hoursAgo), due_at: at(due), status: due >= 0 ? 'gap' : 'waiting', gap_at: due >= 0 ? at(due) : null })
  }
  return [
    mk({ id: 182, kind: 'review', subtype: 'request', title: 'MR !7 로그인 화면', actor: M[2], recipients: [rc(1, 'reviewer')],
         target: mrT(7, '12-login', 12) }, 26),
    mk({ id: 183, kind: 'issue_comment', subtype: 'question', title: '#16 API 에러 형식',
         summary: ['에러 응답에 code 필드를 넣을까요? 화면에서 문구를 고를 때 필요해서요.'],
         actor: M[2], recipients: [rc(1, 'assignee')], target: { ...isT(16), url: `${URL}/issues/16#note_6012` } }, 25),
    mk({ id: 181, kind: 'comment', subtype: 'required', title: 'MR !9 대시보드 정체 카드',
         summary: ['정체가 0건일 때 빈 화면만 보여요. "열린 정체가 없어요" 같은 안내 문구를 넣어 주세요.'],
         actor: M[2], recipients: [rc(1, 'author')], target: { ...mrT(9, 'feature/9-dashboard-card', 9), url: `${URL}/merge_requests/9#note_5521` } }, 5),
    mk({ id: 184, kind: 'merge', title: 'MR !8 회원가입 API', actor: M[2], recipients: [rc(1, 'reviewer')],
         target: mrT(8, 'feature/8-signup-api', 8) }, 3),
    mk({ id: 185, kind: 'issue', title: '#18 로그인 폼 만들기', actor: M[2], recipients: [rc(1, 'assignee')], target: isT(18) }, 10),
    mk({ id: 186, kind: 'review', subtype: 'request', title: 'MR !10 팀 현황 화면', actor: M[1], recipients: [rc(2, 'reviewer')],
         target: mrT(10, 'feature/10-team-view', 10) }, 4),
    mk({ id: 187, kind: 'comment', subtype: 'question', title: 'MR !11 일정 API',
         summary: ['time이 null이면 하루 종일 일정으로 보면 되나요?'],
         actor: M[1], recipients: [rc(2, 'author')], target: { ...mrT(11, 'feature/11-schedules', 11), url: `${URL}/merge_requests/11#note_5600` } }, 8),
    mk({ id: 188, kind: 'issue', title: '#20 MM 알림 문구 정리', actor: M[1], recipients: [rc(2, 'assignee')], target: isT(20) }, 80),
  ]
}

// 같은 MR의 머리말 코멘트 (상세의 "이 MR의 코멘트 현황")
const MR_COMMENTS = {
  9: [
    { item_id: 181, prefix: 'required', text: '빈 목록일 때 안내 문구 추가', status: 'waiting', resolved_at: null },
    { item_id: 176, prefix: 'required', text: '카드 날짜를 상대 시간으로', status: 'resolved', resolved_at: at(3) },
    { item_id: 177, prefix: 'question', text: 'polling 주기를 30초로 한 이유가 있나요?', status: 'waiting', resolved_at: null },
    { item_id: 178, prefix: 'suggestion', text: '색상 상수를 theme 파일로 분리', status: 'resolved', resolved_at: at(2) },
  ],
}

const POSITION = { 181: { file: 'src/components/GapList.vue', line: 42 } }

const recentlyClosed = () => [
  { item_id: 5, kind: 'review', group: 'review', title: 'MR !5 리뷰', status: 'resolved',
    resolution: { method: 'auto', signal: 'mr_approved', by: M[2] }, resolved_at: at(1), closed_text: '은아님이 승인했어요' },
  { item_id: 176, kind: 'comment', group: 'comment', title: 'MR !9 [필수] 카드 날짜', status: 'resolved',
    resolution: { method: 'auto', signal: 'resolved_reply', by: M[1] }, resolved_at: at(3), closed_text: '성현님이 "해결했어요"를 달았어요' },
  { item_id: 170, kind: 'review', group: 'review', title: 'MR !6 설정 화면', status: 'dismissed',
    resolution: { method: 'auto', signal: 'mr_closed', by: M[2] }, resolved_at: at(7), closed_text: '은아님이 MR을 머지하지 않고 닫았어요' },
]

// ---------- 상세 ----------
const ROLE_TEXT = { reviewer: '리뷰어', author: 'MR 작성자', assignee: '담당자' }
const PREFIX = { required: '필수', question: '질문', suggestion: '제안' }
function detailOf(i) {
  const a = i.actor.name
  const why = {
    review: `${a}님이 리뷰를 요청했어요`,
    comment: `${a}님이 [${PREFIX[i.subtype]}] 코멘트를 남겨서 확인이 필요해요`,
    issue_comment: `${a}님이 이슈에 [${PREFIX[i.subtype]}] 코멘트를 남겨서 확인이 필요해요`,
    merge: 'Approve하셔서 머지할 차례예요',
    issue: `${a}님이 담당자로 지정했어요`,
  }[i.kind]
  const waitRole = { review: 'MR 작성자', comment: '코멘트 단 사람', issue_comment: '코멘트 단 사람', merge: 'MR 작성자', issue: '이슈 작성자' }[i.kind]
  const conds = {
    review: ['그 리뷰어 Approve', 'MR 머지', 'MR이 머지 없이 닫힘'],
    comment: ['그 코멘트에 "해결했어요" 답글', 'MR이 머지 없이 닫힘'],
    issue_comment: ['그 코멘트에 "해결했어요" 답글'],
    merge: ['누군가 머지', 'MR이 머지 없이 닫힘'],
    issue: ['이슈 닫힘 (직접 Close 또는 Closes # MR 머지)'],
  }[i.kind]
  const note = {
    comment: `${a}님이 MR을 승인하거나 MR이 머지돼도 이 코멘트는 닫히지 않아요`,
    issue_comment: '이슈가 닫혀도 이 코멘트는 닫히지 않아요',
  }[i.kind] || null
  const thread = ['comment', 'issue_comment'].includes(i.kind)
    ? { position: POSITION[i.id] || null,
        notes: [{ author: i.actor, at: i.changed_at, body: `[${PREFIX[i.subtype]}] ${i.summary[0]}`, resolved_mark: false }] }
    : null
  const mr = ['review', 'comment', 'merge'].includes(i.kind) ? (MR_COMMENTS[i.target.mr_iid] || []) : []
  const history = [{ at: i.changed_at, type: 'detected', text: `${a}님 → ${i.recipients.map((r) => r.name).join(', ')}님 · 항목 생김` }]
  if (i.gap_at) {
    history.push({ at: i.gap_at, type: 'gap', text: '기준 시간이 지나 정체' })
    history.push({ at: i.gap_at, type: 'notified', text: 'MM 팀 채널에 알림' })
  }
  return {
    turn: {
      now: i.recipients.filter((r) => !r.dismissed).map((r) => ({ member: r, role_text: ROLE_TEXT[r.reason] || r.reason, why })),
      waiting: [{ member: i.actor, role_text: waitRole, why: '답을 기다리는 중' }],
    },
    close_conditions: conds.map((text) => ({ text, met: false, at: null })),
    close_note: note,
    thread,
    mr_comments: mr.map((c) => ({ ...c, is_this: c.item_id === i.id })),
    history,
  }
}

// ---------- 일정·설정 (메모리) ----------
function kstDate(daysFromToday) {
  const d = new Date(Date.now() + 9 * H + daysFromToday * 24 * H)
  return d.toISOString().slice(0, 10)
}
let nextScheduleId = 10
const schedules = [
  { id: 4, date: kstDate(1), time: null, title: 'MVP 마감', type: 'deadline', memo: null, created_by: M[1] },
  { id: 5, date: kstDate(3), time: '15:00', end_time: '16:00', title: '확장 범위 회의', type: 'event', memo: 'MR 메시지 작성 범위 정하기', created_by: M[2] },
  { id: 6, date: kstDate(0), time: '20:00', end_time: '22:00', title: '시연 영상 촬영', type: 'event', memo: null, created_by: M[1] },
  { id: 8, date: kstDate(4), end_date: kstDate(6), time: '09:00', end_time: '18:00', title: '최종 점검 주간', type: 'event', memo: '여러 날 일정 예시', created_by: M[1] },
  { id: 7, date: kstDate(9), time: '10:00', title: '최종 발표', type: 'deadline', memo: null, created_by: M[2] },
].map((s) => ({ ...s, created_at: at(20), updated_at: at(20) }))

const settings = {
  thresholds: { review_wait_minutes: 1440, comment_wait_minutes: 1440, merge_wait_minutes: 1440, issue_wait_minutes: 4320 },
  notifications: { gap_alert_enabled: true, cc_actor: true, close_alert_enabled: true, quiet_start: '22:00', quiet_end: '08:00' },
  'mr-writer': { template_path: '.gitlab/merge_request_templates/MR.md', title_prefixes: ['feat', 'fix', 'refactor', 'docs'],
    send_commit_messages: true, send_file_names: true, send_issue_text: true, send_previous_draft: true, send_code_diff: true },
  members: [
    { member_id: 1, name: '성현', roles: ['frontend', 'data'], gitlab_username: 'tjdgus1947', mm_username: 'tjdgus1947', is_active: true },
    { member_id: 2, name: '은아', roles: ['backend'], gitlab_username: 'dmsdk702', mm_username: 'dmsdk702', is_active: true },
  ],
}

// ---------- 검색·추천·집계·상태 (insights) ----------
const esc = (t) => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
function search(q) {
  const words = q.split(/\s+/).filter(Boolean)
  const hit = (t) => words.every((w) => t.includes(w))
  const mark = (t) => words.reduce((acc, w) => acc.split(esc(w)).join(`<mark>${esc(w)}</mark>`), esc(t))
  const results = openItems().filter((i) => hit([i.title, ...i.summary].join(' '))).map((i) => ({
    item_id: i.id, kind: i.kind, status: i.status, doc_kind: 'thread', score: 1,
    title_html: mark(i.title), snippet_html: mark(i.summary[0] || i.title),
  }))
  return { query: q, matched_docs: results.length, results }
}
function similar(id) {
  const asker = openItems().find((i) => i.id === Number(id))?.actor.member_id === ME_ID
  const url = `${URL}/merge_requests/4#note_4410`
  return {
    doc_key: `thread:1:${id}`, computed: true, can_self_resolve: asker,
    similar: [
      { rank: 1, score: 0.82, reasons: ['같은 파일 src/components/GapList.vue', '같은 키워드 안내·문구'], item_id: 176,
        doc: { kind: 'thread', title: '빈 목록일 때 안내 문구는 어디서 정해요?', state: 'resolved', prefix: 'question', mr_iid: 4,
          issue_iid: null, note_count: 3, created_at: at(96), keywords: ['안내', '문구'], url },
        resolve_reply: asker ? `해결했어요 (참고: ${url})` : null },
      { rank: 2, score: 0.61, reasons: ['내용이 비슷해요'], item_id: null,
        doc: { kind: 'mr', title: 'MR !3 정체 카드 첫 화면', state: 'merged', prefix: null, mr_iid: 3, issue_iid: null,
          note_count: 0, created_at: at(150), keywords: [], url: `${URL}/merge_requests/3` }, resolve_reply: null },
    ],
  }
}
function dailyStats(days) {
  const out = []
  for (let i = days; i >= 1; i--) {
    const day = new Date(Date.now() + 9 * H - i * 24 * H).toISOString().slice(0, 10)
    const opened = (i * 7) % 5 + 1, resolved = (i * 5) % 4 + 1, gaps = i % 3 === 0 ? 1 : 0
    out.push({ day, computed: true, opened, resolved, dismissed: 0, gaps, activity: { commit: opened * 2, note_created: resolved * 3 }, by_kind: {} })
  }
  return { start: out[0].day, end: out.at(-1).day, kinds: ['review', 'comment', 'issue_comment', 'merge', 'issue'], days: out }
}
function compareStats(days) {
  const both = dailyStats(days * 2).days
  const period = (xs) => {
    const totals = { opened: 0, resolved: 0, dismissed: 0, gaps: 0, activity: 0 }
    xs.forEach((d) => { ['opened', 'resolved', 'dismissed', 'gaps'].forEach((k) => (totals[k] += d[k])); totals.activity += Object.values(d.activity).reduce((a, b) => a + b, 0) })
    return { start: xs[0].day, end: xs.at(-1).day, computed_days: xs.length, totals, daily: xs,
      check: { ok: true, aggregated: totals.activity, source: totals.activity, mismatch_days: [] } }
  }
  const previous = period(both.slice(0, days)), current = period(both.slice(days))
  const change = Object.fromEntries(Object.keys(current.totals).map((k) => {
    const c = current.totals[k], p = previous.totals[k]
    return [k, { current: c, previous: p, diff: c - p, rate: p ? Math.round(((c - p) / p) * 1000) / 10 : null }]
  }))
  return { days, current, previous, change }
}
const SUGGEST = ['로그인 폼 화면', '로그인', '정체 카드', '정체', '리뷰 기준', '리뷰어', 'GapList.vue', '감지 API', '응답 형식', 'backend/items/views.py']
const suggest = (q) => ({ query: q, suggestions: SUGGEST.filter((s) => s.toLowerCase().startsWith(q.toLowerCase())).slice(0, 8) })
function fileTrends(limit) {
  const day = (i) => new Date(Date.now() + 9 * H - i * 24 * H).toISOString().slice(0, 10)
  const daily = (xs) => xs.map((c, k) => ({ day: day(7 - k), commits: c, code_comments: k % 3 === 0 ? 1 : 0 }))
  return { end_day: day(1), files: [
    { path: 'backend/items/views.py', commits: 9, code_comments: 3, authors: 2, score: 12, daily: daily([1, 0, 2, 1, 3, 1, 1]) },
    { path: 'frontend/src/views/MyItems.vue', commits: 6, code_comments: 1, authors: 1, score: 7, daily: daily([0, 1, 1, 0, 2, 1, 1]) },
    { path: 'pipeline/detector/gap_logic.py', commits: 4, code_comments: 2, authors: 2, score: 6, daily: daily([0, 0, 1, 1, 0, 2, 0]) },
  ].slice(0, limit) }
}
function pipelineStatus() {
  const run = (stage, ok, s, w, message, h) => ({ stage, ok, source_count: s, written_count: w, message, finished_at: at(h), target_day: null })
  return {
    stages: [
      { key: 'events', label: '수집 (이벤트)', count: 231, latest_at: at(0.1) },
      { key: 'docs', label: '논의 문서', count: 48, latest_at: at(0.1) },
      { key: 'search', label: '검색 색인', count: 48, latest_at: at(0.05) },
      { key: 'recommend', label: '추천 계산된 문서', count: 34, latest_at: at(0.6) },
      { key: 'hdfs', label: 'HDFS 적재 (최근 날짜)', count: 32, day: at(24).slice(0, 10), latest_at: at(8) },
    ],
    latest_webhook_at: at(0.1), latest_backfill_at: at(0.2), embedding_missing: 13, keywords_missing: 0, search_matches_docs: true,
    runs: [run('collect', true, 3, 3, '최근 30m: 봉투 3개', 0.1), run('search_index', true, 48, 48, '바뀐 문서 2건 색인', 0.05),
      run('recommend', true, 35, 34, '임베딩 있는 문서 35개 중 34개에 추천', 0.6), run('hdfs_load', true, 32, 32, 'events 32→32, items 5→5', 8)],
  }
}

// ---------- MR 메시지 작성 ----------
const MW = [
  { branch: 'feature/18-login-form', issue: { iid: 18, title: '로그인 폼 만들기' }, mr: null, pushes: [
    { seq: 1, pushed_at: at(6), commits: [{ sha: 'a1c2e3f', message: 'feat: 로그인 폼 UI 추가' }, { sha: 'b4d5f60', message: 'feat: 입력값 검증 추가' }], files: ['LoginForm.vue', 'validators.js'] },
    { seq: 2, pushed_at: at(3), commits: [{ sha: 'c7e8a91', message: 'feat: 로그인 API 연결' }, { sha: 'd2b3c4e', message: 'fix: 비밀번호 오류 메시지 수정' }], files: ['api/auth.js', 'LoginForm.vue', 'stores/user.js'] },
    { seq: 3, pushed_at: at(0.5), commits: [{ sha: 'e5f6a7b', message: 'refactor: 폼 스타일 분리' }], files: ['LoginForm.vue', 'login.css'] },
  ] },
  { branch: 'feature/9-dashboard-card', issue: { iid: 9, title: '대시보드 정체 카드' }, mr: { iid: 9, draft: true, description_empty: null }, pushes: [
    { seq: 1, pushed_at: at(5), commits: [{ sha: 'f1a2b3c', message: 'feat: 정체 카드 상대 시간 표시' }], files: ['GapCard.vue', 'time.js'] },
  ] },
]
const MW_ISSUES = [{ iid: 21, title: '로그인 오류 메시지 정리' }, { iid: 18, title: '로그인 폼 만들기' }, { iid: 9, title: '대시보드 정체 카드' }]
const mwDrafts = {}
const mwOf = (b) => MW.find((x) => x.branch === b)
const mwFiles = (b) => [...new Set(b.pushes.flatMap((p) => p.files))]
const mrWriter = {
  issues: () => ({ issues: MW_ISSUES }),
  branches: () => ({ branches: MW.map((b) => ({ branch: b.branch, push_count: b.pushes.length, commit_count: b.pushes.flatMap((p) => p.commits).length,
    last_pushed_at: b.pushes.at(-1).pushed_at, issue: b.issue, mr: b.mr })) }),
  pushes(branch) {
    const b = mwOf(branch)
    return b && { branch: b.branch, issue: b.issue, target_branch: 'develop', commit_count: b.pushes.flatMap((p) => p.commits).length,
      file_count: mwFiles(b).length, pushes: b.pushes }
  },
  draft: (branch) => mwDrafts[branch] && { ...mwDrafts[branch], stale: false },
  save(branch, title, body) {
    if (mwDrafts[branch]) Object.assign(mwDrafts[branch], { title, body })
    return this.draft(branch)
  },
  make(branch, issueIid) {
    const b = mwOf(branch)
    if (!b) return null
    const commits = b.pushes.flatMap((p) => p.commits)
    const lines = commits.map((c) => c.message.replace(/^\w+: /, ''))
    mwDrafts[branch] = {
      branch, target_branch: 'develop', title: `feat: ${b.issue.title}`,
      body: `## 관련 이슈\nCloses #${issueIid === undefined ? b.issue.iid : issueIid ?? ''}\n\n## 작업 내용\n${lines.map((l) => `- ${l}`).join('\n')}\n\n## 리뷰 포인트\n- ${mwFiles(b)[0]}\n\n## 체크리스트\n- [ ] 리뷰어를 지정했어요\n- [ ] 로컬에서 실행해 봤어요`,
      sources: [{ section: '관련 이슈', text: `Closes #${b.issue.iid}`, refs: { branch: [branch] } },
        ...commits.map((c, i) => ({ section: '작업 내용', text: lines[i],
          refs: { commit: [c.sha], ...(i === 0 ? { file: [mwFiles(b)[0]], mr: ['!12'] } : {}) } })),
        { section: '리뷰 포인트', text: mwFiles(b)[0], refs: { file: [mwFiles(b)[0]] } }],
      past_mrs: [{ iid: 12, title: '로그인 API 추가', url: `${URL}/merge_requests/12` },
        { iid: 7, title: '회원가입 폼 검증', url: `${URL}/merge_requests/7` }],
      suggested_issue: MW_ISSUES[0],
      based_on_pushes: b.pushes.length, sent_diff: true, created_at: at(0),
      gitlab_new_mr_url: `${URL}/merge_requests/new?merge_request[source_branch]=${branch}`,
      open_mr: b.mr ? { iid: b.mr.iid, url: `${URL}/merge_requests/${b.mr.iid}` } : null,
    }
    return mwDrafts[branch]
  },
}

export const mockDb = {
  mrWriter,
  compareStats,
  suggest,
  search,
  similar,
  dailyStats,
  fileTrends,
  pipelineStatus,
  me: () => M[ME_ID],
  members: () => Object.values(M),
  openItems,
  recentlyClosed,
  detailOf,
  closedItem(id) {
    const c = recentlyClosed().find((x) => x.item_id === id)
    if (!c) return null
    const base = { id: c.item_id, kind: c.kind, subtype: c.kind === 'comment' ? 'required' : 'request', status: c.status,
      title: c.title, summary: [], actor: M[2], recipients: [rc(1, c.kind === 'comment' ? 'author' : 'reviewer')],
      target: mrT(5, 'feature/5-x', 5), changed_at: at(30), due_at: at(6), gap_at: at(6), resolved_at: c.resolved_at, resolution: c.resolution }
    const d = detailOf(base)
    d.history.push({ at: c.resolved_at, type: c.status, text: c.closed_text })
    return { ...base, detail: d }
  },
  milestones: () => ({
    milestones: [{ id: 3, title: 'MVP 완성', due_date: kstDate(1), closed_issues: 17, total_issues: 22, web_url: `${URL}/milestones/3` }],
    primary_milestone_id: 3,
  }),
  schedules: {
    list: (month) => schedules.filter((s) => s.date.slice(0, 7) <= month && (s.end_date || s.date).slice(0, 7) >= month).map((s) => ({ ...s, can_edit: s.created_by.member_id === ME_ID })),
    add(body) {
      const s = { ...body, id: nextScheduleId++, created_by: M[ME_ID], created_at: at(0), updated_at: at(0) }
      schedules.push(s)
      return { ...s, can_edit: true }
    },
    put(id, body) {
      const s = schedules.find((x) => x.id === id)
      if (!s) return { error: 404 }
      if (s.created_by.member_id !== ME_ID) return { error: 403 }
      Object.assign(s, body, { updated_at: at(0) })
      return { ...s, can_edit: true }
    },
    del(id) {
      const k = schedules.findIndex((x) => x.id === id)
      if (k < 0) return { error: 404 }
      if (schedules[k].created_by.member_id !== ME_ID) return { error: 403 }
      schedules.splice(k, 1)
      return {}
    },
  },
  settings,
  // 프로젝트 여러 개 (v0.4). 예시 데이터는 프로젝트마다 나누지 않고, 연결 상태만 바뀐다
  projects: () => ({ default_project_id: PROJECTS[0].project_id, projects: [...PROJECTS].sort((a, b) => a.name.localeCompare(b.name)) }),
  connections: (projectId) => {
    const p = PROJECTS.find((x) => x.project_id === projectId) || PROJECTS[0]
    const first = p === PROJECTS[0]
    return {
      gitlab: { project_path: p.path, web_url: p.web_url, last_event_at: first ? at(0.1) : at(30), ok: first },
      mattermost: { channel_name: p.mm_channel_name, last_event_at: first ? at(0.4) : null, ok: first },
      ai: { provider: 'SSAFY GMS', model: 'gpt-5.4-mini', ok: true, tokens_this_week: 18420 },
    }
  },
}

const PROJECTS = [
  { project_id: 1515083, name: 'final-pjt', path: 'tjdgus1947/final-pjt', web_url: 'https://lab.ssafy.com/tjdgus1947/final-pjt', mm_channel_name: 'final-pjt' },
  { project_id: 1498812, name: 'algo-study', path: 'dmsdk702/algo-study', web_url: 'https://lab.ssafy.com/dmsdk702/algo-study', mm_channel_name: 'algo-study' },
]
