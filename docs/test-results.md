# Test results and troubleshooting

## Stage 5 durable evidence and Telegram results — 2026-12-23

| Check | Result | Evidence and limits |
|---|---|---|
| Complete local suite | PASS | 88 methods, zero skipped: 46 unit/SDK/HTTP-mock tests and 42 real local PostgreSQL integration tests; Python 3.14 |
| EDS success gate | PASS (mocked EDS) | Stop acceptance alone cannot confirm success; Stop-only polls for Stopped; combined success uses one final read of all targets; missing fields/ASSIGNING/missing targets cannot confirm completion |
| Durable evidence | PASS | Intent recorded before mutation; journal failure blocks that mutation; partial observations survive failures; succeeded requires durable final verification evidence |
| Result/report atomicity | PASS | Result, shared outcomes and report jobs commit together; failed report enqueue rolls back completion, then recovery creates a warning |
| Telegram transport | PASS (mocked HTTP) | Acceptance requires message_id; explicit rate limits retry with bounded delay; permanent rejection, missing configuration and ambiguous responses are recorded separately |
| Recipient isolation/retry | PASS | One recipient failing does not erase others' acknowledgements; retries capped at three; notification failure never reexecutes EDS |
| Interrupted sender/concurrency | PASS | Lost acknowledgement after successful send becomes uncertain without automatic resend; independent sender lock prevents competing dispatch |
| Formatting and destinations | PASS | Plain-text reports bounded even with Unicode/long lists; equal chat IDs receive one report; queued destination snapshot remains stable |
| Migration | PASS (local) | 003 preserves existing event records and does not queue historical result messages |
| Dependency/syntax/diff | PASS | pip check, Python 3.10 grammar parsing, git diff --check |
| Cloud validation | Not run | No deployment, real EDS operation, Telegram message, FC invocation or cloud database migration |

Executed via `python tests/run_local_queue_tests.py` with the disposable network-disabled
PostgreSQL container, removed afterward. Polling tests use virtual time and mocked EDS;
Telegram HTTP tests never contact Telegram. The live Python 3.10 runtime, real SDK response
field presence, permissions, recipients and end-to-end timing remain unverified.
See [stage 5 behavior and deployment prerequisites](results-and-telegram.md).

## Stage 4 identity deduplication and concurrency — 2026-12-23

| Check | Result | Evidence and limits |
|---|---|---|
| Complete local suite | PASS | 57 methods, zero skipped: 28 unit/SDK-mock tests and 29 PostgreSQL integration tests; Python 3.14 |
| Concurrent identity retries | PASS | Eight simultaneous connections archive eight receipts with one executable canonical event; retries after completion/policy change do not reexecute |
| Conflicting identity | PASS | Changed payload under same v2 source ID is archived as needs_review and returns 409 without dispatch |
| v1 burst and mid-run arrival | PASS | Pending compatible events share one operation; arrivals during processing remain pending; competing worker returns busy |
| Isolation and recovery | PASS | Different policies not merged; interrupted batches become uncertain; root/follower completion writes roll back together on failure |
| Budget and batch bounds | PASS | Expired events excluded; maximum 100 events share a run; excess remains pending |
| State reconciliation | PASS (mocked EDS) | Combined burst plus late v1 delivery produces one Stop and one Unbind per target; later already-satisfied state adds no mutations. Stop-only checks current state before requesting shutdown |
| Migration | PASS (local) | 002 preserves stage-3 payload, status, outcome, timestamps and all existing columns |
| Dependency/syntax/diff | PASS | pip check, Python 3.10 grammar parsing of runtime modules, git diff --check |
| Cloud validation | Not run | No deploy, IFTTT/Aqara change, cloud database migration or real EDS/Telegram/FC request |

Executed via `python tests/run_local_queue_tests.py` using the isolated network-disabled
PostgreSQL container, removed afterward. Identity-based deduplication requires a genuine
stable upstream ID; the reviewed IFTTT v1 payload does not supply one. Date equality
is deliberately not used as identity. See [stage 4 semantics and remaining limits](event-concurrency.md).

## Stage 3 durable receipt and worker — 2026-12-23

| Check | Result | Evidence and limits |
|---|---|---|
| Complete local suite | PASS | 39 unittest methods, zero skipped: 23 unit/SDK-mock tests plus 16 real local PostgreSQL integration tests |
| Durable acceptance | PASS (local) | Separate connection sees committed row before HTTP response/wake; deferred commit failure rolls back and returns 503 |
| Worker dispatch/recovery | PASS (local) | Async SDK request mocked; wake failure preserves receipt; timer-style worker can pick it up; interrupted claim/final-write failure retained as needs_review |
| Concurrency and policy | PASS (local) | Separate PostgreSQL sessions enforce worker lock; changed policy cannot turn queued Dry Run into live work |
| Outcomes and budget | PASS (local) | Verified EDS mocks persisted as succeeded; accepted Stop-only is needs_review; expired queue and mid-processing deadline block action |
| Dependency/syntax checks | PASS | pip check, Python 3.10 grammar parsing of runtime modules and git diff --check |
| Isolation/cleanup | PASS | Disposable PostgreSQL 17.11, Docker network disabled, no published ports; Unix socket only. Test container removed. EDS/Telegram/FC requests mocked or disabled |
| Cloud behavior | Pending | No deployment, database provisioning, IFTTT/Aqara change, live EDS test, FC SDK invocation, or Telegram delivery |

Executed with local Python 3.14 using `python tests/run_local_queue_tests.py`.
An initial test-container startup failed because the initialization client expected its
default Unix socket; the runner now keeps that socket alongside the isolated test socket.
All 39 tests passed after the correction. This does not verify the cloud Python 3.10
runtime, infrastructure durability/backup, or the 180-second camera-to-confirmation SLA.
See [stage 3 design and prerequisites](durable-processing.md).

## Stage 2 direct-event contract — 2026-12-23

| Check | Result | Evidence and limits |
|---|---|---|
| Version-1 direct-event validation | PASS (local) | Valid events preserve Date text; missing/extra fields, wrong types/version/source/camera/event, control characters, oversized or unresolved Date text are rejected before client creation |
| Request decoding | PASS (local) | JSON and base64 UTF-8 bodies accepted; malformed wrappers, JSON/base64, duplicate JSON keys and non-POST requests rejected |
| Compatibility and EDS routing | PASS (local) | Exact legacy command and setup gate retained; direct events reach the target guard and mocked combined path |
| Full local suite | PASS | 18 unittest methods, including parameterized invalid-input cases and all eight stage-1 cases; Python 3.14, mocked clients and socket creation prohibited |
| Real IFTTT Date substitution and trigger authentication | Pending | No IFTTT change, cloud invocation, deployment or real EDS test performed. Date calendar validity, timezone and freshness are not asserted |

These are historical stage-2 results: its synchronous behavior is superseded by stage 3.
The [v1 input contract](direct-event-contract.md) remains; cross-delivery deduplication is pending.

## Stage 1 migration preparation — 2026-12-23

| Check | Result | Evidence and limits |
|---|---|---|
| Private function backup | PASS | Console export contains code, packaged dependencies, function settings and HTTP trigger configuration. ZIP CRC and SHA-256 verified; files kept outside Git with owner-only permissions. Restore has not been exercised |
| Private candidate environment | PASS (prepared only) | Same two IDs extracted from deployed code; unused expected-user variable omitted; Stop, Unbind and Telegram setup flags all false. Not applied to Alibaba |
| Target-configuration tests | PASS (local) | Eight unittest cases with mocked EDS/Telegram clients, cleared environment and blocked socket creation; run with Python 3.14. Does not verify the cloud Python 3.10 runtime |
| Sensitive-value check | PASS (local) | Repository checked for the backed-up target IDs, Telegram credential/destinations and trigger token values; none found |
| Direct webhook, restore and live EDS tests | Pending | No deployment, route change, restore or live invocation performed in stage 1 |

See the [stage 1 migration procedure](direct-webhook-migration.md) and
[`tests/test_target_configuration.py`](../tests/test_target_configuration.py).
The older pilot results below are historical evidence, not new tests of this candidate.

## Historical pilot

| Test | Result | Evidence |
|---|---|---|
| Aqara unknown-face notification | PASS | Operator received the camera event notification, including during the accommodation test |
| Real IFTTT event forwarded via n8n | PASS | A camera event reached the workflow and Function Compute during the pilot |
| Function Compute Dry Run | PASS | Camera event was received without an EDS mutation |
| Stop a designated EDS desktop | PASS | Alibaba console showed Stopped after a request from the pilot workflow |
| Camera-driven stop and unbind | PASS | Both Singapore pilot desktops were verified Stopped and unassigned. n8n execution 118 recorded success |
| Recover from a changed user assignment | PASS after repair | Execution 119 initially rejected a desktop because an earlier guard expected an exact set of users. Execution 120 retried the event after the guard was removed. The desktop shut down and its assigned user was removed. The other desktop was already stopped and unassigned |
| Telegram stage and outcome messages | PASS | Group reported the desktop outcome by display name and listed the users removed during the retry. Bot reported successful delivery to both configured direct recipients |
| Android MP4 export | PASS | Aqara Download wrote a camera MP4 to shared DCIM storage |
| Termux export detection | PASS | Operator reported `PASS. Aqara export detected.` after downloading a new clip |
| Real OSS upload | PASS | Operator reported OSS accepted the PUT and confirmed the object appeared in the private Frankfurt bucket |
| Direct IFTTT → Function Compute | Pending | The route was selected for production planning. End-to-end execution and timeout behavior remain to be tested |
| Download from notification with locked phone | Pending | Aqara exposed Download and Share and manual export worked |
| Automatic per-clip URL issuance and event correlation | Pending | The pilot used a manually issued URL and a manually downloaded clip |

## Failures investigated

- **Stop plus unbind affected the wrong kind of assignment in an early iteration.** Testing moved to the desktop-user entitlement API and verified the assigned-user list in the console.
- **A desktop with fewer users than the expected set was skipped.** The scope is now the two configured desktop IDs. Combined mode unbinds current assignments only after confirming the desktop is stopped. A partial outcome calls for manual follow-up.
- **Camera folder unavailable in Termux.** The same message covered both missing paths and permissions. Check `ls "$HOME/storage/dcim"` and the actual camera folder separately. Using a single `--folder="actual/path"` argument resolved the shell parsing issue.
- **Cloud Shell `aliyun` startup failed during extraction.** The built-in wrapper showed a gzip error and had no installed replacement binary. A verified gzip download of the official CLI run from a temporary directory succeeded. Version `3.6.8` listed the Frankfurt bucket and reported zero objects before the first upload.
- **Presigner could not find a CLI profile file.** The working Cloud Shell session supplied all three temporary values through `ALIBABA_CLOUD_ACCESS_KEY_ID`, `ALIBABA_CLOUD_ACCESS_KEY_SECRET`, and `ALIBABA_CLOUD_SECURITY_TOKEN`. The Python OSS SDK used these variables directly.
- **An initial upload URL was shared during troubleshooting.** A fresh short-lived URL for a different object key was used for the live upload test.

The account-specific deployment should be revalidated in Dry Run after migration. The source in this repository moves the lab-specific target IDs and Telegram setup selectors into deployment configuration.

## 2026-12-23 — direct HTTPS intake and synthetic backend acceptance

Five negative HTTP cases passed (missing/wrong Bearer, GET, invalid event, unresolved Date). A malformed synthetic v2 ID was also rejected with 400 before correction.

Read-only inspection from Function Compute verified the original v1 event and a new v2 event completed as `dry_run`, once each, in 4.543 and 3.954 seconds from durable receipt. Telegram acknowledged Group, Owner and IT once per canonical event (six accepted attempts). Identical v2 redelivery produced an archived `duplicate` receipt with zero processing attempts and no notifications. Warm 202 responses were 0.807, 0.874 and 0.716 seconds. The earlier cold invalid-body request took 9.095 seconds and remains above the provisional five-second target.

The temporary diagnostic handler was removed and the original worker code, handler and environment restored; published alias stayed at version 1. No EDS calls, Aqara activation or changes to the prior application/database. The owner retained IFTTT's Telegram action and kept the applet disconnected. Actual IFTTT delivery, v1 retry deduplication and recovery-timer behavior are not established by this synthetic test. Full state: [migration report](direct-ifttt-dry-run-20261223.md).

## 2026-12-23 — lost-wake recovery timer

PASS: a single synthetic v2 event remained pending with zero attempts while immediate wake and timer were disabled. Enabling the one-minute timer recovered it without a manual drain: one processing attempt, `dry_run` in 4.212144 seconds from durable receipt, three accepted Telegram reports, zero EDS actions and zero remaining backlog. HTTP 202 took 3.454 seconds. The timer is disabled after the test; original function code, handlers, environment maps and version-1 aliases were restored and verified.

The live applet unexpectedly appeared Connected and was disconnected before testing; Telegram was retained. Aqara was not changed, EDS was not invoked and the prior app/database was untouched. Legacy n8n state could not be checked because login was required. Actual IFTTT delivery remains untested. See the [recovery report](recovery-timer-dry-run-20261223.md) and its sanitized evidence for scope and restoration details.

## 2026-12-23 — connected applet, Aqara off

PASS: after unpublishing the legacy Gogol n8n workflow and refreshing cloud preflight, enabled the recovery timer and connected IFTTT. Seven read-only database samples over 304.536461 seconds showed zero new events, notifications or notification attempts, with zero backlog throughout. IFTTT remained at 43 runs and Listening for trigger notifications. Restored the original worker diagnostic replacement and verified both function configurations/aliases. Applet and timer remain enabled; Aqara remains off. No EDS calls, synthetic events or old application/database access. Real IFTTT delivery is still untested. See [connected observation](connected-monitor-20261223.md).

## 2026-12-23 — real unknown-face event, direct route

PASS for one real event: IFTTT runs increased 43 → 44; the successful direct POST and substituted Date matched event `06bab2d4-45ff-4d3a-a5a9-c4ddaa6c11ae`. Durable receipt to `dry_run` finish: 0.841124 seconds, one processing attempt. Group/Owner/IT reports accepted once each within 2.490920 seconds of receipt (message IDs 79–81). No EDS actions or live-state verification; zero final backlog. Owner confirmed creating the unknown face, disabling Aqara automation afterward and seeing a Telegram message. Original worker code/configuration restored and verified; applet and timer remain enabled. No EDS calls or previous application/database access. See [real-event report](real-ifttt-dry-run-20261223.md).

## Controlled Stop-only validation — 2026-12-23

Both approved test desktops passed sequential manual HTTPS trials: one processing attempt and one Stop call each; final Stopped observations with unchanged user assignments; all six Telegram reports accepted. Receipt-to-completion was 32.018 and 26.647 seconds. Temporary permissions were detached and both Functions returned to Dry Run. No Bind/Unbind, camera activation, or access to the previous application/database. See [evidence and rollback](stop-only-preflight-20261223.md).

Publication validation: all 94 local unit/integration tests passed with mocked external clients and disposable isolated PostgreSQL. Deployment-helper compilation and whitespace checks passed. Account/network identifiers and active endpoint values were removed from public artifacts; raw backups remain outside Git.
