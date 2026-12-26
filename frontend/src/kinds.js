// 항목 5가지의 화면 문구 (판정규칙 v2.1, API 명세 v0.3 1장).
//   label  세부 이름 (상세 배지)
//   todo   받은 것: 내가 할 일 (→ 줄). 서버가 todo_text를 주면 그걸 먼저 쓴다
//   go     받은 것: 주 버튼. 서버가 go_text를 주면 그걸 먼저 쓴다
//   wait   보낸 것: 기다리는 것
//   event  메타 줄: "10:05에 ○○" (받은 것 / 보낸 것)
export const KINDS = {
  review: {
    label: '리뷰 요청', todo: 'MR을 보고 승인하거나 코멘트를 남겨 주세요', go: '리뷰하러 가기',
    wait: (n) => `${n}님 리뷰를 기다리는 중`, event: ['나를 리뷰어로 지정', (n) => `${n}님을 리뷰어로 지정`],
  },
  comment: {
    label: 'MR 코멘트', todo: '고친 뒤 그 코멘트에 답글로 "해결했어요"를 달아 주세요', go: '답하러 가기',
    wait: (n) => `${n}님 답변을 기다리는 중`, event: ['코멘트', () => '코멘트'],
  },
  issue_comment: {
    label: '이슈 코멘트', todo: '답하고 그 코멘트에 답글로 "해결했어요"를 달아 주세요', go: '답하러 가기',
    wait: (n) => `${n}님 답변을 기다리는 중`, event: ['이슈 코멘트', () => '이슈 코멘트'],
  },
  merge: {
    label: '머지 대기', todo: '승인하셨어요. 머지해 주세요', go: '머지하러 가기',
    wait: (n) => `${n}님 머지를 기다리는 중`, event: ['Ready + 승인', () => 'Ready + 승인'],
  },
  issue: {
    label: '이슈 처리', todo: '처리하고 이슈를 닫아 주세요 (연결된 MR이 머지되면 자동으로 닫혀요)', go: '이슈 보기',
    wait: (n) => `${n}님 처리를 기다리는 중`, event: ['나를 담당자로 지정', (n) => `${n}님을 담당자로 지정`],
  },
}
const UNKNOWN = { label: '', todo: '', go: 'GitLab 보기', wait: () => '', event: ['', () => ''] }
export const kindOf = (kind) => KINDS[kind] || { ...UNKNOWN, label: kind }

export const COMMENT_PREFIX = { required: '필수', question: '질문', suggestion: '제안' }
export const prefixOf = (i) => (['comment', 'issue_comment'].includes(i.kind) && i.subtype ? `[${COMMENT_PREFIX[i.subtype]}] ` : '')

// 화면 필터·배지는 4묶음. API의 group 값과 같다
export const GROUPS = [
  { key: 'review', label: '리뷰', tone: 'violet', kinds: ['review'] },
  { key: 'comment', label: '코멘트', tone: 'blue', kinds: ['comment', 'issue_comment'] },
  { key: 'merge', label: '머지', tone: 'green', kinds: ['merge'] },
  { key: 'issue', label: '이슈', tone: 'orange', kinds: ['issue'] },
]
export const groupOf = (kind) => GROUPS.find((g) => g.kinds.includes(kind)) || { key: kind, label: kind, tone: 'gray', kinds: [kind] }

export const ROLE = { frontend: '프론트', backend: '백엔드', data: '데이터' }
export const STATUS = { waiting: '대기', gap: '정체', resolved: '해결', dismissed: '관련 없음' }
