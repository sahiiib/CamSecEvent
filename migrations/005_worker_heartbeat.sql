-- Only the dedicated CamSecEvent database. No deployment in this local stage.
BEGIN;
CREATE TABLE worker_heartbeat (
    name text PRIMARY KEY CHECK (name='worker'),
    last_seen timestamptz NOT NULL,
    last_status text NOT NULL CHECK (last_status IN ('idle','busy','dry_run','succeeded','needs_review'))
);
REVOKE ALL ON worker_heartbeat FROM PUBLIC;
-- Later deployment: worker gets SELECT/INSERT/UPDATE, monitor gets SELECT only.
COMMIT;
