# Dry Run preflight — 2026-12-23

Historical stage record: deployment and execution statements below describe this stage at the time it was written. See [current Stop-only results and safe final state](stop-only-preflight-20261223.md). The owner retained IFTTT's separate Telegram trigger notification; only the Function report establishes EDS outcome.

Status: **blocked before cloud deployment**. Neither candidate function has been
created or invoked. Aqara, IFTTT, n8n and the existing FC pilot were not modified.
No EDS API or Telegram delivery test was executed.

## Verified locally

- The isolated local suite passed: 88 tests, including PostgreSQL integration tests.
- `git diff --check` passed.
- The working tree, including untracked implementation files, was archived outside
  Git under the private CamSecEvent releases directory. Git HEAD alone is not the
  release source.
- A Linux x86_64 Python 3.10 package was prepared. The initial Bookworm build failed
  the Debian 10 import check because its cryptography wheel required newer glibc.
  Reinstalling the same native dependency versions using Debian 10-compatible wheels
  fixed this; no application code or requirement version was changed.
- All application modules, both Alibaba clients, psycopg and cryptography imported
  successfully with network disabled on Python 3.10.12 / Debian 10 / glibc 2.28.
  `pip check` passed in that environment. No handler was invoked. This matches the
  OS/architecture family in the official [FC runtime table](https://www.alibabacloud.com/help/en/functioncompute/python3/),
  but is not a cloud execution test or proof of FC connectivity.

## Read-only cloud findings

- Singapore FC inventory contains the existing pilot and monthly-report function;
  no new intake/worker candidates exist. Both existing rows show zero invocations
  over the last 24 hours; this does not certify absence of queued work.
- Singapore RDS inventory, after reload, reports zero instances.
- The RDS configuration form reports: “The SLR does not exist. You need to create
  an SLR first.” No role, database, purchase or terms acceptance was submitted.
- A preliminary PostgreSQL 17 HA configuration (2 CPU, 4 GB, pay-as-you-go) shows
  a reference instance price of USD 0.263/hour. This is not a final quote or an
  approved purchase; storage and other charges are additional. The form's final
  price remains unavailable. A lower-cost configuration should be evaluated
  before selecting a database.

## Outstanding release gates

1. Select an existing approved PostgreSQL service or approve a concrete new database
   configuration, final cost and retention budget. Prepare its service-linked role,
   private network, TLS CA, backups, migration identity and two runtime identities.
2. Resolve FC invocation policy scope before attaching any policy. The official
   [InvokeFunction reference](https://www.alibabacloud.com/help/en/functioncompute/api-fc-2023-03-30-invokefunction)
   lists all-resource authorization, whereas the official
   [IDaaS service policy](https://www.alibabacloud.com/help/en/ram/developer-reference/aliyunservicerolepolicyforidaasciamfc)
   uses function-scoped resources for invocation. These documents alone do not
   establish the effective boundary for this account. Do not grant account-wide
   invocation access or reuse the pilot's EDS role.
3. Review private target/recipient values, then apply migrations and deploy worker
   followed by intake as described in the
   approved deployment plan. Keep all action/setup flags false and timer disabled.

The approved plan's preflight gate explicitly requires stopping before resource
creation when database cost, packaging or effective permissions remain unresolved.
Synthetic cloud tests and source activation remain outside this execution scope.
