# Deadlines and uncertain EDS results — local stage 2

Status: local implementation only. No deployment, cloud configuration change, remote database access or EDS call was made. Keep the currently deployed release in Dry Run and Aqara off. Stage 1's Unbind gate remains closed.

## What the 180 seconds means

Every canonical event retains its original PostgreSQL `received_at` and `deadline_at` (receipt plus 180 seconds). Queue delay consumes that interval. Worker starts, timer recovery, duplicate delivery and policy changes do not reset the original event deadline. Followers only share processing when their deadlines are no earlier than the root. Each duplicate receipt remains archived separately; a canonical stable-ID event is not re-executed.

The source currently does not provide a trusted precise camera-occurrence timestamp. Therefore this enforcement covers **server receipt to recorded result**, not a guaranteed 180 seconds from unknown-face occurrence. Camera/IFTTT transit latency must still be measured separately. Neither the raw IFTTT date nor the phone's push arrival time is promoted to a trusted deadline anchor. The conditional approximately 25-second camera trial remains evidence for one event, not a general SLA.

## Budget and transport boundaries

`execution_budget.py` uses a monotonic clock and remaining time sampled from PostgreSQL:

- Event work stops before the original deadline, with a **10-second finalization reserve**.
- A worker's processing window is at most **130 seconds from `run_once` entry**, including DB/claim overhead. This replaces the previous independent 90-second reconciliation cap. The intended FC timeout remains **150 seconds**; deployment preflight must verify it before shipping this release.
- The effective work window is the smaller of those limits. New database samples may shorten it, never extend it. Sampling is anchored before the DB call so round-trip time cannot grant extra budget; moving the DB wall clock backwards cannot extend the local window.
- A new SDK request requires more than **five seconds** left in the work window. Runtime options explicitly disable retries (`autoretry=false`, `max_attempts=1`) and set a 1-second connect timeout plus a 4-second read timeout, overriding client defaults.
- Guards run before requests and after responses. Stop's intent commits before the request under the policy mutation fence. An accepted or uncertain request is attempted at most once per target in that attempt.
- Pending events with at most ten seconds left are archived as expired without EDS work. `queue_budget_exhausted` distinguishes reserved-finalization time from an actually elapsed `queue_deadline_exceeded`.

SDK/network timeouts are not a hard remote cancellation primitive. A call can overrun locally or take effect remotely after its response is lost. The post-response and final database checks prevent that evidence being presented as an on-time success; they cannot reverse an already accepted Stop. The existing journal/recovery behavior preserves uncertainty if the platform kills the invocation before it can finish. No background cancellation thread or mutation retry is introduced.

## Result rules

| Situation | Result |
|---|---|
| All selected targets observed Stopped together, guards valid and final result recorded before deadline | `succeeded` / `stopped_confirmed` |
| Stop accepted but only Stopping, Starting, updating or otherwise unverified states observed | Continue bounded read-only polling; no repeated Stop; then `needs_review` if work budget expires |
| Stop raises timeout/transport/SDK error | Action is `uncertain`; fresh on-time state observations may still confirm the final state. Preserve the uncertain action even when state is subsequently confirmed |
| Describe fails or a target is missing/ambiguous | `needs_review`; retain prior observations and action evidence |
| Deadline exhausted before an intended request is sent | Record `not_sent` when that fact is known and can be journaled; do not send |
| Crash after durable intent with no durable result | Recovery records `worker_interrupted`; unresolved intent is represented as `uncertain` / `action_result_missing`, never silently replayed |
| Only some targets confirmed | No aggregate success; preserve available per-target results/observations |
| Stopped response arrives after the work window | Preserve the observation but no success marker; `needs_review` |
| Deadline passes between verification and final database write | Atomic final gate returns `needs_review` / `result_deadline_exceeded`, `verified=false`, `late_observation=true`; warning report only |

The final update locks the owned event and uses **one database timestamp** for deadline comparison, outcome/status and `finished_at`, avoiding contradictory fields at the boundary. It checks durable verification evidence first. A stale owner cannot finish the event. `finished_within_deadline` records timing regardless of outcome; `deadline_met` means a verified successful EDS result was recorded before the server deadline. These fields do not represent physical transaction-commit time or Telegram delivery time. Database timeouts and the reserve limit exposure, but do not promise a hard commit-latency guarantee.

Terminal review/expired events are never automatically requeued, and later timer invocations do not rewrite them as success. This stage adds no automatic long-running or ten-minute follow-up verification job. Any separately authorized later observation must remain separate from the original on-time result; do not rewrite history or repeat a mutation to discover its outcome. A new real v1 event can still cause a new state reconciliation; this is not a cross-delivery exactly-once guarantee.

## Telegram and recovery

Outbox persistence remains part of event finalization. Reports include the server-basis deadline and warn that an uncertain request may have taken effect. API acceptance is not a read receipt. If the worker has consumed 120 seconds or more by the time it reaches reporting, it defers inline notification draining to the recovery timer instead of consuming the final platform budget. A later idle timer still drains the outbox. Telegram failure or retry never restarts EDS work. Delivery/retry can outlive the EDS deadline; EDS timing and notification timing are separate.

The intended 150-second Function timeout, available DB latency, recovery-timer health and queue capacity require verification in a future approved deployment. A lower platform timeout could interrupt persistence despite the local budget and must not be enabled silently.

## Local verification and deployment gate

Tests use virtual clocks, mocked external clients and a disposable PostgreSQL container with `--network none` and no exposed port. Coverage includes queue-consumed budget; 90/130/150/180-second boundaries; exact reserve/request cutoffs; database round-trip latency; explicit SDK timeout/retry options; late Stopped replies; mutation timeout with/without final confirmation; prolonged Stopping/update states; missing durable action result after crash; partial multi-target outcome; expiration during finalization; notification deferral/recovery; and preservation of expired history.

Validation result: **131 tests passed** locally, including the existing policy/queue/reporting suite. Dependency consistency, Python compilation and `git diff --check` passed.

Run `python tests/run_local_queue_tests.py` with the project's local dependencies. This stage adds no schema migration; stage 1's migration 004 is still required before a future new-code deployment. All live deployment, source activation, EDS access and Unbind work remain outside this instruction. Preserve backup/rollback and a five-minute quiet-window gate for that future window.
