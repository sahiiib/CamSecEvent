# Security and operations readiness — local stage 3

Implemented and tested locally; **not deployed or production-certified**. This stage made no Alibaba, EDS, IFTTT or Aqara calls and did not access the previous application's database. Existing cloud settings were not re-audited. All deployment examples below are instructions for a separately authorized window, not commands already executed.

## Ingress and secrets

`index.handler` now requires application-level `Authorization: Bearer <secret>` before body parsing, setup handling or database dispatch. Missing deployment secret fails closed with 503; missing/wrong/ambiguous headers return 401. Secrets must be 32–256 URL-safe characters; generate a high-entropy value in a private secret store. The decoded body limit is 16 KiB, with an outer-wrapper bound. Malformed input never reaches EDS. Proxy normalization of duplicate headers must also be checked at deployment; the application rejects duplicates visible to it.

The new `CAMSEC_WEBHOOK_TOKEN` is mandatory on intake. This change is incompatible with an old deployment lacking that environment variable or a sender without the matching Bearer header. Preserve platform authentication too, and review the actual forwarding behavior before cutover. Do not put credentials into JSON payloads, URLs, Git, screenshots, exported reports or logs. The worker does not need this secret.

For planned rotation, set a new current token and retain the old token as `CAMSEC_WEBHOOK_PREVIOUS_TOKEN` with an aware ISO timestamp in `CAMSEC_WEBHOOK_PREVIOUS_UNTIL`, no more than one hour ahead. Update the sender during that overlap, verify the new credential in an approved Dry Run window, then remove both previous fields. Expired previous tokens are refused. Release lint blocks an unfinished rotation. For a leaked credential, revoke it without an overlap. Rotate database and Telegram credentials separately; do not reuse this token. No secrets were rotated in this stage.

## Offline release checks and least privilege

Run `python scripts/check_release_security.py /private/release-snapshot.json` with the project dependencies installed. The private input contains `intake_environment`, `worker_environment`, `intake_role_policy`, `worker_role_policy`, and `reviewed_resources` (an independently reviewed list of exact permitted resource identifiers). Never commit that input. Output contains fixed issue codes, not values.

Checks require explicit false Stop, Unbind and Telegram-setup gates; separate `camsec_intake` / `camsec_worker` database roles; CamSecEvent database on port 5433; a certificate-checked host, explicit RFC1918 address, `sslmode=verify-full` and an absolute CA path. A DNS host can be paired with private `hostaddr`. Dispatch is pinned to the Frankfurt Dry Run worker and `dry-run` qualifier. This is a Dry Run release gate, not a live-release validator.

The conservative RAM lint requires an unconditional EDS deny. Its supported allow-list contains only exact reviewed Function Invoke and log-write resources. Conditions, broader actions/resources and unsupported policy constructs require manual review; do not loosen the lint merely to obtain green output. Review the union of **all** attached policies, trust policy, service roles and permission boundaries separately. This helper is not an effective-IAM simulator and cannot prove network isolation, certificate validity, role trust or absence of additional credentials. Intake must never obtain EDS mutation permission; any future worker permission requires its own scope review. An application target list does not narrow `Resource: *` at IAM level.

`database_preflight.handler` checks TLS 1.2/1.3, role/database identity, event privileges and policy read access in a read-only transaction. It rejects administrative/policy-write capabilities through role memberships, including memberships reachable via SET ROLE. It does not certify the entire database privilege graph. Before release, also review ownership, PUBLIC/default grants, all queue/notification tables, functions, schemas and role login access. Runtime roles must not own tables or belong to administrative roles. The policy publisher uses a separate administrator DSN.

Future deployment must apply migration 005 only to CamSecEvent, then grant worker SELECT/INSERT/UPDATE on `worker_heartbeat`. Keep intake without heartbeat writes. No migration or grant has been applied remotely. Verify private VPC routing and Security Group access only to this project's PostgreSQL port; never expose or alter the earlier project's PostgreSQL. Check CA trust, hostname match, certificate expiry/renewal ownership, TLS minimum, secret permissions and database connection limits in an approved preflight.

## Read-only monitoring

`operations.handler` accepts only the private invocation `{"kind":"operations_check"}`. Do not expose it through an HTTP trigger. Use a separate monitor identity and read-only DSN with SELECT on `camera_events`, `event_notifications`, `worker_heartbeat`, `target_policy_active` and `target_policy_revisions`, plus only the database/schema access required. The probe returns aggregate counts/ages, never event IDs or payloads. Its DSN can read these tables, so restrict who may use it; this is not an aggregate-only database privilege boundary. It sets a read-only transaction and makes no EDS, Telegram or worker-dispatch calls.

| Signal | Threshold / result |
|---|---|
| Oldest pending event | Warning at 30 seconds; critical at 120 seconds |
| Pending queue depth | Critical at 100 |
| Oldest processing event | Critical at 150 seconds |
| Worker heartbeat | Missing or at least 180 seconds old: critical |
| Review/expired outcomes | Any finished in the last 15 minutes: critical |
| Failed/uncertain/unconfigured notifications | Any finished in the last 15 minutes: critical |
| Due notification backlog | Warning at 60 seconds |
| Invalid policy or probe failure | Critical |

The worker writes a heartbeat after each completed run, including idle runs. A heartbeat is evidence of a completed run, not proof that every target was processed. Missing heartbeat writes are logged by error type; the monitor detects staleness. Schedule recovery and monitoring frequently enough for these thresholds in a future deployment. An `ok` probe does **not** close historical review cases: maintain an operator incident register and explicitly resolve every uncertain result. The 15-minute alert lookback is not audit retention.

No alert sender, scheduler or on-call recipient was configured here. Before production, assign a primary and backup responder, delivery destination and acknowledgement/escalation interval; test alert delivery and recovery under authorization. Agree cost and capacity limits, database connections, disk headroom, CPU/memory, queue throughput and log volume. Ensure workload limits protect the earlier application. Local tests do not establish production capacity.

## Emergency pause and rollback

Offline preview (no database connection):

```sh
python scripts/publish_target_policy.py --pause --expected-revision 12 --reason 'incident containment'
```

During an authorized incident, adding `--apply` with the separate private `CAMSEC_POLICY_ADMIN_DATABASE_URL` appends a revision with both actions disabled and the same targets. Revision comparison prevents overwriting an intervening update. Old queued snapshots fail the policy fence and require review; new receipts remain Dry Run. If the administrative response is lost, read the active revision/audit before retrying. Never automatically resume or replay old work.

A policy pause cannot undo a request already accepted by EDS. Containment must also work when PostgreSQL is unavailable:

1. Keep Aqara off and disconnect ingress; isolate dispatch/recovery routes as needed. Record queued, running and pinned async work without deleting it.
2. Revoke the dedicated live role's mutation permission independently. Account for propagation delay and already accepted operations. Do not remove the Dry Run EDS deny.
3. Restore reviewed immutable Dry Run code/configuration and every HTTP, dispatch, timer and alias destination, with no weighted live routing. Keep Stop/Unbind false. An alias change alone cannot cancel old invocations.
4. Confirm safe effective permissions/routes, account for pending live work and observe at least five quiet minutes. Any EDS readback requires authorization; never use an automatic Start, Bind or assignment restoration as production rollback.
5. Preserve uncertain evidence and record human follow-up. Do not re-enable sources until separately approved.

Local tests exercise pause publication, snapshot fencing and no EDS calls. They do not simulate RAM propagation or prove a deployed kill switch.

## Backup, restore and release evidence

`tests/run_local_queue_tests.py` uses a disposable PostgreSQL 17 container with no network, no host port and a temporary filesystem. After 149 passing tests it inserts synthetic evidence, creates a custom-format dump, restores it into a second database in that isolated container, and compares all public table rows and column definitions. It prints the dump SHA-256 and removes the container. The restore passed locally. This checks CamSecEvent data/schema recovery; `--no-owner --no-acl` deliberately excludes owner/ACL restoration, which needs a separate role/grant verification. It is not a production backup or proof of an off-host recovery path.

Before production, agree RPO/RTO, metadata retention, encrypted off-host destination, access/restore owner, schedule and failure alerts. Document encryption-key recovery, backup integrity, available space and a timed isolated restore drill with roles/grants and schema migrations verified. Back up only CamSecEvent; do not reuse or alter the previous application's backup jobs or database. Retain event/action audit under an agreed metadata policy; the 90-day clip requirement is separate. No production backup schedule, retention or encryption configuration was changed here.

Release remains blocked on approved live read-only security preflight, alert delivery/ownership, measured backup recovery and capacity/cost acceptance. Unbind ordering and all-event unattended archive acceptance remain separate unfinished production gates. Deploying this local work requires matched code, migrations, grants and authenticated sender configuration in a fresh authorized Dry Run window.
