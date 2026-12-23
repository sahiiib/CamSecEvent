-- Stop intake/workers while migrating. Preserve every historical receipt.
BEGIN;
ALTER TABLE camera_events
    DROP CONSTRAINT camera_events_status_check,
    ADD CONSTRAINT camera_events_status_check CHECK (status IN
        ('pending', 'processing', 'succeeded', 'dry_run', 'needs_review', 'expired',
         'duplicate', 'coalesced')),
    ADD COLUMN source_event_id text,
    ADD COLUMN duplicate_of uuid REFERENCES camera_events(event_id),
    ADD COLUMN coalesced_into uuid REFERENCES camera_events(event_id),
    ADD CONSTRAINT camera_events_single_parent CHECK
        (duplicate_of IS NULL OR coalesced_into IS NULL),
    ADD CONSTRAINT camera_events_no_self_parent CHECK
        (duplicate_of IS DISTINCT FROM event_id AND coalesced_into IS DISTINCT FROM event_id);
CREATE UNIQUE INDEX camera_events_source_identity
    ON camera_events ((payload->>'source'), (payload->>'camera'), source_event_id)
    WHERE source_event_id IS NOT NULL AND duplicate_of IS NULL;
CREATE INDEX camera_events_coalesced ON camera_events(coalesced_into)
    WHERE coalesced_into IS NOT NULL AND finished_at IS NULL;
COMMIT;
