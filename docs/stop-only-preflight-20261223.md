# Stop-only preflight and results — 2026-12-23 UTC

Status: **both authorized Stop-only trials passed; temporary permission detached and Dry Run restored**. [Redacted evidence](evidence/stop-only-20261223.json).

## Scope and preparation

The owner approved two unused test desktops, power cycling, and the temporary Stop/Describe permission with `Resource: "*"`. Aqara remained off per owner instruction; camera state was not independently inspected. IFTTT was disconnected and the recovery timer disabled for the live window. No Bind/Unbind API was called. The previous application/database was not accessed or modified.

Before cloud changes, fresh Function source/configuration/alias/trigger/role snapshots were downloaded and verified locally. The private archive SHA-256 is `aae57a848457e912647f10a97a5572be00c7705405a385a3ba9c93745be963db`. Both original packages have SHA-256 `f4596afff5085aecd3c886e0757c7614ee032686da1097c4628aae7a821f9170`.

A fresh dump of only CamSecEvent PostgreSQL was saved locally and restored successfully into a disposable PostgreSQL 17 container: five events, twelve notifications and four journal entries. The container used `--network none`, no published ports and tmpfs data, and was removed after validation. This checks schema/data recovery, not recreation of server roles or credentials.

Both desktops initially were Stopped and Disconnected with no assignment transition. The operator started each approved desktop separately, verified Running, then sent one unique v2 event through authenticated HTTPS intake. The worker never received Start permission. Each trial used matching immutable intake/worker policy versions and its own alias. Before switching targets, the first event and all its reports had finished; ingress and timer stayed disabled and old queued work was not reused.

## Observed results

| Trial | Intake / worker versions | Attempts / Stop calls | Receipt to verified completion | Final state | Telegram |
|---|---|---|---|---|---|
| Test desktop 1 | 3 / 2 | 1 / 1 | 32.018 seconds | Stopped, users unchanged | Group, Owner, IT accepted |
| Test desktop 2 | 4 / 3 | 1 / 1 | 26.647 seconds | Stopped, users unchanged | Group, Owner, IT accepted |

Both returned durable HTTP 202 receipts. The journal recorded one Stop intent/result per target and final DescribeDesktops observations before marking success. Report acceptance is Telegram API acceptance, not proof that a person read the message. These timings start at server receipt, not camera detection. This was a manual direct-webhook trial, not a live camera-to-EDS test.

An operator helper initially expected the bearer token list to contain strings; the console API returned token objects. That first submission attempt stopped before creating a send intent or making an HTTP request. The helper parser was corrected; no Function source or credential was changed and no duplicate test event was submitted.

## Permission removal and rollback

The separate temporary worker role allowed Describe/Stop with the owner-accepted wildcard, explicitly denied entitlement changes, Start and Delete, and had only project-scoped logging/invocation permissions otherwise. Intake retained its EDS-denied role. The shared Dry Run role's `ecd:*` deny was unchanged.

After both events/reports drained, the HTTP trigger returned to `dry-run`, the temporary policy was detached, and a fresh ListPoliciesForRole returned an empty list. Both latest Function configurations and original roles were restored with code checksums unchanged. Both `dry-run` aliases remain version 1; the trial aliases were redirected to version 1 without weighted routing. The recovery timer was restored on `dry-run`. The temporary role and unattached policy definition remain as audit artifacts; no permission remains attached to that role. Published trial versions retain their history but their temporary role has no policies.

Both desktops were independently observed Stopped with original users unchanged, restoring their initial power states. IFTTT remains disconnected; its Telegram action remains intact. Aqara was not enabled.

Raw receipts, request IDs, policies, configurations and database evidence are retained locally outside Git. The final cloud-results archive was downloaded and verified with SHA-256 `3a1f66320f9026a71bab9f3c3efc72fd2ef33dfddddcab69064f2ed841ea3cad`.

## Post-rollback observation and publication checks

Restoration completed at 20:54:00 UTC. Read-only queue samples through 20:59:25 UTC covered 325.833 seconds afterward: seven archived events remained unchanged, with zero event/report backlog and no additional processing attempts. A fresh cloud read at 20:58:46 confirmed zero attached temporary-role policies, original Function environments/roles, Dry Run trigger qualifiers, and both desktops Stopped with original users. IFTTT still showed Connect (disconnected). This is sampled state/journal evidence, not continuous platform-wide audit-log coverage.

All 94 local unit/integration tests passed, dependency consistency and compilation passed, and the staged diff passed whitespace checks. Public infrastructure identifiers/endpoints were redacted and known live secret values had no matches in publishable files. Private source originals and full cloud backups are retained outside Git.

## Remaining scope

Live camera-to-EDS testing requires a new controlled window. Unbind remains blocked pending the API state-ordering review. A general dynamic target list, automatic clip handling, scheduled off-host backups and certificate renewal remain follow-on work; this result does not declare production readiness. See the [live test plan](live-eds-test-plan.md).
