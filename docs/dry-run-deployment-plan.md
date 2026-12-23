# Stage 6: Dry Run deployment and direct IFTTT acceptance plan

Historical stage record: deployment and execution statements below describe this stage at the time it was written. See [current Stop-only results and safe final state](stop-only-preflight-20261223.md). The owner retained IFTTT's separate Telegram trigger notification; only the Function report establishes EDS outcome.

**Plan only. No deployment, cloud migration, applet edit, camera activation, Telegram
message or EDS invocation has been performed in this stage.** Execution requires a
later instruction authorizing the concrete scope below. No runtime code changes are
part of this document.

## Scope and starting evidence

Target path: **Aqara → IFTTT → new FC intake → PostgreSQL → new FC worker → Telegram**.
n8n and IFTTT's separate Telegram action must not participate in the tested path.

The repo contains stages 1–5, migrations 001–003 and an existing record of 88 passing
local tests. Those tests were not rerun for this planning-only change. The working
tree contains uncommitted implementation files; deploying the old Git HEAD would omit
them. Freeze and review an exact artifact before any future deployment.

The recorded cloud baseline has a Python 3.10 pilot in Singapore with action flags
enabled; the owner had disabled Aqara to conserve credits. These are historical notes,
not fresh cloud verification. Refresh them read-only before executing this plan.
Preserve the private stage-1 export; never deploy its live flags blindly.

In the current code, Dry Run returns before creating the EDS SDK client. Therefore
this stage must make **zero EDS calls, including DescribeDesktops**. It verifies the
delivery/queue/report path, not actual desktop state or real Stop/Unbind behavior.

## 1. Preflight and exact release definition — P0

Before creating resources, record privately:

- Account, Singapore region, selected database/private endpoint/VPC, TLS CA and approved
  resource cost limit. Prefer a dedicated database on an approved existing PostgreSQL
  service if available; otherwise select/approve an RDS configuration before provisioning.
  Do not silently reuse another project's schema or the disposable test database.
- New function names, proposed aliases `dry-run`, CPU/memory settings available in the
  account, current trigger/role settings, and the authenticated public intake URL.
- Exact reviewed Group/Owner/IT destinations and who will observe test results.
  Future execution includes real **Dry Run Telegram messages** to these destinations,
  although it includes no EDS operations. No discovery/setup broadcast is required.
- Fresh private snapshots of the IFTTT applet (all actions/body/headers), n8n workflow
  state, old FC trigger/version/role, and any in-flight or queued old invocations.
  Tokens and destination IDs stay outside Git and screenshots shared publicly.

Freeze the source including all currently untracked implementation files. Record source
revision or immutable source archive, artifact checksum, dependency resolution, migration
checksums and configuration manifest. A Git commit alone is insufficient if changes are
still outside it. No secrets or old backup export belong in the deployment ZIP.

Before release, rerun the local suite, dependency check and diff check. Build dependencies
for Linux **Python 3.10 and the actual FC architecture**, not from the host Python 3.14
venv. Confirm imports of every runtime module, psycopg binary and Alibaba SDKs in a
matching environment without credentials/network invocations. Package all `function/*.py`
at ZIP root and the installed dependencies. Keep migrations separate.

Stop here if packaging/runtime compatibility, cost, destinations or effective permission
boundaries are unresolved. The current plan does not assume those facts have been checked.

## 2. Isolated database and permissions — P0

Provision a persistent private PostgreSQL database for this candidate, with TLS
`sslmode=verify-full`, trusted CA, backups, synchronous commit and READ COMMITTED.
Use separate migration, intake and worker DB identities; runtime roles have no DDL/DELETE.
Apply 001, then 002, then 003 once to an empty database. For an existing candidate DB,
inspect its actual schema/migration record and apply only missing migrations.

| DB identity | Required runtime access |
|---|---|
| Intake | Schema usage; INSERT/SELECT on `camera_events`, including identity/conflict/receipt fields |
| Worker | Schema usage; SELECT/UPDATE `camera_events`; INSERT/SELECT `event_steps` and identity-sequence permissions; SELECT/INSERT/UPDATE notification tables |
| Migration | Schema creation/change, used separately and not injected into functions |

Verify permissions against actual queries under each role, using only the isolated
database. Keep dedicated connections/session pooling: transaction pooling cannot preserve
the advisory locks. Cap FC instance counts to fit database capacity.

Bind both functions to the approved private network; verify private DB reachability,
DNS/CA and database whitelist/security-group rules. Separately provide outbound HTTPS
for FC Async dispatch and Telegram. A VPC attachment alone is not evidence that both
paths work. Alibaba documents [RDS private connectivity](https://www.alibabacloud.com/help/en/functioncompute/how-does-function-compute-access-rds-1)
and [internet access from a VPC](https://www.alibabacloud.com/help/en/functioncompute/how-do-functions-in-a-vpc-access-the-internet-1).

## 3. Create two new Dry Run functions — P0

Do not overwrite the old pilot function or reuse its HTTP trigger/token.

| Setting | Intake candidate | Worker candidate |
|---|---|---|
| Handler | `index.handler` | `worker.handler` |
| Region/runtime | Singapore / Python 3.10 | Same |
| Timeout proposal | 15 seconds; measure response latency | 150 seconds, as prior worker budget |
| Initial scaling proposal | Per-instance concurrency 1, maximum 2 instances | Per-instance concurrency 1, maximum 2 instances |
| Trigger | HTTPS POST with Opaque Bearer authentication | No public HTTP trigger; private Async calls and recovery timer |
| DB | Intake-role secret DSN | Worker-role secret DSN, same database |
| `EDS_STOP_ENABLED` | `false` | `false` |
| `EDS_UNBIND_ENABLED` | `false` | `false` |
| `GOGOL_TELEGRAM_SETUP_ENABLED` | `false` | `false` |
| Target IDs | Same reviewed private values in both, no live target query | Identical snapshot values |
| Telegram configuration | Not needed; setup disabled | Reviewed token and destinations |
| Worker dispatch | Candidate worker name + `dry-run` qualifier | Same name/qualifier for backlog wake |

Use separate new execution roles with no EDS permissions; explicitly deny `ecd:*` for
these Dry Run roles as an additional boundary. Do not attach the pilot's EDS role.
Permit only required logging/network access and the candidate worker invocation path.
Keep temporary credential injection compatible with `context.credentials`, which dispatch
uses. Do not inject personal long-lived Alibaba keys.

**Invocation-policy prerequisite:** verify the effective FC v3 function/alias restriction
in this account before attaching it. The [InvokeFunction API reference](https://www.alibabacloud.com/help/en/functioncompute/api-fc-2023-03-30-invokefunction)
currently lists `fc:InvokeFunction` with an all-resource entry, while previous design
notes assume a worker-scoped grant. Do not silently replace that assumption with an
account-wide invoke grant that can reach the old live-action function. Resolve the
supported boundary or isolate the candidate before proceeding; no EDS invocation is
needed to validate the policy definition.

Create/configure worker first with the intended alias name in its environment, publish
a reviewed version and point `dry-run` to it. Then publish intake and bind its HTTP
trigger to its own `dry-run` alias. Use one version per alias, no canary weighting and
no LATEST traffic. Published [versions capture code and configuration](https://www.alibabacloud.com/help/en/functioncompute/manage-versions);
editing LATEST later does not change the active snapshot. Record both version numbers,
roles, environment flags and alias mappings after publishing.

Generate a distinct trigger token, keep HTTPS only, POST only and CORS disabled.
The application does not authenticate the HTTP wrapper itself; the
[FC Bearer trigger](https://www.alibabacloud.com/help/en/functioncompute/enable-bearer-authentication-for-an-http-trigger)
is the authentication boundary. Do not make IFTTT invoke intake asynchronously: its
synchronous `202 accepted` must mean the application committed a receipt, not merely
that FC accepted an invocation.

Create a recovery [timer](https://www.alibabacloud.com/help/en/functioncompute/time-triggers)
on the same worker alias, initially disabled, with a proposed one-minute interval.
Record platform Async retry/maximum-age settings rather than relying on defaults;
the database is authoritative and expired events must not become new actions.
Enable SLS for both functions. Verify that logs do not expose authorization headers,
DSNs, bot tokens or complete secret-bearing configuration.

## 4. Synthetic cloud smoke tests with Aqara still off — P1

All actions in this section are **future tests**, not commands executed now. Recheck
both published versions' false flags and no-EDS roles before the first invocation.
Use an isolated run manifest to map cases to receipt IDs and UTC times. Synthetic v1
cases can use a unique printable `reported_at` value, such as `stage6-smoke-<UTC>`;
do not add an unsupported `test` field or treat Date as a stable event ID.

| Case | Expected observation / pass criterion |
|---|---|
| Missing and wrong Bearer token | Platform rejects before handler; no new event, worker work or Telegram job |
| Non-POST request | Rejected by trigger or handler; no persistence or report. Do not require one exact gateway status across configurations |
| Invalid body and literal unresolved `{{Date}}` | Valid auth reaches schema validation, HTTP 400; no queued work or Telegram message |
| One valid v1 payload | HTTP 202 with receipt ID; committed row visible; prompt Async wake; root ends `dry_run`, `verified=false`; report clearly says live EDS state was not verified |
| Report chain | A job per distinct Group/Owner/IT chat; each reaches `accepted` with message_id; verify visible group/owner text where accessible. API acceptance is not proof of human reading |
| Lost wake / recovery | With source off, publish a temporary intake-only Dry Run version with `EVENT_WORKER_FUNCTION` empty; keep policy flags/targets unchanged. Enable timer, submit one synthetic event, restore reviewed intake alias. Receipt must survive and timer process it before its 180-second deadline |

For the wake-recovery case, snapshot/recheck the original alias and restore it even if
the test fails. Leave the worker version/policy unchanged so the test does not create
`action_policy_changed`. Do not simulate failure by stopping a shared DB or invoking EDS.

Record HTTP time, DB received/started/finished times and notification attempt times.
Use a provisional intake response target of **under 5 seconds** for both cold and warm
samples, and flag any timeouts. This is a test target, not an asserted IFTTT timeout.
The deployed 15-second timeout is only a ceiling; it does not establish client tolerance.
Recovery and total report time must be measured, not inferred from the timer interval.

Optional separate fault drill, only if needed: a temporary intake version with an
intentionally invalid isolated DB credential should fail before writing and return 503,
with no worker wake. Restore the prior version afterward. A generic timeout around a
commit can be ambiguous; never assume every 503 means no receipt exists. Do not rely on
an undocumented automatic IFTTT retry policy.

## 5. Switch the single IFTTT path while the source remains off — P0

1. Confirm Aqara automation is still disabled and disconnect the applet while editing.
2. Preserve the old applet/workflow/trigger configuration privately. Deactivate the old
   n8n workflow and disable the old FC HTTP trigger after confirming no old invocation is
   active/queued. If old asynchronous work cannot be ruled out, do not activate the source;
   disabling a trigger does not cancel already-running work.
3. Keep only the direct webhook action for this test. Remove/skip the applet's separate
   Telegram action using the saved configuration for reversibility. Do not create a second
   enabled applet subscribed to the same signal. Do not delete n8n data or change plans.
4. Change URL, authentication and body together:

| IFTTT field | Candidate value |
|---|---|
| URL | New authenticated intake HTTPS URL, verified against the `dry-run` alias |
| Method | `POST` |
| Content Type | `application/json` |
| Additional Headers | `Authorization: Bearer <private-new-trigger-token>` |
| Body | Exact v1 template below, using the actual Date ingredient |
| Old header | Remove `X-Webhook-Key`; it belonged to n8n |
| AI Action assist | Keep off; no generated payload transformations |

```json
{"schema_version":1,"source":"aqara_ifttt","camera":"Gogol","event_type":"unknown_face_detected","reported_at":"{{Date}}"}
```

IFTTT documents [one header per line and the request action fields](https://ifttt.com/maker_webhooks/actions/make_web_request).
The URL must be publicly reachable; the worker and database stay private. The API's
optional v2 source ID is not part of this test because a stable upstream ID has not been
established. Preserve the owner's already-verified Aqara unknown-face mapping; do not
rebind it to generic motion merely because the IFTTT trigger label says motion.

5. Inspect the saved/active applet, not just unsaved editor fields. Recheck no old n8n URL,
   no independent Telegram action, correct body/Date ingredient and correct new URL.
   Redact secrets in evidence. Connect the applet; keep Aqara off until the next step.

## 6. Two controlled real-source events, EDS still entirely disabled — P1

After the synthetic gates pass, enable the recovery timer and temporarily enable the
existing Aqara automation for a supervised window. Generate **one** controlled unknown-face
event, then stop further stimulus and wait for its final Dry Run report. Generate a second
event only after the first passes; space them apart so each can be traced independently.
Then disable Aqara again immediately. This is a camera/webhook test, not an EDS test.

For each event, record independent UTC observation time, IFTTT activity, raw substituted
Date in the stored payload, canonical receipt/attempt ID, FC version, database result
and Telegram message IDs. Check the exact received JSON for escaping, locale and Date
substitution; a successful synthetic body did not establish IFTTT's real formatting.
Use the isolated time window/source/camera to correlate actual Date values; do not invent
an upstream identity. If one stimulus produces multiple deliveries, preserve all receipts,
explain batching/duplicates and investigate before claiming a one-to-one mapping.

Verify that n8n has no new execution in this window and no IFTTT Telegram action ran.
The final report must originate from the new FC worker. An IFTTT action marked successful,
an FC platform Success row, or the intake's HTTP 202 is insufficient by itself.

Nominal budget: two real Aqara/IFTTT runs plus one valid synthetic smoke event and one
lost-wake event; up to 12 logical final Telegram messages for three distinct destinations.
Negative validation cases should create no messages. Retries can add API attempts; stop
and inspect unexpected traffic rather than repeatedly triggering the camera. No load/burst
test, real EDS call, clip download or OSS test is included.

## 7. Final acceptance, stop conditions and rollback — P0

Stage 6 passes only when:

- All planned valid cases have durable, correlated receipts and terminal `dry_run`
  operations (or correctly linked coalesced receipts), with `verified=false`.
- Journal evidence contains no `describe_requested`, `observation`, `action_intent`,
  `action_result` or successful verification step for these Dry Run cases. Inspect role
  policies and available audit evidence as well; absence of an application log alone is
  not proof of no cloud call. Do not query EDS merely to check the test was harmless.
- Every intended distinct Telegram destination has an `accepted` job/message ID and
  the expected Dry Run text. A failed/uncertain/not-configured destination is not a full
  pass; preserve its state and investigate without automatically resending ambiguity.
- The real path bypasses n8n and IFTTT messaging, actual Date substitution is accepted,
  intake timing meets the provisional target, and both normal/recovery paths are measured.
- No unexpected pending/processing/report backlog remains, all alias/flag/role mappings
  are recorded, and run evidence is saved privately without credentials.

Stop immediately for any enabled action flag, unexpected alias/role/target policy,
EDS-related attempt, green EDS-success message in Dry Run, missing receipt, wrong recipient,
unexplained duplicate message, undrained queue or latency beyond the 180-second objective.
Dry Run timing cannot certify the real EDS completion SLA: EDS processing is skipped,
and IFTTT Date alone is not a trusted camera timestamp.

Rollback / safe pause order:

1. Disable Aqara and disconnect the candidate applet to stop new events.
2. Disable the new intake HTTP trigger and recovery timer; block new candidate worker
   dispatch if needed. Inspect active/queued invocations and let already-running bounded
   Dry Run work stop, or explicitly cancel it using supported controls. Trigger disable
   alone does not cancel in-flight work or queued platform retries.
3. Preserve database rows, journal, outbox/attempts, logs, artifact, aliases and snapshots.
   Treat interrupted notification sends as uncertain, not undelivered.
4. Keep the old n8n workflow and old live-action trigger disabled. Do not automatically
   restore the old route or stage-1 export with true flags. Fix the candidate or roll back
   only to a reviewed Dry Run snapshot after workers/senders are quiescent. Do not roll
   schemas back destructively or delete evidence.

Even on success, leave Aqara/app integration paused after the test window. Drain expected
reports first, then disable the candidate intake/timer unless continued operation is
separately requested. Retain configuration and evidence for the next stage. Record ongoing
database/resource cost and the approved retain/stop plan; pausing triggers does not stop
all provisioned-resource charges.

## Deliverable of a future execution

A private run manifest: source/artifact checksums; migration versions; role/configuration
and alias snapshots; case outcomes and timing; receipt/canonical/attempt/message IDs;
redacted IFTTT evidence; old-path isolation evidence; remaining issues; final paused states.
Record actual measurements as new entries in `docs/test-results.md`, distinguishing local,
synthetic cloud and real-camera Dry Run evidence. Do not mark this plan itself as executed.

Real EDS state verification/Stop/Unbind acceptance, automatic clip archiving and 90-day
clip retention remain outside stage 6 and require their own later scope.
