-- 리플레이 샘플(project_id 1234)용 DB 준비. 여러 번 돌려도 된다.
-- 실제 프로젝트(GITLAB_PROJECT_ID) 데이터는 건드리지 않는다.
--   docker compose exec -T postgres psql -U sotong sotong < scripts/replay_db_reset.sql

BEGIN;

-- 1. 지난 리플레이 결과 지우기 (Django FK는 DB에서 CASCADE가 아니라서 자식부터 지운다)
DELETE FROM sent_notifications WHERE item_id IN (SELECT id FROM items WHERE project_id = 1234)
                                  OR split_part(item_key, ':', 2) = '1234';
DELETE FROM item_actions    WHERE item_id IN (SELECT id FROM items WHERE project_id = 1234);
DELETE FROM item_recipients WHERE item_id IN (SELECT id FROM items WHERE project_id = 1234);
DELETE FROM item_commits    WHERE item_id IN (SELECT id FROM items WHERE project_id = 1234);
DELETE FROM events          WHERE project_id = 1234;
DELETE FROM items           WHERE project_id = 1234;

-- 2. 샘플용 가짜 프로젝트 (items.project_id FK 때문에 필요)
INSERT INTO projects (id, path, web_url, default_branch)
VALUES (1234, 'replay/sample', 'http://replay.invalid/sample', 'develop')
ON CONFLICT (id) DO NOTHING;

COMMIT;
