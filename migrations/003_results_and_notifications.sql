BEGIN;
-- Historical records are not automatically broadcast after upgrading.
ALTER TABLE camera_events ADD COLUMN report_pending boolean NOT NULL DEFAULT false;
CREATE INDEX camera_events_reports ON camera_events(received_at) WHERE report_pending;
CREATE TABLE event_steps (
    step_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id uuid NOT NULL REFERENCES camera_events(event_id),
    attempt_id uuid NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    kind text NOT NULL,
    target_id text,
    detail jsonb NOT NULL
);
CREATE INDEX event_steps_attempt ON event_steps(event_id, attempt_id, step_id);
CREATE TABLE event_notifications (
    notification_id uuid PRIMARY KEY,
    event_id uuid NOT NULL REFERENCES camera_events(event_id),
    recipient text NOT NULL,
    chat_id text,
    message text NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN
        ('pending', 'sending', 'accepted', 'failed', 'uncertain', 'not_configured')),
    attempts integer NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    result jsonb,
    UNIQUE(event_id, recipient)
);
CREATE INDEX event_notifications_pending ON event_notifications(next_attempt_at)
    WHERE status='pending';
CREATE TABLE notification_attempts (
    notification_id uuid NOT NULL REFERENCES event_notifications(notification_id),
    attempt_number integer NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    result jsonb,
    PRIMARY KEY(notification_id, attempt_number)
);
COMMIT;
