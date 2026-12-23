# Direct webhook migration: stage 1

Historical stage record: deployment and execution statements below describe this stage at the time it was written. See [current Stop-only results and safe final state](stop-only-preflight-20261223.md). The owner retained IFTTT's separate Telegram trigger notification; only the Function report establishes EDS outcome.

Stage 1 prepares a reproducible baseline and deployment configuration. No deployment,
IFTTT route change, Aqara activation, or live EDS test is part of this stage.

## Baseline reviewed on 2026-12-23

- The owner has deliberately disabled the Aqara unknown-face automation. IFTTT is
  connected and still points to n8n. No recent events are expected while Aqara is disabled.
- The final architecture removes n8n entirely: IFTTT delivers events to Function
  Compute; Function Compute verifies EDS outcomes and sends Telegram reports.
- The deployed Python 3.10 function uses `index.handler`, a 150-second timeout,
  and a POST Bearer-authenticated HTTP trigger targeting `LATEST` in Singapore.
- Both live EDS action flags are `true`; Telegram setup is `false`. The source
  automation being disabled must not be confused with Function Compute Dry Run.
- The deployed source contains two fixed desktop IDs. The repository already reads
  these from `EDS_PRIMARY_DESKTOP_ID` and `EDS_SECONDARY_DESKTOP_ID`, and rejects
  missing or duplicate targets before creating an EDS client when actions are enabled.
- The deployed `EDS_EXPECTED_USER_IDS` variable is unused by the reviewed handler.
- Telegram runtime credentials and destinations come from environment variables in
  both versions. The repository also makes discovery selectors configurable.
- The last invocation found in the inspected log range ended on December 16 at
  14:40:14 (console display time), lasting about 38.085 seconds. Platform Success
  and start/end log lines alone do not establish the final EDS or notification result.

Private IDs, credentials, endpoints, exported configuration, and raw diffs must stay
outside this repository. Public baseline notes contain no restore credentials.

## Private backup and candidate configuration

1. Use the console's **Export Function Configurations and Code** for the current
   function/version. Preserve the original ZIP without modification outside Git.
2. Verify ZIP integrity and record its SHA-256, capture time, source function/region,
   and repository commit in a private manifest. Restrict backup directories to the
   owner and files to owner read/write. The export contains secrets.
3. Check that the export includes source, packaged dependencies, function settings,
   environment variables, role reference, log configuration, and HTTP trigger settings.
   Referenced RAM policy documents and external-service configuration are not included;
   a function export is not a full account disaster-recovery backup.
4. Prepare a separate private candidate environment. Copy the two reviewed deployed
   IDs into the new primary/secondary variables without changing their target set.
   Preserve current Telegram credentials and destinations. Remove the unused
   `EDS_EXPECTED_USER_IDS`. Set **all three** flags below to `false`:
   `EDS_STOP_ENABLED`, `EDS_UNBIND_ENABLED`, `GOGOL_TELEGRAM_SETUP_ENABLED`.
5. Do not apply the candidate yet. The observed historical target IDs are not fresh
   authorization for live tests. Confirm ownership and test suitability before enabling
   EDS mutations in a later stage.

Use [deployment.env.example](../function/deployment.env.example) as a sanitized
variable reference. It is not loaded automatically by Function Compute. Keep actual
deployment values in the private deployment configuration, never in this example.
Blank Telegram destinations disable delivery; populate them before a later Dry Run.
Discovery selectors are only needed when explicitly performing Telegram setup.

Do not deploy the repository code using only the old environment: its target variables
are absent from the deployed environment, so enabled actions would be rejected with
`invalid_target_configuration`. Code and candidate environment must be reviewed together.

## Local validation

With Python 3.11+ for the test runner, create a virtual environment, install the pinned
dependencies, and run:

```bash
python -m unittest discover -s tests -v
git diff --check
```

The configuration tests replace EDS and Telegram clients, clear inherited environment
variables, and prohibit socket creation. They check default Dry Run, missing/duplicate
targets, and selection of the configured target IDs. They do not invoke the handler
against cloud services and do not establish cloud interoperability or current EDS state.
The function itself retains its existing Python 3.10 deployment runtime.

## Rollback procedure for a later authorized deployment

1. Keep Aqara disabled and disable EDS mutations before any restore. Check actual
   desktop power and assignment state before considering retries.
2. Preserve the original export. Prepare a separate restore copy with action and
   Telegram setup flags explicitly `false`; review its role, trigger, and credentials.
   The original export has live action flags enabled and must not be redeployed blindly.
3. Restore only the reviewed function code/configuration after deployment authorization.
   Do not automatically restore the n8n route or reactivate Aqara.
4. Validate with Dry Run before any separately approved real-target test. Restoring code
   cannot restart stopped desktops or restore removed user assignments.

## Stage 1 completion and remaining work

Record archive integrity, private candidate preparation, and offline test results
separately from cloud tests. A restore exercise is still pending until explicitly run.
RAM permission contents and current target suitability also remain to be verified.

The [stage-2 direct event contract](direct-event-contract.md) is prepared locally.
The [stage-3 durable intake and worker](durable-processing.md) are also prepared locally.
[Stage 4](event-concurrency.md) adds optional stable-identity deduplication and shared
processing of queued direct events. [Stage 5](results-and-telegram.md) adds durable EDS
evidence and a per-recipient Telegram outbox. Direct Dry Run and controlled EDS
acceptance tests remain later authorized stages. The exact legacy command remains supported during migration. The current IFTTT event
payload needs the documented schema change as well as a new URL; changing only its
URL would still cause rejection.

The agreed end-to-end deadline is 180 seconds. All camera events must eventually be
archived privately for 90 days through the separate Android/video workstream; only
unknown-face events trigger the approved EDS action.
