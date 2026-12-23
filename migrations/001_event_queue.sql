-- Apply explicitly with a migration identity; handlers never create schema.
CREATE TABLE camera_events (
    event_id uuid PRIMARY KEY,
    payload jsonb NOT NULL,
    action_policy jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    deadline_at timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '180 seconds'),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN
        ('pending', 'processing', 'succeeded', 'dry_run', 'needs_review', 'expired')),
    attempt_id uuid,
    attempts integer NOT NULL DEFAULT 0,
    started_at timestamptz,
    finished_at timestamptz,
    outcome jsonb
);
CREATE INDEX camera_events_pending ON camera_events (received_at, event_id)
    WHERE status = 'pending';
