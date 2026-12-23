# Frankfurt dry-run deployment — 2026-12-23

Historical deployment snapshot at 16:53 UTC. Later trigger setup and live Stop-only results are recorded in [the current results](stop-only-preflight-20261223.md). Statements below describe this earlier deployment only.

Status: **both functions deployed; both private PostgreSQL TLS connection tests passed**.
Evidence captured at 16:53 UTC: [sanitized API results](evidence/frankfurt-dry-run-20261223.json).

## Deployed configuration

| Function | Handler | Version / alias | DB role | Timeout |
| --- | --- | --- | --- | --- |
| `gogol-event-intake-dry-run` | `index.handler` | `1` / `dry-run` | `camsec_intake` | 15 seconds |
| `gogol-event-worker-dry-run` | `worker.handler` | `1` / `dry-run` | `camsec_worker` | 150 seconds |

Both functions are in `eu-central-1`, use Python 3.10, 0.35 vCPU, 512 MB RAM and function-level `reservedConcurrency=2`. Creation requested `instanceConcurrency=1`; the API omits that field in responses, so the evidence preserves it as null rather than asserting independent verification of that setting. Built-in runtimes process one request per instance according to the [instance lifecycle documentation](https://www.alibabacloud.com/help/en/functioncompute/function-instance-lifecycle).

Both use VPC `REDACTED_VPC`, vSwitch `REDACTED_VSWITCH`, and dedicated FC security group `REDACTED_FC_SECURITY_GROUP`. PostgreSQL is reached at private `PRIVATE_DATABASE_HOST:5433/camsecevent` with `sslmode=verify-full` and the packaged public CA. Runtime credentials remain outside Git and the code ZIP.

All three flags were verified false on the published aliases: `EDS_STOP_ENABLED`, `EDS_UNBIND_ENABLED`, `GOGOL_TELEGRAM_SETUP_ENABLED`. Both trigger lists are empty. No public HTTP trigger or recovery timer was created.

The dedicated `CamSecEventDryRunRole` has an explicit deny for `ecd:*`, and its worker invocation allow is limited to this Frankfurt worker and its qualifiers. A new log project `camsecevent-dryrun-REDACTED_ACCOUNT-euc1`, logstore `function-logs` (30-day retention), and `CamSecEventDryRunLogs` policy were created. The log policy grants only `log:PostLogStoreLogs` on that logstore. No previous role or application was modified.

## Verification performed

1. Each function was initially deployed with `database_preflight.handler`, which accepts only the exact diagnostic event, requires all action/setup flags false, and runs a read-only database transaction. Both returned `database_preflight_ok`, database `camsecevent`, TLS 1.3, and zero camera events.
2. Intake role: SELECT/INSERT allowed, UPDATE/DELETE/schema CREATE denied. Worker role: SELECT/UPDATE allowed, INSERT/DELETE/schema CREATE denied on the checked event table/schema.
3. Application handlers were restored before publishing version `1`. Both `dry-run` aliases were read back and verified, including role, dry-run flags, dedicated security group, empty trigger lists, and function-level concurrency limit.
4. The published worker was invoked once with `{"kind":"drain"}` against the empty queue and returned `{"status":"idle"}`. No EDS call or Telegram message was made.
5. A read-only Docker status check showed the original app, Caddy and database still up for three months; dedicated CamSecEvent PostgreSQL remained healthy. No changes were made to the old application/database.

The package SHA-256 is `f4596afff5085aecd3c886e0757c7614ee032686da1097c4628aae7a821f9170`; both deployed functions report code checksum `11188110064335862089`. Before deployment, 94 offline tests passed using disposable PostgreSQL with no network access, and dependency imports passed on Python 3.10.12 / glibc 2.28. Application code was not changed during this deployment continuation; deployment-helper compilation and `git diff --check` passed.

## Deployment process and remaining scope

The earlier failed console attempt left no Frankfurt functions. After connectivity recovered, the official Cloud Shell upload workflow accepted two parts of the private deployment bundle and their assembled ZIP checksum matched. A dedicated CLI profile using only the current Cloud Shell session's temporary STS credentials resolved the CLI's `region can't be empty` error. Deployment used `scripts/deploy_frankfurt_dry_run.py` with explicit stages. It is a one-time staged helper, not an idempotent infrastructure reconciler; inspect existing resources before rerunning creation stages. Its private inputs and response files must never be printed or committed.

After exporting sanitized evidence, 75 temporary deployment files, including private environments and split input bundles, were removed from Cloud Shell, along with the temporary CLI profile. Local private deployment inputs remain in the user's protected CamSecEvent deployment directory for recovery.

Still pending under a separate authorized test:

- Public intake HTTP trigger and direct IFTTT routing; Aqara remains disabled and IFTTT/n8n were not changed.
- End-to-end dry-run event ingestion, worker wake using the function execution role, durable result and Telegram delivery. The empty-worker invocation used the deployment session, so it does **not** prove intake-to-worker RAM permission. The earlier RAM visual ARN warning remains to be resolved by that effective invocation test; do not broaden to account-wide invocation.
- Recovery timer activation, automated/off-host database backups and certificate renewal before live use.
- Any live EDS validation or action remains out of scope; none was executed.

Scoped FC permission reference: https://www.alibabacloud.com/help/en/functioncompute/policies-and-sample-policies

The public deployment helper now requires `~/camsec-deploy/deployment.private.json` containing nonempty strings `account_id`, `log_project`, `database_host`, `vpc_id`, `vswitch_id`, and `security_group_id`. Supply reviewed private values; no public example contains live identifiers. The helper remains a one-time initial deployment tool: its probe expects an empty database and its initial verification expects no triggers. Do not rerun it against the populated deployment.
