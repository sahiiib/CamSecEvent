# Stage 5: durable EDS evidence and Telegram outcome reports

Historical stage record: deployment and execution statements below describe this stage at the time it was written. See [current Stop-only results and safe final state](stop-only-preflight-20261223.md). The owner retained IFTTT's separate Telegram trigger notification; only the Function report establishes EDS outcome.

Local candidate only. Nothing has been deployed or invoked against real EDS, Telegram,
or Function Compute. Prior backup/configuration remains unchanged.

## What counts as success

The worker no longer equates a successful SDK response, HTTP 202, or a status string
with completion. It queries EDS until the requested state is observed or its budget
expires. Stop-only now polls after requesting Stop rather than ending at acceptance.
Combined mode rechecks **all** configured targets on every poll, so the final evidence
comes from one DescribeDesktops response rather than mixing different polls.

- Stop-only: the configured primary desktop must be observed as `Stopped`.
- Stop/Unbind: every configured target must be `Stopped`, with an explicitly observed
  empty user list and a known management-flags list without `ASSIGNING`.
- Missing/duplicate targets in the response, omitted assignment/flag fields, errors,
  timeouts, running/stopping state or incomplete user removal cannot confirm success.
  Omitted assignment fields are treated as unknown, not as empty. Verify actual SDK
  response shapes during the later approved cloud Dry Run/acceptance work.
- A request returning an error may still have acted; only a subsequent observed desired
  state can confirm completion. Each Stop/Unbind is attempted at most once per target
  per worker attempt, with the existing stage-4 duplicate/concurrency limits.
- Already-stopped/unassigned targets produce a verified final report too. No mutation
  is necessary to confirm the current state. This fixes the previous suppressed report.

Success additionally requires a committed observation journal ending in
`verification_complete`. The persistence layer rechecks the journal-derived evidence
before storing `succeeded`, and the renderer checks evidence before displaying a green
confirmation. Confirmation describes EDS state at the recorded observation time; it
cannot guarantee that no other actor changes the desktops later.

## Complete result record

`event_steps` is an append-only runtime journal linked by receipt and attempt IDs.
It records processing policy, describe requests, each target observation, mutation
intent **before** the SDK call, the returned request ID or sanitized exception type,
and final verification. If intent journaling fails, that mutation is not submitted.
No credentials, bot token, raw SDK exception text or raw HTTP error body are stored.

`camera_events.outcome` includes result/reason, verified flag, policy, event/attempt IDs,
receipt/start/deadline/finish times, elapsed receipt-to-finish/processing seconds,
initial and latest durable observations, action summaries and evidence-step count.
Observations include state, assignment users, management flags, display name and UTC
observation time. Unbind intent also records the users observed immediately before
the request. The journal preserves intermediate polls and partial evidence even when
an exception, deadline or worker crash prevents completion.

The database timestamp/order provides durable audit context; raw IFTTT Date remains
opaque. Names/user assignments are private data: keep database access restricted.
No retention/deletion policy for this metadata is introduced here; 90-day video clip
retention remains a separate workstream.

## Transactional report queue

EDS processing no longer sends Telegram progress/final messages directly. The worker
commits its result, shared batch outcomes and notification jobs in one transaction.
If that commit fails, **no success message is available to the sender**. The next worker
recovers the event as uncertain and prepares a warning from the last durable evidence.

Reports are queued for the group, Owner and IT. Equal configured chat IDs share one
job with combined role labels. The destination and message are snapshotted at enqueue;
later environment changes cannot silently redirect an existing job. Credentials remain
in the runtime environment. Repeated v2 deliveries and coalesced followers do not create
extra final reports; the report identifies the operation and number of covered events.

Reports include correlation IDs, timestamps, result, per-target observed state and
assignment summary, and whether manual review is needed. Dry Run explicitly says that
live EDS state was not verified. Expired events, policy drift, interrupted attempts and
identity conflicts receive warning reports. A difference between observed user lists
is described as users now absent, not proof that this invocation caused their removal.
Long names/lists are summarized in bounded plain text; full evidence stays in PostgreSQL.

The worker handler wakes subsequent EDS work first, releases EDS ownership, then drains
at most three notification jobs using a separate session lock. An idle/busy worker
invocation can also drain existing jobs. The recovery timer therefore remains required
for lost wakes, pending reports and scheduled retries. No public notifier endpoint or
third cloud function is required by this candidate.

## Delivery is a separate result

| Notification state | Meaning and next step |
|---|---|
| `pending` | Waiting for first attempt or a scheduled retry |
| `sending` | Attempt durably claimed; acknowledgement not committed yet |
| `accepted` | Telegram returned `ok: true` and a numeric `message_id`; not proof a person read it |
| `failed` | Explicit permanent rejection, or retry allowance exhausted |
| `uncertain` | Timeout, malformed response, interrupted sender or lost acknowledgement; may have arrived |
| `not_configured` | Missing snapshotted destination or runtime bot token |

`notification_attempts` preserves every attempt's start/finish and sanitized result.
Each recipient is independent: one failure does not erase successful acknowledgements
for other recipients, and notification errors never cause another EDS execution.

Explicit Telegram negative replies with code 429 or 5xx are retried at most three times
in total, with `retry_after` bounded to 1–3600 seconds (30 seconds if absent/invalid).
Other explicit rejections are terminal. Ambiguous sends are **not automatically retried**:
Telegram might have accepted them before the connection or final DB write failed.
Manual review must check Telegram before authorizing any resend. Missing configuration
also requires review/requeue after fixing configuration; there is no automatic redirect
or retry of a terminal job. No manual resend UI is added in this stage.

The transport follows the documented [Telegram Bot API response and sendMessage semantics](https://core.telegram.org/bots/api#sendmessage)
and [retry parameters](https://core.telegram.org/bots/api#responseparameters). This is
not exactly-once delivery, a user read receipt, or a guarantee of all-recipient delivery.
Group reports do not falsely claim that Owner/IT read their messages; inspect the per-job
delivery records for acknowledgements.

## Future deployment and operator inspection

Not performed now. Pause intake, dispatcher, recovery timer and workers before a future
authorized migration. Apply `003_results_and_notifications.sql` after 001 and 002 using
the migration identity. It preserves historical results and defaults their report marker
to false, so deployment does not broadcast old events. Do not rerun this migration twice.

Runtime worker permissions now include INSERT/SELECT on `event_steps` and its identity
sequence; SELECT/INSERT/UPDATE on `event_notifications` and `notification_attempts`;
and access to `camera_events.report_pending`. Intake needs INSERT of `report_pending`
for identity-conflict receipts. Runtime roles still require no DELETE/DDL. Package all
`function/*.py` modules; handlers remain `index.handler` and `worker.handler`.

Keep Telegram setup disabled, action flags false and correct destinations configured
before the later authorized Dry Run. Treat database outages, oldest pending report age,
`failed`, `uncertain`, and `not_configured` jobs as monitoring conditions. Notification
delivery may extend past the EDS deadline due to retries, queueing or outages; the
180-second camera-to-confirmation objective still needs real measured acceptance.

Read-only inspection examples for a later authorized database session:

```sql
SELECT event_id, status, attempt_id, started_at, finished_at, outcome
FROM camera_events ORDER BY received_at DESC LIMIT 20;

SELECT event_id, recipient, status, attempts, result, next_attempt_at
FROM event_notifications ORDER BY created_at DESC LIMIT 60;

SELECT event_id, attempt_id, occurred_at, kind, target_id, detail
FROM event_steps ORDER BY step_id DESC LIMIT 100;
```

Follow `duplicate_of` / `coalesced_into` for the canonical operation, as documented in
stage 4. Preserve these tables when rolling back; disable sender/worker first and review
pending or uncertain actions/deliveries. Do not restore old direct-notification code
while outbox senders can still run.

## Local tests

Run `python tests/run_local_queue_tests.py`. The runner uses an isolated PostgreSQL
container with no network/ports and temporary storage, then removes it. EDS/FC clients
and Telegram HTTP transport are mocked or disabled. Verification-loop tests use virtual
time. Covered cases include accepted-but-not-stopped, actual follow-up confirmation,
same-poll combined verification, unknown fields/ASSIGNING, partial evidence, journaling
failure before mutation, atomic result/outbox writes, missing configuration, partial
recipient failure, bounded retries, lost post-send acknowledgement, concurrent senders,
deduplicated destination addresses and data-preserving migration without historical spam.

Local tests do not establish real FC permissions, SDK field semantics, Telegram reachability,
current desktop state, or end-to-end timing. All live tests remain pending authorization.
