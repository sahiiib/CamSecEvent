-- Explicit migration identity only. No implicit policy or live activation.
BEGIN;
CREATE TABLE target_policy_revisions (
    revision bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    previous_revision bigint REFERENCES target_policy_revisions(revision),
    document jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    created_by text NOT NULL DEFAULT session_user,
    reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 500)
);
CREATE TABLE target_policy_active (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    revision bigint NOT NULL REFERENCES target_policy_revisions(revision)
);

CREATE FUNCTION publish_target_policy(proposed jsonb, expected_revision bigint, change_reason text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE current_revision bigint; new_revision bigint;
BEGIN
    -- Publisher serializes with workers immediately around journal + mutation.
    PERFORM pg_advisory_xact_lock(724390120033);
    SELECT revision INTO current_revision FROM public.target_policy_active WHERE singleton;
    IF coalesce(current_revision, 0) IS DISTINCT FROM expected_revision THEN
        RAISE EXCEPTION 'target_policy_revision_conflict';
    END IF;
    IF proposed IS NULL OR jsonb_typeof(proposed) <> 'object' THEN
        RAISE EXCEPTION 'invalid_target_policy';
    END IF;
    IF (SELECT count(*) FROM jsonb_object_keys(proposed)) <> 5
       OR NOT proposed ?& ARRAY['schema_version','region','targets','stop','unbind']
       OR jsonb_typeof(proposed->'schema_version') <> 'number'
       OR proposed->>'schema_version' IS DISTINCT FROM '1'
       OR proposed->>'region' IS DISTINCT FROM 'ap-southeast-1'
       OR jsonb_typeof(proposed->'stop') <> 'boolean'
       OR jsonb_typeof(proposed->'unbind') <> 'boolean'
       OR jsonb_typeof(proposed->'targets') <> 'array' THEN
        RAISE EXCEPTION 'invalid_target_policy';
    END IF;
    IF jsonb_array_length(proposed->'targets') NOT BETWEEN 1 AND 20
       OR EXISTS (SELECT 1 FROM jsonb_array_elements(proposed->'targets') AS t(value)
                  WHERE jsonb_typeof(value) <> 'string'
                     OR (value #>> '{}') !~ '^ecd-[A-Za-z0-9-]{1,64}$')
       OR (SELECT count(*) <> count(DISTINCT value)
           FROM jsonb_array_elements(proposed->'targets')) THEN
        RAISE EXCEPTION 'invalid_target_policy_targets';
    END IF;
    INSERT INTO public.target_policy_revisions(previous_revision, document, created_by, reason)
        VALUES (current_revision, proposed, session_user, change_reason)
        RETURNING revision INTO new_revision;
    INSERT INTO public.target_policy_active(singleton, revision) VALUES (true, new_revision)
        ON CONFLICT(singleton) DO UPDATE SET revision=excluded.revision;
    RETURN new_revision;
END $$;
REVOKE ALL ON FUNCTION publish_target_policy(jsonb, bigint, text) FROM PUBLIC;
REVOKE ALL ON target_policy_revisions, target_policy_active FROM PUBLIC;
-- Deployment grants SELECT to the existing runtime role, EXECUTE only to the
-- separate administrative identity. Runtime must not own these objects, inherit
-- the admin role, or have DML/sequence/schema-creation privileges on them.
COMMIT;
