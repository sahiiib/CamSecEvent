# Stage 4: duplicate deliveries and concurrent events (local candidate)

Historical stage record: deployment and execution statements below describe this stage at the time it was written. See [current Stop-only results and safe final state](stop-only-preflight-20261223.md). The owner retained IFTTT's separate Telegram trigger notification; only the Function report establishes EDS outcome.

No deployment, cloud configuration change or real EDS test is included. The existing
IFTTT template remains version 1. [Stage 5](results-and-telegram.md) now adds durable
verification journals and Telegram outbox delivery to this design. Its Date text is not a unique camera event identity.

## Two distinct protections

**Identity-based deduplication:** optional contract version 2 carries a stable
`source_event_id`. A PostgreSQL unique index on `(source, camera, source_event_id)`
arbitrates concurrent deliveries. Only the first becomes executable. Every later
delivery still receives its own archived row/receipt, with `duplicate_of` pointing
to that first receipt. This works across processes/restarts and after success,
failure, expiry or policy changes. Retrying does not reset the original deadline or
authorize another attempt. The first payload is immutable.

An identical ID with different validated payload is an identity conflict: archive it
as `needs_review`, return `409 event_identity_conflict`, and do not dispatch that
delivery. The original is not cancelled or changed. Exact equality is semantic JSON
object equality; JSON field order does not matter, but Date text does. Changing target
configuration does not make the same source event new. A distinct incident needs a new
source ID; do not change IDs to blindly replay an uncertain EDS action.

**Shared processing of queued events:** version-1 messages lack a trustworthy ID, so
they are never marked duplicates based on matching Date text, a payload hash or a
time window. Instead, when a worker claims a direct unknown-face event, it attaches
up to 99 other currently pending direct events with the same source, camera and exact
action policy to that operation. Each retains its original payload and receipt.
They need the same target-state reconciliation, so one execution can cover the batch.
This is action coalescing, not a claim that the camera events are identical.

The batch is frozen before any EDS work. Events arriving after the batch-selection
statement remain pending for a new run, even with identical payloads. No debounce
delay is added. Legacy command receipts remain serialized, independently processed
and archived; they have no source identity and are not included in direct-event batches.

## Version 2 (optional, not an IFTTT migration instruction)

```json
{"schema_version":2,"source":"aqara_ifttt","camera":"Gogol","event_type":"unknown_face_detected","reported_at":"December 23, 2026 at 02:00PM","source_event_id":"camera-occurrence-123"}
```

All v1 fields/validation remain, with version `2` and one required additional field:
`source_event_id` is 1–128 ASCII characters, starts with a letter/digit, and thereafter
allows letters/digits, `.`, `_`, `:`, `-`. Extra fields still fail validation. Version 1
continues to require exactly its original five fields.

The sender must preserve this ID **and the original payload** across retries and assign
a different ID to every distinct occurrence. The current reviewed IFTTT ingredients
do not establish such an ID. Do not put `{{Date}}`, a constant, or a freshly generated
per-delivery UUID in this field and call it deduplication. Until a real upstream ID is
available, keep v1 and use shared processing/current-state reconciliation. Full
cross-delivery identity deduplication for the existing IFTTT route remains limited by
that missing upstream information.

## Receipt and outcome semantics

All committed receipts include `event_id`, `received_at`, `deadline_at`,
`canonical_event_id` and `disposition`:

| Disposition | HTTP response | Work |
|---|---|---|
| `queued` | `202 accepted` | This is the canonical receipt, initially pending |
| `duplicate` | `202 accepted` | No new work; canonical event owns the result |
| `identity_conflict` | `409 event_identity_conflict` | No new work; conflicting delivery needs review |

`canonical_event_id` equals `event_id` for v1/new v2 events. Duplicate receipt timestamps
describe delivery, not a new execution budget. A duplicate's `finished_at` records its
classification, **not EDS completion**. Resolve its `duplicate_of` to the canonical row;
if that row has `coalesced_into`, follow that link to the operation's full outcome.
Identity conflicts must not inherit a successful original result.

A batch follower has `status=coalesced`, zero attempts and `coalesced_into` pointing
directly to its operation. While active its outcome is `shared_processing`. Completion
atomically saves the root result and follower `shared_result / result_status` with
the same finish time. A crash/final-write failure leaves uncertainty; the next worker
marks the root `needs_review` and propagates that state to every unfinished follower.
No automatic replay or silent success is introduced. Duplicate and coalesced receipts
never independently execute EDS or Telegram processing.

## Concurrency, deadlines and EDS limits

- The existing session advisory lock serializes all workers for this configured
  target set. A competing worker returns busy while intake can keep committing events.
- Claim order is earliest deadline, then receipt time/UUID. Expired events are excluded
  before batching; followers have deadlines at least as late as the root. The existing
  root guard therefore imposes the earliest budget on shared work. Batch size is bounded
  at 100; remaining work is drained by the next wake/timer.
- Differing target/action policies are never merged. Policy drift still requires review.
- Stop-only now describes the configured target before mutating: `Stopped` produces
  `stopped_confirmed`, `Running` permits one request, and missing/other states (including
  `Stopping`) produce an unconfirmed outcome without another stop. This path now also
  requires `ecd:DescribeDesktops` permission in a future deployment.
- The combined path already reconciles power/assignment state. A later v1 event still
  rechecks it, but sends no Stop/Unbind when the observed desired state already holds.
- This is not exactly-once execution at Alibaba. A lost database session cannot cancel
  an in-flight EDS request; a stale remote observation can also be ambiguous. Repeated
  v1 messages after a batch cannot be reliably distinguished from new camera events.
  Such ambiguity is not resolved by dropping events or claiming a successful result.
- Stage 5 now implements bounded per-recipient Telegram acknowledgement/retry recording.
  Video archiving and proof of the 180-second camera-to-confirmation objective remain pending.

## Migration and local verification

For a later authorized deployment, pause intake/dispatch/workers and preserve database
backup first. Apply `001_event_queue.sql` to a new database, then
`002_event_identity_and_coalescing.sql`; an existing stage-3 database needs only `002`.
Stage 5 additionally requires `003_results_and_notifications.sql`.
The second migration is transactional and preserves existing rows/outcomes. It is not
automatically run by handlers and is not intended to be applied twice.

Intake now needs INSERT permission for the new identity/link/classification fields and
SELECT of payload/source identity/duplicate link in addition to receipt columns. Worker
needs SELECT/UPDATE including coalescing fields. Keep runtime roles without DELETE/DDL,
use PostgreSQL READ COMMITTED, and retain session-pooling requirements from stage 3.
Short lock/statement timeouts can return 503 under contention; a retry is not falsely
acknowledged. Identity records currently have no expiry. Future metadata cleanup must
preserve the required deduplication horizon and linked results; clip retention is separate.

Do not roll old worker code back over new identity/coalescing data without a reviewed
reconciliation plan. Existing stage-3 backups remain private and unchanged.

Run `python tests/run_local_queue_tests.py`. Tests use a disposable PostgreSQL database,
concurrent independent sessions/threads and mocked EDS/Telegram/FC. Coverage includes
eight concurrent retries, conflicting IDs, retry after completion/policy change, v1
bursts, mid-run arrivals, competing workers, policy isolation, interrupted batches,
atomic finalization, batch/deadline bounds, state-aware Stop/Unbind and data-preserving
migration. No cloud invocation is necessary.
