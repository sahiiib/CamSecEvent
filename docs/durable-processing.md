# Stage 3: durable intake and private worker (local candidate only)

Historical stage record: deployment and execution statements below describe this stage at the time it was written. See [current Stop-only results and safe final state](stop-only-preflight-20261223.md). The owner retained IFTTT's separate Telegram trigger notification; only the Function report establishes EDS outcome.

No deployment, trigger change, database provisioning, or real EDS test has occurred.
This replaces the stage-2 synchronous handler behavior. [Stage 4](event-concurrency.md)
adds identity-aware receipts and shared processing; its semantics supersede the stage-3
notes about independent deliveries below. [Stage 5](results-and-telegram.md) adds durable
verification evidence and a transactional Telegram report queue.

## Flow

1. `index.handler` validates the direct event (or exact temporary legacy command).
2. PostgreSQL commits one `camera_events` row containing the original payload, generated
   receipt UUID, server receipt/deadline times, action-policy snapshot and `pending` state.
   Queue and archive are the same row: there is no separate enqueue operation to lose.
3. After commit, intake requests an **Async** invocation of the private worker, with a
   short timeout and no SDK retry. It returns `202 accepted` with `event_id`, `received_at`
   and `deadline_at`. It never waits for EDS or Telegram. Store/commit failure returns
   `503 event_store_unavailable`; wake failure still returns the durable receipt.
4. `worker.handler` receives a private `{"kind":"drain"}` signal or timer event. It
   selects work from the database; invocation payload cannot select IDs or actions.
5. A PostgreSQL session advisory lock serializes the configured EDS target set across
   worker instances. A committed claim records a unique attempt before EDS processing.
   The connection remains open, outside a transaction, during EDS calls.
6. Worker validates the stored event and checks that target IDs/action flags still match
   the receipt snapshot. It calls the existing EDS logic and commits the outcome. After
   releasing its lock it wakes the next worker to drain backlog; an idle/busy worker
   does not chain more invocations. A recovery timer covers lost wake-ups.

The optional wake configuration defaults empty for local safety. Both configured functions
need it for prompt dispatch. See Alibaba's [InvokeFunction API](https://www.alibabacloud.com/help/en/functioncompute/api-fc-2023-03-30-invokefunction)
and [timer event format](https://www.alibabacloud.com/help/en/functioncompute/time-triggers).
The SDK invocation is locally mocked, not cloud-interoperability verified.

## Durable states and failure behavior

| State | Meaning |
|---|---|
| `pending` | Receipt committed, not claimed |
| `processing` | Claim committed, EDS result not yet durably finalized |
| `succeeded` | Combined: both targets confirmed Stopped/unassigned; stage-4 Stop-only: primary confirmed Stopped |
| `duplicate` / `coalesced` | Stage-4 linked receipts; follow the canonical/shared operation for its result |
| `dry_run` | Worker completed with EDS mutations disabled |
| `needs_review` | Interrupted/failed/unconfirmed result, changed policy, or processing deadline |
| `expired` | Queue deadline reached before processing; no EDS action started for this row |

On a later invocation after a dead session releases the lock, abandoned `processing`
rows become `needs_review / worker_interrupted`. They are not automatically replayed:
EDS might have acted before the process or final database write failed. Manual state
reconciliation/retry tooling belongs to a later stage. Losing the database after EDS
never produces a false persisted success. The worker invocation fails if final writing
fails; its next invocation records the uncertainty.

Stage 5 Stop-only now polls for actual Stopped state; request acceptance alone still
cannot confirm success. Telegram transport success is separate from EDS success; the
[stage-5 outbox](results-and-telegram.md) records per-recipient acknowledgement/retry.
Policy changes (including Dry Run becoming live) do not retroactively change queued work.

This is not exactly-once external execution. Every accepted delivery is archived with
a distinct ID, including repeated deliveries with identical Date text. Stage 4 now provides optional identity-based deduplication and pending-batch coalescing;
v1 Date text alone remains insufficient to identify a retry. Database session loss between a guard and a
remote call also cannot fence an already in-flight Alibaba request; do not claim the
advisory lock makes external effects transactional.

## Time budget and retention

The database assigns a 180-second deadline **from receipt**, not camera detection:
IFTTT Date is still opaque. Before each EDS request the worker checks ownership and
database time, and does not start a new call with ten seconds or less remaining. The
existing roughly 90-second polling loop remains. Already in-flight requests and
Telegram delivery cannot be cancelled by this check. This is a local deadline guard,
not proof of the 180-second camera-to-confirmation requirement.

Prompt Async wake is primary; a recovery timer at one-minute intervals is the proposed
fallback. Cold starts, queue bursts, SDK timing and recovery latency require later
measurement before acceptance. Expired and uncertain events remain visible, never
dropped. Only one operation (up to 100 queued events in stage 4) is processed per invocation to bound runtime; capacity under
bursts is intentionally not claimed.

No deletion is performed by stage 3. Event metadata stays in PostgreSQL. The separate
all-camera-event/video archive and 90-day **clip** retention are still pending; this
endpoint accepts only the agreed unknown-face event plus the migration command.

## Future deployment prerequisites — not performed

- Provision persistent PostgreSQL with private connectivity, TLS certificate validation
  (`sslmode=verify-full` and trusted CA), backups/PITR and monitored storage. Do not use
  FC `/tmp`, SQLite, or this test container as production storage. Keep synchronous
  commit enabled. Transactions use the driver's [commit context](https://www.psycopg.org/psycopg3/docs/basic/transactions.html).
- Apply migrations 001, 002, then `003_results_and_notifications.sql` once with a separate
  migration identity; apply only missing migrations to an existing database. Runtime
  handlers do not migrate or create schema. Intake needs INSERT of `event_id`, `payload`,
  `action_policy` and SELECT of returned receipt columns; worker needs SELECT/UPDATE.
  Stage 4 adds identity/coalescing access; stage 5 adds evidence/outbox table and sequence
  permissions as detailed in their migration notes.
  Neither needs DELETE/DDL. Do not use transaction-mode connection pooling: advisory
  locks require a dedicated/session-pooled connection that remains owned by the worker.
- Set secret `EVENT_DATABASE_URL` per function/DB identity. Keep database connection
  capacity above the capped intake/worker instance count; configure socket/TCP failure
  detection for the chosen environment. Avoid a session-idle timeout shorter than work.
- Deploy **two separate functions** from the candidate package: public intake
  `index.handler`, private processing `worker.handler`. Package every `function/*.py`
  file plus requirements built for Linux Python 3.10 and the FC architecture. Migrations
  are applied separately. Local tests use Python 3.14, not the deployed runtime.
- Intake retains authenticated HTTPS POST and needs permission to invoke only the
  reviewed worker alias. Worker has no public HTTP trigger; restrict InvokeFunction
  permissions to intake/self/timer, and give only worker the reviewed EDS permissions
  and Telegram secrets. The worker's input check is not authentication.
- Both functions need matching target IDs and EDS flags for snapshot comparison. Keep
  flags false until authorized real tests. Put `EVENT_WORKER_FUNCTION` and a pinned
  reviewed `EVENT_WORKER_QUALIFIER` alias/version in both functions. Bound worker
  concurrency/instances and use a recovery timer on that same alias, initially disabled.
  Preserve the pilot 150-second worker timeout initially; measure/review time budgets.
- Keep Telegram setup disabled on intake. Its explicit setup/test compatibility commands
  are still synchronous administrative paths, not part of event receipt.
- Alert on oldest pending age, expired/needs_review rows, worker failure, wake failure,
  database outage, and disabled recovery timer. Cloud alarm provisioning is pending.
- Rollback: disable intake/dispatch/timer, preserve the queue and reconcile processing
  rows and EDS state before changing code. Do not restore the synchronous pilot while
  queued workers can still act. A rollback never reverses desktop/user changes.

## Local validation

Install `function/requirements.txt` in the local virtual environment, then run:

```bash
python tests/run_local_queue_tests.py
git diff --check
```

The runner creates a uniquely named PostgreSQL 17 container with `--network none`, no
published ports, temporary storage and a temporary Unix socket. It uses no existing
database, credentials, or containers and removes its container afterward. A local Docker
daemon and `postgres:17-alpine` are required. Python socket creation is prohibited by tests;
only libpq's Unix socket to this isolated database is used. EDS, FC dispatch and Telegram
clients are mocked or disabled. Unit discovery alone skips database tests unless the
runner supplies its isolated DSN; do not report those skips as integration success.

Coverage includes commit-time failure/no false 202, committed receipt visibility before
dispatch, lost wake recovery, separate-session concurrency, interrupted claim recovery,
final write failure, policy drift, deadline checks before EDS, persisted verified versus
unconfirmed outcomes, and archiving repeated deliveries. These do not establish cloud
permissions, actual durability/backups, FC authentication or real EDS/Telegram outcomes.
