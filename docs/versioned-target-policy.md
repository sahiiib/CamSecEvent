# Versioned target policy — local implementation

Status: implemented and tested locally; **not deployed**. Existing cloud functions remain on their previous Dry Run release. No Aqara, IFTTT, EDS, remote database or prior application changes were made for this stage.

## Behavior

The dedicated CamSecEvent PostgreSQL database holds immutable policy revisions and one active revision pointer. `migrations/004_target_policies.sql` creates these objects and an administrator-only publishing function. No policy is seeded automatically. The policy contains schema version 1, EDS region, 1–20 unique desktop IDs and independent `stop` / `unbind` booleans. Currently only the previously reviewed EDS region `ap-southeast-1` is accepted; Frankfurt is the Function region, not the EDS region. The 20-target limit is a conservative configuration bound, not demonstrated capacity within the 180-second objective.

Use [the placeholder example](../config/target-policy.example.json); replace its fake IDs in a private file. Target strings must match `ecd-` followed by 1–64 ASCII letters, digits or hyphens, without whitespace. Unknown fields, unsupported region/schema, duplicate/empty/excessive targets and non-boolean actions are rejected in both Python and the database publishing function. There is no Bind option.

The public webhook contract is unchanged and cannot carry targets or a revision. Intake reads the active policy within the receipt transaction and persists a complete snapshot: revision, region, list, configured actions, execution gates and effective actions. `EDS_STOP_ENABLED` and `EDS_UNBIND_ENABLED` remain independent safety gates; an action is effective only if both its configured action and its exact `true` gate agree. Both gates false means Dry Run, with no EDS client creation. The old primary/secondary environment variables are ignored by this source version.

Stop-only now reconciles the whole configured list without enabling Unbind. It requires a complete final observation for every target and journals every Stop separately. Reports use the stored list and revision. Historical primary/secondary results remain readable but their old snapshots are never executable by the new worker.

**Unbind execution is deliberately blocked in this stage.** An effective Unbind request, alone or combined, returns `unbind_not_ready` and becomes `needs_review`, before creating an EDS client or issuing Stop. The old Stop-then-Unbind implementation and ModifyEntitlement call have been removed from reconciliation. Resolve the API/state-ordering gate and implement its separately tested state machine before enabling it. This stage separates target selection and action intent; it does not certify production assignment removal.

## Drift, update fencing and rollback

Worker checks the full current snapshot against the event at start, during processing, and before final status selection. Revision changes, even with identical document contents, invalidate older queued work. A changed gate also fails comparison. Missing or invalid configuration never falls back to the old environment targets: valid camera receipts are archived and processed as `needs_review`. If the schema/database itself is inaccessible, intake returns 503 and does not acknowledge durability.

Immediately around each mutation, worker takes a shared PostgreSQL session advisory lock, checks the active revision and work deadline, commits intent, performs the request and records its result before unlocking. The publisher takes the matching exclusive transaction lock. Publication cannot activate a new revision during an admitted request while the worker's database session remains healthy. New worker mutation entry during an update fails closed. This is not an Alibaba-side transaction or cancellation mechanism: a request already accepted by EDS may complete after revocation or loss of the DB session. Preserve uncertain results; do not infer absence of effects from a connection error.

Policy updates use compare-and-swap against the expected active revision. Each success appends the document, previous revision, database `session_user`, time and reason, then moves the active pointer atomically. Stale administrator edits fail. Runtime/admin users cannot rewrite history through the supported privileges. The migration owner remains a trusted administrative boundary.

To roll back a policy, publish the prior document as a **new** revision with the current expected revision and a reason. Never move the pointer backward, overwrite a historical row, reset the sequence, or reuse an old revision. Old queued events remain review-only; do not replay them under the new list. Policy updates do not enable sources, change Function code or grant EDS permission.

## Administrative workflow (future approved deployment)

The CLI defaults to offline validation; no database connection is made without `--apply`:

```sh
python scripts/publish_target_policy.py /private/target-policy.json \
  --expected-revision 0 --reason 'initial reviewed Dry Run policy'
```

After explicit deployment approval and privileged schema preparation, publish with a separate administrative connection provided via `CAMSEC_POLICY_ADMIN_DATABASE_URL`, never a command-line password or Function environment. The CLI intentionally does not fall back to `EVENT_DATABASE_URL`. Add `--apply` to the validated command. Use the current active revision instead of 0 for later publications. The script prints only the assigned revision. Record the affected target set and review it privately before applying.

Privilege setup is deliberately not automatic. The migration owner must be separate from runtime users. Grant runtime identities SELECT on `target_policy_revisions` and `target_policy_active`; grant the dedicated policy administrator SELECT for review and EXECUTE on `publish_target_policy(jsonb,bigint,text)`. Do not grant direct INSERT/UPDATE/DELETE/TRUNCATE, sequence access, object ownership, schema CREATE or inherited administrator membership to runtime. Do not give the administrator direct table writes. The migration revokes PUBLIC access to tables and the publishing function; review pre-existing/default/inherited privileges as part of deployment preflight.

For the existing identity names, future reviewed grants would be:

```sql
GRANT SELECT ON target_policy_revisions, target_policy_active TO camsec_intake, camsec_worker;
-- policy_administrator is a separately provisioned identity, never an FC login.
GRANT SELECT ON target_policy_revisions, target_policy_active TO policy_administrator;
GRANT EXECUTE ON FUNCTION publish_target_policy(jsonb, bigint, text) TO policy_administrator;
```

These are instructions, not statements applied to the server in this stage. Do not replace the recorded cloud release using the historical deployment script's old pinned archive checksum; prepare a new reviewed release when deployment is authorized.

## Future migration and release gate

1. Keep Aqara off and Applet disconnected. Account for active/queued work, preserve private configuration/code backups and verify a CamSecEvent-only backup restore. Do not access the previous project's database.
2. Apply migration 004 with the migration identity, verify effective privileges (including inherited rights), then publish a reviewed policy with both actions false. Keep both Function execution gates false.
3. Deploy matching new intake/worker versions only after approval. Verify snapshot receipt, policy drift review, recovery timer routing and Telegram reporting in Dry Run. Old pending snapshots intentionally become review-only; historical results are preserved.
4. Prove at least five minutes of quiescence and preserve a known-good Dry Run rollback. No live EDS gate or Unbind activation is included in this stage.
5. If rolling back code, keep all new policy/audit tables and event evidence. Keep gates false in both versions, restore safe routes/roles and account for queued invocations. Do not use schema deletion as rollback or activate an older live primary/secondary release.

## Local validation

The full suite runs with mocked EDS/Telegram and prohibited Python sockets; PostgreSQL is disposable, uses a Unix socket and `docker --network none`, and exposes no host port. Tests cover multi-target Stop without Unbind; blocked Unbind-only/combined requests; strict Python/SQL policy validation; missing/corrupted policy; caller target rejection; queued revision change and rollback; between-target drift; mutual exclusion with policy publication; lock release on failure; compare-and-swap conflicts; runtime/admin privilege separation and audit identity; legacy snapshot review; existing queue, duplicate, evidence and notification behavior.

Validation result for this stage: **110 tests passed** on disposable PostgreSQL 17, with external clients mocked. Dependency consistency, offline CLI validation, Python compilation and `git diff --check` also passed. No remote migration or deployment was performed.

Run with installed local dependencies:

```sh
python tests/run_local_queue_tests.py
```

The only database mutations in this stage are in that disposable local test database. Migration and publication remain unapplied remotely.
