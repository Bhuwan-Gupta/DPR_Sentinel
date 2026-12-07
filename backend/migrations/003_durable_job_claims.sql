ALTER TABLE job DROP CONSTRAINT job_status_check;
ALTER TABLE job ADD CHECK (status IN ('queued', 'running', 'succeeded', 'failed'));
DROP INDEX job_queued_idx;
CREATE INDEX job_available_idx ON job (available_at, id) WHERE status IN ('queued', 'running');
