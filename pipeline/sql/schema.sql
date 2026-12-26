-- 파이프라인이 만들고 쓰는 테이블 (12/18 명세 F1302~F1311). Django는 읽기만 한다 (managed = False).
-- compose의 db-schema 서비스가 up 할 때마다 돌린다. 전부 IF NOT EXISTS라 다시 돌려도 된다.

CREATE EXTENSION IF NOT EXISTS vector;

-- 서비스 원본 (F1302): 사람이 읽는 단위의 "논의 문서". events(행동 기록)를 Flink가 묶어서 만든다 (F1303)
--   thread  코멘트 스레드 하나 (첫 코멘트 + 답글)   doc_key = thread:{project}:{discussion_id}
--   mr      MR 하나 (제목 + 설명)                   doc_key = mr:{project}:{iid}
--   issue   이슈 하나 (제목 + 본문)                  doc_key = issue:{project}:{iid}
--   mm      MM 메시지 하나                           doc_key = mm:{post_id}
CREATE TABLE IF NOT EXISTS docs (
    id               bigserial PRIMARY KEY,
    doc_key          text        NOT NULL UNIQUE,   -- 같은 데이터 판단 기준. 다시 들어오면 갱신
    project_id       bigint      NOT NULL,
    kind             text        NOT NULL CHECK (kind IN ('thread', 'mr', 'issue', 'mm')),
    mr_iid           int,                            -- thread면 그 스레드가 달린 MR
    issue_iid        int,                            -- thread면 그 스레드가 달린 이슈
    discussion_id    text,
    post_id          text,
    title            text        NOT NULL DEFAULT '',
    body             text        NOT NULL DEFAULT '',
    author_member_id int,                            -- 처음 쓴 사람 (팀원이 아니면 NULL)
    state            text,                           -- thread: open/resolved, mr: opened/merged/closed, issue: opened/closed
    url              text,
    note_count       int         NOT NULL DEFAULT 0, -- thread의 코멘트 수
    prefix           text,                           -- thread 첫 코멘트 머리말: required/question/suggestion
    created_at       timestamptz NOT NULL,           -- GitLab·MM에서 처음 쓰인 시각
    updated_at       timestamptz NOT NULL,           -- 우리 DB에서 내용이 바뀐 시각 (검색 색인이 이걸 기준으로 바뀐 것만 읽는다)
    content_hash     text        NOT NULL,           -- 이게 같으면 다시 들어와도 아무것도 안 바꾼다
    keywords         text[],                         -- 가공 결과. NULL = 아직 안 함
    embedding        vector(1536),                   -- 가공 결과. NULL = 아직 안 함 또는 실패 (다시 시도 대상)
    text_hash        text,                           -- embedding을 만든 제목+본문의 해시. 본문이 바뀌면 다시 만든다
    processed_at     timestamptz
);
-- 12/18: MR 문서의 추가 정보 (MR 메시지 작성이 "비슷한 지난 MR"을 찾을 때 필터·점수로 쓴다)
--   {"source_branch", "target_branch", "merged_at", "linked_issue_iid", "files": [...]}. 다른 종류는 {}
ALTER TABLE docs ADD COLUMN IF NOT EXISTS meta jsonb NOT NULL DEFAULT '{}';
CREATE INDEX IF NOT EXISTS docs_updated_at_idx ON docs (updated_at);
CREATE INDEX IF NOT EXISTS docs_mr_idx ON docs (project_id, mr_iid);
CREATE INDEX IF NOT EXISTS docs_issue_idx ON docs (project_id, issue_iid);

-- 추천 (F1305): 문서마다 미리 계산한 "비슷한 이전 논의". 다시 계산하면 그 문서 것을 통째로 바꾼다
CREATE TABLE IF NOT EXISTS doc_recommendations (
    doc_id       bigint      NOT NULL REFERENCES docs (id) ON DELETE CASCADE,
    rank         smallint    NOT NULL,               -- 1부터
    rec_doc_id   bigint      NOT NULL REFERENCES docs (id) ON DELETE CASCADE,
    score        real        NOT NULL,
    reasons      jsonb       NOT NULL DEFAULT '[]',  -- 화면에 보여 줄 이유: ["같은 파일 settings.py", "키워드 응답·형식"]
    computed_at  timestamptz NOT NULL,
    PRIMARY KEY (doc_id, rank)
);

-- 일 집계 (F1304): 서울 날짜 × 항목 종류. 같은 날짜를 다시 돌리면 그 날짜 행을 지우고 다시 넣는다
--   kind = review / comment / issue_comment / merge / issue / all (all은 종류 합계 + 그날 이벤트 수)
CREATE TABLE IF NOT EXISTS daily_stats (
    day                     date        NOT NULL,
    project_id              bigint      NOT NULL,
    kind                    text        NOT NULL,
    opened                  int         NOT NULL DEFAULT 0,  -- 그날 열린 항목
    resolved                int         NOT NULL DEFAULT 0,  -- 그날 해결된 항목
    dismissed               int         NOT NULL DEFAULT 0,  -- 그날 관련 없음으로 닫힌 항목
    gaps                    int         NOT NULL DEFAULT 0,  -- 그날 정체된 항목
    median_resolve_minutes  real,                            -- 그날 해결된 항목의 열림→해결 중앙값
    activity                jsonb       NOT NULL DEFAULT '{}', -- kind=all만: {"note_created": 12, "commit": 5, ...}
    computed_at             timestamptz NOT NULL,
    PRIMARY KEY (day, project_id, kind)
);

-- 기간 분석 (F1307): 최근 7일 동안 논의가 몰린 파일. HDFS의 최근 7개 날짜 파티션을 Spark가 읽어 계산한 결과의
-- 화면용 사본 (원본 결과는 HDFS /sotong/analysis/file_trends/end_day=…)
-- 12/18: 처음 정한 "요일 × 시간대"(rhythm_stats)에서 바꿈
DROP TABLE IF EXISTS rhythm_stats;
CREATE TABLE IF NOT EXISTS file_trends (
    end_day        date        NOT NULL,   -- 이 날짜까지 7일 (서울)
    project_id     bigint      NOT NULL,
    path           text        NOT NULL,
    commits        int         NOT NULL DEFAULT 0,  -- 7일 동안 이 파일을 바꾼 커밋
    code_comments  int         NOT NULL DEFAULT 0,  -- 7일 동안 이 파일 줄에 달린 코멘트(DiffNote)
    authors        int         NOT NULL DEFAULT 0,  -- 손댄 사람 수 (커밋 + 코멘트)
    score          real        NOT NULL DEFAULT 0,  -- 순위 기준: commits + code_comments
    daily          jsonb       NOT NULL DEFAULT '[]', -- [{"day": "2026-12-12", "commits": 1, "code_comments": 0}, ...] 7개, 없는 날은 0
    computed_at    timestamptz NOT NULL,
    PRIMARY KEY (end_day, project_id, path)
);

-- 단계별 건수 (F1311): 배치·색인·추천 작업이 끝날 때 한 줄씩 남긴다. 파이프라인 상태 화면이 읽는다
--   stage = collect / hdfs_load / daily_report / file_trends / search_index / recommend / embed_retry
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id             bigserial   PRIMARY KEY,
    stage          text        NOT NULL,
    target_day     date,
    source_count   bigint,                 -- 읽은 건수
    written_count  bigint,                 -- 쓴 건수 (대조용)
    ok             boolean     NOT NULL,
    message        text,
    started_at     timestamptz NOT NULL,
    finished_at    timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS pipeline_runs_stage_idx ON pipeline_runs (stage, finished_at DESC);
-- v0.4 프로젝트 여러 개: 주기 수집(collect)은 프로젝트마다 한 줄. 다른 단계와 예전 줄은 NULL
ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS project_id bigint;
