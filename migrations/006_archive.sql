-- Dedicated CamSecEvent only. Independent of the time-critical EDS queue.
BEGIN;
CREATE TABLE archive_events (
    archive_id uuid PRIMARY KEY,
    device_id text NOT NULL,
    source_event_id text NOT NULL,
    document jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    status text NOT NULL CHECK (status IN ('waiting_clip','metadata_only','needs_review','upload_pending','archived','missing_clip')),
    security_event_id uuid UNIQUE REFERENCES camera_events(event_id),
    clip jsonb,
    object_key text UNIQUE,
    archived_at timestamptz,
    retain_until timestamptz,
    UNIQUE(device_id,source_event_id)
);
CREATE TABLE archive_receipts (
    receipt_id uuid PRIMARY KEY,
    archive_id uuid NOT NULL REFERENCES archive_events(archive_id),
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    document jsonb NOT NULL,
    disposition text NOT NULL CHECK (disposition IN ('accepted','duplicate','identity_conflict','security_projection'))
);
CREATE INDEX archive_pending ON archive_events(received_at) WHERE status IN ('waiting_clip','upload_pending','missing_clip');
CREATE INDEX archive_retention ON archive_events(retain_until) WHERE status='archived';
REVOKE ALL ON archive_events,archive_receipts FROM PUBLIC;
COMMIT;
