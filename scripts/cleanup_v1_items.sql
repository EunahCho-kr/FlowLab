-- 12/14 전(판정규칙 v1) 형식으로 열려 있는 항목을 "관련 없음"으로 닫는다. 지우지 않는다 (기록은 남김).
-- Flink는 이 항목들을 재시작 복구에서 이미 건너뛰고, 대시보드에서 안 보이게 하려는 것.
--   docker compose exec -T postgres psql -U sotong sotong < scripts/cleanup_v1_items.sql
BEGIN;

-- 먼저 몇 개인지 본다
SELECT kind, status, count(*) FROM items
WHERE status IN ('waiting', 'shared', 'gap')
  AND (
        kind = 'person'                                            -- 변경 (추측)
     OR status = 'shared'                                          -- 전달·확인 분리
     OR (kind = 'change' AND (split_part(item_key, ':', 4) ~ '[a-f]'
                              OR length(split_part(item_key, ':', 4)) >= 7))  -- change:{p}:{규칙}:{커밋 sha}
     OR (kind = 'review' AND subtype = 'reply')                    -- 옛 코멘트 답변 (지금은 kind=comment)
  )
GROUP BY kind, status;

UPDATE items SET status = 'dismissed', resolution_method = 'manual', resolution_signal = 'dismiss',
                 resolved_at = now(), updated_at = now()
WHERE status IN ('waiting', 'shared', 'gap')
  AND (
        kind = 'person'
     OR status = 'shared'
     OR (kind = 'change' AND (split_part(item_key, ':', 4) ~ '[a-f]'
                              OR length(split_part(item_key, ':', 4)) >= 7))
     OR (kind = 'review' AND subtype = 'reply')
  );

COMMIT;
